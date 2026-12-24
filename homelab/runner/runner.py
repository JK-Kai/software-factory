#!/usr/bin/env python3
"""The always-on side of the factory: adds projects, plans requests and works each queue.

It reads actions from /shared/inbox (written by the web page) and publishes /shared/state.json.
Everything it needs to resume after a restart is in files: a plan is due when request.md is newer
than plan.md, and each project's jobs live in its factory/jobs folder.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

SRC = Path(os.environ.get("FACTORY_SRC", "/opt/software-factory"))
DATA = Path(os.environ.get("FACTORY_DATA", "/data"))
SHARED = Path(os.environ.get("FACTORY_SHARED", "/shared"))
PASS_SECONDS = int(os.environ.get("FACTORY_PASS_SECONDS", "300"))
PROJECTS, INBOX = DATA / "projects", SHARED / "inbox"

sys.path.insert(0, str(SRC / "factory" / "bin"))
from factorylib import note_usage, usage_level  # noqa: E402

REPO_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+")
mutex = threading.RLock()
git_mutex = threading.Lock()   # two fetches at once in one checkout corrupt each other's FETCH_HEAD
wake_builds, wake_plans = threading.Event(), threading.Event()
doing = {"build": None, "plan": None}   # what each loop is working on, for the page
queued = {}                             # repo -> open factory issues, refreshed every minute
notices = []                            # recent results of actions, newest first


class Failed(Exception):
    pass


def sh(cmd, cwd=None, timeout=600, input=None):
    p = subprocess.run([str(c) for c in cmd], cwd=str(cwd or DATA), capture_output=True, text=True,
                       timeout=timeout, input=input)
    if p.returncode:
        raise Failed("%s: %s" % (" ".join(map(str, cmd[:3])), (p.stderr or p.stdout).strip()[-600:]))
    return p.stdout.strip()


def notice(text, ok=True):
    print(("ok: " if ok else "error: ") + text, flush=True)
    with mutex:
        notices.insert(0, {"text": text[:800], "ok": ok, "at": time.time()})
        del notices[12:]


def read(path, limit=20000):
    try:
        with open(path, errors="replace") as f:
            return f.read(limit)
    except OSError:
        return ""


def read_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path, value):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(value))
    tmp.replace(path)


def mtime(path):
    try:
        return os.stat(path).st_mtime
    except OSError:
        return 0


def field(text, key):
    m = re.search(r"(?im)^%s:\s*(.+)$" % re.escape(key), text)
    return m.group(1).strip() if m else ""


# -- projects --------------------------------------------------------------------
def settings():
    return read_json(DATA / "settings.json", {"paused": False, "projects": {}})


def update_project(repo, **kw):
    with mutex:
        s = settings()
        s["projects"].setdefault(repo, {}).update(kw)
        write_json(DATA / "settings.json", s)


def checkout(repo):
    if repo not in settings()["projects"]:
        raise Failed("unknown project %s" % repo)
    return PROJECTS / repo.replace("/", "__")


def installed(d):
    p = d / "factory" / "project.md"
    return (d / "factory" / "config.json").exists() and p.exists() and "factory:template" not in read(p)


def ready(d):
    """Installed, and new enough to run here: older versions can't take the runner's settings."""
    return installed(d) and "FACTORY_CLAUDE_ARGS" in read(d / "factory/bin/autorun")


def update_checkout(d):
    with git_mutex:
        sh(["git", "fetch", "-q", "origin"], d)
        sh(["git", "merge", "-q", "--ff-only", "@{upstream}"], d)


def check_can_push(repo, d):
    p = subprocess.run(["git", "push", "--dry-run", "origin", "HEAD:refs/heads/factory-permission-check"],
                       cwd=str(d), capture_output=True, text=True, timeout=120)
    if p.returncode and "403" in p.stderr:
        raise Failed("The GitHub token can't write to %s. Edit the token on GitHub: include this repository, and set "
                     "Contents, Issues, Pull requests and Commit statuses to read and write. Then try again." % repo)
    if p.returncode:
        raise Failed("git push: %s" % p.stderr.strip()[-600:])


def tool(d, name, *args):
    return sh([d / "factory" / "bin" / name, *args], cwd=d)


def claude(prompt, cwd, log, minutes, *args):
    """One headless session. Returns its final text."""
    cmd = ["claude", "-p", "--output-format", "stream-json", "--verbose", *args,
           *os.environ.get("FACTORY_CLAUDE_ARGS", "").split()]
    result = None
    with open(log, "w") as out:
        p = subprocess.Popen(["timeout", "-k", "10", str(minutes * 60), *cmd], cwd=str(cwd), text=True, errors="replace",
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        p.stdin.write(prompt)
        p.stdin.close()
        for line in p.stdout:
            out.write(line)
            out.flush()
            note_usage(line)
            if line.startswith("{") and '"result"' in line:
                try:
                    e = json.loads(line)
                    result = e if e.get("type") == "result" else result
                except ValueError:
                    pass
        code = p.wait()
    if code or not result or result.get("is_error"):
        why = (result or {}).get("result") or ("timed out" if code == 124 else read(log)[-400:])
        raise Failed("Claude Code stopped: %s" % why)
    return result.get("result", "")


def add_project(repo):
    """Clone it, install (or upgrade) the factory on a branch, and open a PR for the owner to merge."""
    update_project(repo, setup="running", error=None)
    d = checkout(repo)
    PROJECTS.mkdir(parents=True, exist_ok=True)
    if not d.exists():
        part = d.with_name(d.name + ".part")   # renamed when complete, so no loop sees half a clone
        shutil.rmtree(part, ignore_errors=True)
        sh(["git", "clone", "-q", "https://github.com/%s.git" % repo, part])
        part.rename(d)
    if subprocess.run(["git", "rev-parse", "-q", "--verify", "HEAD"], cwd=str(d), capture_output=True).returncode:
        (d / "README.md").write_text("# %s\n" % repo.split("/")[1])   # an empty repo needs a first commit
        sh(["git", "add", "README.md"], d)
        sh(["git", "commit", "-q", "-m", "Initial commit"], d)
        sh(["git", "push", "-q", "-u", "origin", "HEAD"], d)
        sh(["git", "remote", "set-head", "origin", "-a"], d)
    update_checkout(d)
    check_can_push(repo, d)
    for pr in json.loads(sh(["gh", "pr", "list", "--state", "open", "--json", "headRefName,url"], d) or "[]"):
        if pr["headRefName"].startswith("factory-setup-"):
            update_project(repo, setup="done", pr=pr["url"])
            return notice("%s already has a setup pull request open; merge or close it first" % repo)
    fresh = not installed(d)
    work = DATA / "setup" / d.name
    shutil.rmtree(work, ignore_errors=True)
    work.parent.mkdir(exist_ok=True)
    sh(["git", "clone", "-q", "https://github.com/%s.git" % repo, work])
    branch = "factory-setup-%d" % time.time()
    sh(["git", "switch", "-q", "-c", branch], work)
    sh(["bash", SRC / "install.sh", work])
    summary = "Refreshes the factory's own files. Project settings are unchanged."
    if fresh:
        summary = claude(read(SRC / "homelab/runner/setup-prompt.md"), work, DATA / "setup" / (d.name + ".log"), 60)
        if "factory:template" in read(work / "factory/project.md"):
            raise Failed("setup did not fill in factory/project.md")
    cfg = read_json(work / "factory/config.json", {})
    if cfg.get("autorun", {}).get("command") == ["claude", "-p", "/factory run"]:   # the old default
        cfg["autorun"]["command"] = read_json(SRC / "factory/config.json", {})["autorun"]["command"]
        (work / "factory/config.json").write_text(json.dumps(cfg, indent=2) + "\n")
        summary = "Refreshes the factory's own files, and has scheduled runs use Opus 5.6 and report plan usage."
    if not sh(["git", "status", "--porcelain"], work):
        update_project(repo, setup="done")
        return notice("%s already has the current factory" % repo)
    sh(["git", "add", "-A"], work)
    sh(["git", "commit", "-q", "-m", "Set up the software factory" if fresh else "Update the software factory"], work)
    tool(work, "forge", "setup")   # labels
    sh(["git", "push", "-q", "-u", "origin", branch], work)
    url = sh(["gh", "pr", "create", "--title", "Set up the software factory" if fresh else "Update the software factory",
              "--body-file", "-"], work, input=summary + "\n\nMerge this to let the factory work on this repository.\n")
    shutil.rmtree(work, ignore_errors=True)
    update_project(repo, setup="done", pr=url.splitlines()[-1])
    notice("%s: setup pull request opened" % repo)


# -- plans -------------------------------------------------------------------------
def plan_state(p):
    asked = mtime(p / "request.md")
    if (p / "dropped").exists():
        return "dropped"
    plan, created = read_json(p / "plan.json", {}), read_json(p / "created.json", {})
    if created and all(i.get("key") in created for i in plan.get("items", [])):
        return "created"
    if mtime(p / "error.txt") > asked:
        return "error"
    if mtime(p / "plan.md") > asked:
        return "questions" if read(p / "plan.md").startswith("PLAN: QUESTIONS") else "ready"
    return "planning"


def plan_hash(p):
    return hashlib.sha256((p / "plan.json").read_bytes()).hexdigest() if (p / "plan.json").exists() else ""


def make_plan(d, p):
    effort = read_json(d / "factory/config.json", {}).get("effort", {}).get("planner", "medium")
    try:
        claude("Plan: %s. Plan folder: %s/. Main checkout: %s." % (p.name, p, d), d, p / "planner.log", 45,
               "--agent", "planner", "--effort", effort)
        first = read(p / "plan.md").split("\n", 1)[0].strip()
        if first == "PLAN: READY":
            tool(d, "plan", "show", p.name)   # refuses an invalid plan.json
        elif first != "PLAN: QUESTIONS":
            raise Failed("the planner did not write a plan")
        if mtime(p / "plan.md") <= mtime(p / "request.md"):
            raise Failed("the planner did not update the plan")
    except Exception as e:  # noqa: BLE001
        (p / "error.txt").write_text(str(e))
        notice("Planning %s failed: %s" % (p.name, e), ok=False)


def plan_loop():
    while True:
        wake_plans.wait(15)
        wake_plans.clear()
        try:
            for repo, info in settings()["projects"].items():
                if info.get("setup") in ("queued", "running"):
                    doing["plan"] = "Setting up %s" % repo
                    try:
                        add_project(repo)
                    except Exception as e:  # noqa: BLE001
                        update_project(repo, setup="error", error=str(e)[:800])
                        notice("Setting up %s failed: %s" % (repo, e), ok=False)
                d = checkout(repo)
                if settings()["paused"] or not ready(d) or usage_level()[0] == "out":
                    continue
                for p in sorted((d / "factory/plans").glob("[0-9]*")):
                    if plan_state(p) == "planning":
                        doing["plan"] = "Planning for %s" % repo
                        make_plan(d, p)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        doing["plan"] = None


# -- builds -------------------------------------------------------------------------
def build_loop():
    while True:
        try:
            for repo in list(settings()["projects"]):
                d = checkout(repo)
                if settings()["paused"] or not d.exists():
                    continue
                doing["build"] = repo
                try:
                    update_checkout(d)
                    if ready(d):
                        p = subprocess.run([str(d / "factory/bin/autorun")], cwd=str(d), capture_output=True, text=True)
                        last = ((p.stdout + p.stderr).strip().splitlines() or [""])[-1]
                        last = re.sub(r"^run finished with 0;.*", "finished a run", last)
                        update_project(repo, last=last[:400], last_at=time.time(), last_ok=p.returncode == 0)
                except Exception as e:  # noqa: BLE001
                    update_project(repo, last=str(e)[:400], last_at=time.time(), last_ok=False)
                doing["build"] = None
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        doing["build"] = None
        wake_builds.wait(PASS_SECONDS)
        wake_builds.clear()


def queue_loop():
    """Issues waiting for a job. Its own loop, because a build can keep the others busy for hours."""
    while True:
        for repo in list(settings()["projects"]):
            d = checkout(repo)
            if not ready(d):
                continue
            try:
                label = read_json(d / "factory/config.json", {})["labels"]["queue"]
                queued[repo] = json.loads(sh(["gh", "issue", "list", "--label", label, "--state", "open", "--limit", "100",
                                              "--json", "number,title"], d, timeout=60) or "[]")
            except Exception as e:  # noqa: BLE001
                print("queue %s: %s" % (repo, e), flush=True)
        time.sleep(60)


# -- actions from the page ------------------------------------------------------------
def plan_folder(d, name):
    p = d / "factory/plans" / str(name)
    if not re.fullmatch(r"[0-9]{3,}-[a-z0-9-]+", str(name)) or not p.is_dir():
        raise Failed("unknown plan")
    return p


def act(a):
    kind, text = a.get("type"), str(a.get("text") or "").strip()
    if kind == "pause":
        with mutex:
            write_json(DATA / "settings.json", dict(settings(), paused=bool(a.get("on"))))
        return "Paused: the current run finishes, then nothing new starts" if a.get("on") else "Resumed"
    repo = str(a.get("project") or "")
    if kind == "add_project":
        repo = re.sub(r"^https://github\.com/|\.git$|/$", "", text)
        if not REPO_NAME.fullmatch(repo) or ".." in repo:
            raise Failed("write the repository as owner/name")
        update_project(repo, setup="queued", error=None)
        return "Setting up %s" % repo
    d = checkout(repo)
    if not ready(d):
        raise Failed("%s is not set up yet: merge its setup pull request first" % repo)
    if kind == "request":
        tool(d, "plan", "new", text)
        return "Planning your request for %s" % repo
    if kind in ("plan_reply", "plan_approve", "plan_drop", "plan_retry"):
        p = plan_folder(d, a.get("plan"))
        if kind == "plan_reply":
            if not text:
                raise Failed("write a reply first")
            tool(d, "plan", "reply", p.name, text)
            return "Updating the plan"
        if kind == "plan_retry":
            (p / "error.txt").unlink(missing_ok=True)
            return "Planning again"
        if kind == "plan_drop":
            (p / "dropped").touch()
            return "Plan discarded"
        if plan_state(p) != "ready" or a.get("hash") != plan_hash(p):
            raise Failed("the plan changed since you opened it; read it again before approving")
        tool(d, "plan", "create", p.name)
        return "Approved: the stories are in the queue"
    job = str(a.get("job") or "")
    known = {j["id"]: j for j in read_json(d / "factory/jobs/index.json", [])}
    if job not in known:
        raise Failed("unknown job")
    if kind == "answer":
        if not text:
            raise Failed("write an answer first")
        sh(["gh", "issue", "comment", str(known[job]["issue"]), "--body-file", "-"], d, input=text)
        return "Answer posted"
    if kind == "feedback":
        tool(d, "job", "feedback", job, text)
        return "Feedback sent; the job is back in the queue"
    if kind == "reject":
        tool(d, "job", "reject", job, text or "Stopped from the web page.")
        return "Job stopped"
    raise Failed("unknown action")


def drain_inbox():
    for f in sorted(INBOX.glob("*.json")):
        a = read_json(f, None)
        f.unlink(missing_ok=True)
        try:
            notice(act(a if isinstance(a, dict) else {}))
        except Exception as e:  # noqa: BLE001
            notice(str(e), ok=False)
        wake_plans.set()
        wake_builds.set()


def snapshot():
    s = settings()
    projects = []
    for repo, info in s["projects"].items():
        d = checkout(repo)
        jobs = []
        for j in read_json(d / "factory/jobs/index.json", [])[-60:]:
            if j["stage"] == "needs-info":
                j["question"] = field(read(d / "factory/jobs" / j["id"] / "refine.md"), "question")
            jobs.append(j)
        plans = []
        for p in sorted((d / "factory/plans").glob("[0-9]*"))[-30:]:
            state = plan_state(p)
            if state in ("created", "dropped"):
                continue
            plans.append({"id": p.name, "state": state, "hash": plan_hash(p), "request": read(p / "request.md", 6000),
                          "notes": read(p / "plan.md") if state == "questions" else "",
                          "plan": read_json(p / "plan.json", None) if state == "ready" else None,
                          "error": read(p / "error.txt", 800) if state == "error" else ""})
        taken = {j["issue"] for j in read_json(d / "factory/jobs/index.json", []) if j["stage"] != "rejected"}
        waiting = sorted((i for i in queued.get(repo, []) if i["number"] not in taken), key=lambda i: i["number"])
        projects.append(dict(info, repo=repo, queued=waiting, ready=ready(d), jobs=jobs, plans=plans))
    level, resets = usage_level()
    with mutex:
        recent = list(notices)
    write_json(SHARED / "state.json", {"at": time.time(), "paused": s["paused"], "doing": dict(doing), "notices": recent,
                                       "usage": {"level": level, "resets_at": resets}, "projects": projects})


def main():
    PROJECTS.mkdir(parents=True, exist_ok=True)
    INBOX.mkdir(parents=True, exist_ok=True)
    sh(["gh", "auth", "setup-git", "--hostname", "github.com", "--force"])
    for loop in (plan_loop, build_loop, queue_loop):
        threading.Thread(target=loop, daemon=True).start()
    while True:
        try:
            drain_inbox()
            snapshot()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        time.sleep(2)


if __name__ == "__main__":
    main()
