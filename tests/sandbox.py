"""A throwaway project with a bare local origin, the factory installed by install.sh, and a fake
GitHub. Tests drive the scripts the way the orchestrator does."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
sys_path_fake = HERE / "fake_forge.py"

import fake_forge  # noqa: E402


def sh(cmd, cwd, check=True, env=None):
    p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, env=env)
    if check and p.returncode != 0:
        raise AssertionError("%s failed:\n%s%s" % (cmd, p.stdout, p.stderr))
    return p


class Sandbox:
    def __init__(self, config=None, project_md=True):
        self.tmp = Path(tempfile.mkdtemp(prefix="factory-test-"))
        self.origin = self.tmp / "origin.git"
        self.repo = self.tmp / "project"
        self.fail_flag = self.tmp / "checks-fail"
        self.state = self.tmp / "github.json"
        fake_forge.new_state(str(self.state))
        self.env = dict(os.environ, FACTORY_FORGE_MODULE=str(sys_path_fake), FACTORY_FAKE_STATE=str(self.state),
                        FACTORY_POLL_SECONDS="0", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.test",
                        GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.test")
        sh(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], self.tmp)
        sh(["git", "clone", "-q", str(self.origin), str(self.repo)], self.tmp)
        sh(["git", "checkout", "-q", "-b", "main"], self.repo, check=False)
        (self.repo / "README.md").write_text("project\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "init")
        self.git("push", "-q", "-u", "origin", "main")
        sh(["bash", str(SRC / "install.sh"), str(self.repo)], self.repo, env=self.env)
        (self.repo / "factory" / "checks.sh").write_text('#!/usr/bin/env bash\n[ ! -e "%s" ]\n' % self.fail_flag)
        if project_md:
            (self.repo / "factory" / "project.md").write_text("# Test project\n")
        cfg = json.loads((self.repo / "factory" / "config.json").read_text())
        cfg.update({"ci_grace_minutes": 0, "ci_timeout_minutes": 0})
        cfg.update(config or {})
        (self.repo / "factory" / "config.json").write_text(json.dumps(cfg, indent=2))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "install factory")
        self.git("push", "-q", "origin", "main")
        os.environ["FACTORY_FAKE_STATE"] = str(self.state)
        self.gh = fake_forge.Forge(None)

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def git(self, *args, cwd=None):
        return sh(["git", *args], cwd or self.repo, env=self.env).stdout.strip()

    def run(self, script, *args):
        p = sh([str(self.repo / "factory" / "bin" / script), *map(str, args)], self.repo, check=False, env=self.env)
        return p.returncode, p.stdout + p.stderr

    def ok(self, script, *args):
        code, out = self.run(script, *args)
        if code != 0:
            raise AssertionError("%s %s failed (%d):\n%s" % (script, " ".join(map(str, args)), code, out))
        return out

    def refused(self, script, *args):
        code, out = self.run(script, *args)
        if code == 0:
            raise AssertionError("%s %s should have been refused:\n%s" % (script, " ".join(map(str, args)), out))
        return out

    def job(self, ident=None):
        jobs = [json.loads(p.read_text()) for p in sorted((self.repo / "factory" / "jobs").glob("*/job.json"))]
        return jobs[-1] if ident is None else [j for j in jobs if j["id"] == ident][0]

    def write(self, job, rel, text):
        p = self.repo / "factory" / "jobs" / job["id"] / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)

    # steps an agent would do -------------------------------------------------
    def refine(self, job, decision="ACCEPT", scores=(3, 3, 3), risk="low", surfaces="none", extra=""):
        self.write(job, "refine.md", "DECISION: %s\nclarity: %d\ncomplexity: %d\nverifiability: %d\nrisk: %s\n"
                   "surfaces: %s\n%s\n## Spec\n\n- it works\n" % ((decision,) + tuple(scores) + (risk, surfaces, extra)))

    def build(self, job, path="feature.txt", text="hello\n", ready=True, push=True, pr=True):
        wt = Path(job["worktree"])
        p = wt / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        self.git("add", "-A", cwd=wt)
        self.git("commit", "-q", "-m", "build %s" % path, cwd=wt)
        if push:
            self.git("push", "-q", "-u", "origin", job["branch"], cwd=wt)
        if pr:
            body = self.tmp / "pr.md"
            body.write_text("Adds the feature.")
            self.ok("forge", "pr-open", job["id"], "--title", "Add feature", "--body-file", body)
        self.write(job, "build.md", "STATUS: %s\n" % ("READY" if ready else "BLOCKED"))

    def to_build(self, title="Add feature", **refine_kw):
        n = self.gh.create_issue(title, "Please add it.", ["factory"])
        self.ok("job", "create", n)
        j = self.job()
        self.refine(j, **refine_kw)
        self.ok("route", j["id"])
        self.ok("job", "advance", j["id"], "build")
        return self.job(j["id"])

    def to_approve(self, **kw):
        j = self.to_build(**kw)
        self.build(j)
        self.ok("job", "advance", j["id"], "gate")
        self.ok("gate", j["id"])
        self.ok("job", "advance", j["id"], "review")
        j = self.job(j["id"])
        for r in j["agents"]["reviewers"]:
            self.write(j, "round-%d/review-%s.md" % (j["round"], r), "VERDICT: PASS\n")
        self.ok("job", "advance", j["id"], "confidence")
        self.write(j, "confidence.md", "CONFIDENCE: 4/5\nrisk: 4 — small change\nsecurity: 5 — none\n"
                   "correctness: 4 — tested\nreversibility: 5 — one revert\n")
        self.ok("job", "advance", j["id"], "approve")
        self.write(j, "decision.md", "DECISION: APPROVE\nreason: small, tested change\n")
        return self.job(j["id"])


class SandboxCase(unittest.TestCase):
    config = None

    def setUp(self):
        self.sb = Sandbox(self.config)
        self.addCleanup(self.sb.cleanup)
