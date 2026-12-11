"""Shared helpers for the factory scripts. Python 3.9+, standard library only."""
from __future__ import annotations

import datetime as _dt
import fcntl
import fnmatch
import importlib.util
import json
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

BIN = Path(__file__).resolve().parent
REPO = BIN.parents[1]
FACTORY = REPO / "factory"
JOBS = FACTORY / "jobs"
PLANS = FACTORY / "plans"

# Every comment the factory posts carries this marker, so replies from people can be told apart.
MARK = "<!-- factory -->"


class Refused(Exception):
    """A script refuses an action. The message says why."""


def die(msg: str, code: int = 2) -> None:
    print("REFUSED: " + msg, file=sys.stderr)
    sys.exit(code)


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def config() -> dict:
    return json.loads((FACTORY / "config.json").read_text())


def run(cmd, cwd=None, check=True, timeout=None, env=None) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, cwd=str(cwd or REPO), capture_output=True, text=True,
                       timeout=timeout, env=env)
    if check and p.returncode != 0:
        raise Refused("command failed: %s\n%s%s" % (" ".join(map(str, cmd)), p.stdout, p.stderr))
    return p


def git(cwd, *args, check=True) -> str:
    return run(["git", *args], cwd=cwd, check=check).stdout.strip()


def first_line(path: Path) -> str:
    try:
        with open(path) as f:
            return f.readline().strip()
    except FileNotFoundError:
        return ""


def fields(path: Path) -> dict:
    """Parse `key: value` lines (case-insensitive keys) from an agent's file."""
    out = {}
    try:
        text = path.read_text()
    except FileNotFoundError:
        return out
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Za-z][\w -]*?)\s*:\s*(.+?)\s*$", line)
        if m:
            out.setdefault(m.group(1).strip().lower(), m.group(2))
    return out


def matches(path: str, pattern: str) -> bool:
    """A pattern with '/' matches the whole path, one without matches the file name.
    Case-insensitive; '*' also matches '/'."""
    path, pattern = path.lower(), pattern.lower()
    target = path if "/" in pattern else path.rsplit("/", 1)[-1]
    return fnmatch.fnmatchcase(target, pattern)


def quote(text: str) -> str:
    """Quote untrusted text so agents read it as data."""
    return "\n".join("> " + line for line in (text or "").splitlines()) or "> (empty)"


def marker(kind: str, value) -> str:
    return "<!-- factory-%s: %s -->" % (kind, value)


def read_marker(body: str, kind: str):
    m = re.search(r"<!-- factory-%s: (.*?) -->" % re.escape(kind), body or "")
    return m.group(1) if m else None


@contextmanager
def lock(name: str = ".lock"):
    JOBS.mkdir(parents=True, exist_ok=True)
    with open(JOBS / name, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


_forge = None


def forge():
    """The GitHub client, or a test double named by FACTORY_FORGE_MODULE."""
    global _forge
    if _forge is None:
        path = os.environ.get("FACTORY_FORGE_MODULE") or str(BIN / "forge_github.py")
        spec = importlib.util.spec_from_file_location("factory_forge", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _forge = mod.Forge(REPO)
    return _forge


# -- jobs ---------------------------------------------------------------------
ACTIVE = ("refine", "build", "gate", "review", "confidence", "approve")
PARKED = ("needs-info", "needs-human")
TERMINAL = ("merged", "rejected")


def job_dir(job_id: str) -> Path:
    return JOBS / job_id


def all_jobs() -> list:
    out = []
    if JOBS.exists():
        for p in sorted(JOBS.glob("*/job.json")):
            out.append(json.loads(p.read_text()))
    return out


def resolve(arg: str) -> dict:
    """A job by id, id prefix (e.g. 004) or issue number (#12 or 12)."""
    jobs = all_jobs()
    hits = [j for j in jobs if j["id"] == arg]
    if not hits:
        hits = [j for j in jobs if j["id"].split("-")[0] == arg.zfill(3)]
    if not hits and arg.lstrip("#").isdigit():
        hits = [j for j in jobs if str(j["issue"]) == arg.lstrip("#") and j["stage"] not in TERMINAL]
    if len(hits) != 1:
        raise Refused("no single job matches %r" % arg)
    return hits[0]


def save(job: dict) -> None:
    job["updated_at"] = now()
    d = job_dir(job["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "job.json.tmp"
    tmp.write_text(json.dumps(job, indent=2) + "\n")
    tmp.replace(d / "job.json")
    index = [{k: j.get(k) for k in ("id", "issue", "title", "stage", "round", "pr_url", "updated_at", "scores", "confidence")}
             for j in all_jobs()]
    (JOBS / "index.json").write_text(json.dumps(index, indent=2) + "\n")


def round_dir(job: dict, n=None) -> Path:
    return job_dir(job["id"]) / ("round-%d" % (job["round"] if n is None else n))


def changed_files(worktree, base: str) -> list:
    """[(path, added+deleted)] for the branch against origin/<base>."""
    out = git(worktree, "diff", "--numstat", "origin/%s...HEAD" % base)
    files = []
    for line in out.splitlines():
        a, d, path = line.split("\t", 2)
        n = (int(a) if a.isdigit() else 0) + (int(d) if d.isdigit() else 0)
        if " => " in path:  # rename: count both names
            files.append((path.split(" => ")[0].replace("{", ""), n))
            path = path.split(" => ")[1].replace("}", "")
        files.append((path, n))
    return files


def run_gate(job: dict, out_dir: Path) -> bool:
    """Run the main checkout's factory/checks.sh inside the job's worktree, and refuse edits to
    protected paths. Writes checks.md (first line GATE: PASS|FAIL) and checks.log in out_dir."""
    cfg = config()
    wt = Path(job["worktree"])
    out_dir.mkdir(parents=True, exist_ok=True)
    reasons = []
    git(wt, "fetch", "-q", "origin", cfg["base_branch"], check=False)
    touched = [p for p, _ in changed_files(wt, job["base"])]
    hits = sorted({p for p in touched for pat in cfg["protected_paths"] if matches(p, pat)})
    if hits:
        reasons.append("the branch edits protected factory files: " + ", ".join(hits))
    if git(wt, "status", "--porcelain"):
        reasons.append("the worktree has uncommitted changes")
    # The main checkout's copy runs, so a branch can't weaken its own gate.
    env = dict(os.environ, FACTORY_JOB=job["id"], FACTORY_WORKTREE=str(wt))
    try:
        p = subprocess.run(["bash", str(FACTORY / "checks.sh")], cwd=str(wt), capture_output=True, text=True,
                           timeout=cfg.get("checks_timeout_minutes", 20) * 60, env=env)
        log, code = p.stdout + p.stderr, p.returncode
    except subprocess.TimeoutExpired as e:
        out = e.stdout or ""
        if isinstance(out, bytes):
            out = out.decode(errors="replace")
        log, code = out + "\nTIMEOUT after %d minutes" % cfg.get("checks_timeout_minutes", 20), 124
    (out_dir / "checks.log").write_text(log)
    if code != 0:
        reasons.append("factory/checks.sh exited %d" % code)
    ok = not reasons
    tail = "\n".join(log.splitlines()[-40:])
    (out_dir / "checks.md").write_text(
        "GATE: %s\n\n%s\n\nLast lines of checks.log:\n\n```\n%s\n```\n"
        % ("PASS" if ok else "FAIL", "\n".join("- " + r for r in reasons) or "- all checks passed", tail))
    return ok
