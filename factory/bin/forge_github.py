"""GitHub access for the factory, through the `gh` CLI. Tests swap this file for a fake
with the same methods (FACTORY_FORGE_MODULE)."""
from __future__ import annotations

import json
import subprocess


class ForgeError(Exception):
    pass


class Forge:
    def __init__(self, repo_dir):
        self.dir = str(repo_dir)
        self._slug = None

    # -- plumbing -------------------------------------------------------------
    def _gh(self, *args, input=None, check=True) -> str:
        p = subprocess.run(["gh", *args], cwd=self.dir, capture_output=True, text=True, input=input)
        if check and p.returncode != 0:
            raise ForgeError("gh %s failed: %s" % (" ".join(args[:3]), p.stderr.strip()))
        return p.stdout

    def _api(self, method, path, body=None, paginate=False):
        args = ["api", "-X", method, path]
        if paginate:
            args.append("--paginate")
        if body is not None:
            args += ["--input", "-"]
        out = self._gh(*args, input=json.dumps(body) if body is not None else None)
        return json.loads(out) if out.strip() else None

    @property
    def slug(self) -> str:
        if self._slug is None:
            self._slug = self._gh("repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner").strip()
        return self._slug

    def _issue(self, d) -> dict:
        return {
            "number": d["number"],
            "title": d["title"],
            "body": d.get("body") or "",
            "author": (d.get("user") or {}).get("login", ""),
            "labels": [l["name"] for l in d.get("labels", [])],
            "state": d["state"],
            "url": d.get("html_url", ""),
            "is_pr": "pull_request" in d,
        }

    # -- issues ---------------------------------------------------------------
    def issue(self, number) -> dict:
        d = self._api("GET", "repos/%s/issues/%s" % (self.slug, number))
        out = self._issue(d)
        comments = self._api("GET", "repos/%s/issues/%s/comments?per_page=100" % (self.slug, number), paginate=True) or []
        out["comments"] = [{"author": (c.get("user") or {}).get("login", ""), "body": c.get("body") or "",
                            "created_at": c["created_at"]} for c in comments]
        return out

    def issues(self, label=None, state="open") -> list:
        q = "repos/%s/issues?state=%s&per_page=100" % (self.slug, state)
        if label:
            q += "&labels=" + label
        return [self._issue(d) for d in (self._api("GET", q, paginate=True) or []) if "pull_request" not in d]

    def create_issue(self, title, body, labels=()) -> int:
        d = self._api("POST", "repos/%s/issues" % self.slug, {"title": title, "body": body, "labels": list(labels)})
        return d["number"]

    def find_issue_by_origin(self, origin):
        needle = "<!-- factory-origin: %s -->" % origin
        for state in ("open", "closed"):
            for i in self.issues(state=state):
                if needle in i["body"]:
                    return i["number"]
        return None

    def edit_issue(self, number, body):
        self._api("PATCH", "repos/%s/issues/%s" % (self.slug, number), {"body": body})

    def comment_issue(self, number, body):
        self._api("POST", "repos/%s/issues/%s/comments" % (self.slug, number), {"body": body})

    def label(self, number, add=(), remove=()):
        if add:
            self._api("POST", "repos/%s/issues/%s/labels" % (self.slug, number), {"labels": list(add)})
        for name in remove:
            self._gh("api", "-X", "DELETE", "repos/%s/issues/%s/labels/%s" % (self.slug, number, name), check=False)

    def close_issue(self, number, reason="completed"):
        self._api("PATCH", "repos/%s/issues/%s" % (self.slug, number), {"state": "closed", "state_reason": reason})

    def ensure_labels(self, names):
        existing = {l["name"] for l in self._api("GET", "repos/%s/labels?per_page=100" % self.slug, paginate=True) or []}
        for n in names:
            if n not in existing:
                self._api("POST", "repos/%s/labels" % self.slug, {"name": n, "color": "f9d65c"})

    # -- pull requests --------------------------------------------------------
    def _pr(self, d) -> dict:
        return {"number": d["number"], "url": d["html_url"], "state": "merged" if d.get("merged_at") else d["state"],
                "draft": d.get("draft", False), "head_sha": d["head"]["sha"], "branch": d["head"]["ref"],
                "base": d["base"]["ref"]}

    def pr(self, number) -> dict:
        return self._pr(self._api("GET", "repos/%s/pulls/%s" % (self.slug, number)))

    def pr_for_branch(self, branch):
        owner = self.slug.split("/")[0]
        found = self._api("GET", "repos/%s/pulls?state=all&head=%s:%s" % (self.slug, owner, branch)) or []
        return self._pr(found[0]) if found else None

    def pr_open(self, branch, base, title, body, draft=True) -> dict:
        existing = self.pr_for_branch(branch)
        if existing and existing["state"] == "open":
            self._api("PATCH", "repos/%s/pulls/%s" % (self.slug, existing["number"]), {"title": title, "body": body})
            return self.pr(existing["number"])
        d = self._api("POST", "repos/%s/pulls" % self.slug,
                      {"head": branch, "base": base, "title": title, "body": body, "draft": draft})
        return self._pr(d)

    def pr_comment(self, number, body):
        self.comment_issue(number, body)

    def pr_ready(self, number):
        self._gh("pr", "ready", str(number), check=False)

    def pr_merge(self, number, method="squash", sha=None):
        body = {"merge_method": method}
        if sha:
            body["sha"] = sha  # refuse if the head moved since CI passed
        self._api("PUT", "repos/%s/pulls/%s/merge" % (self.slug, number), body)

    def pr_files(self, number) -> list:
        files = self._api("GET", "repos/%s/pulls/%s/files?per_page=100" % (self.slug, number), paginate=True) or []
        return [{"path": f["filename"], "changes": f["changes"]} for f in files]

    # -- checks ---------------------------------------------------------------
    def set_status(self, sha, context, state, description, url=None):
        """state: pending | success | failure | error"""
        body = {"state": state, "context": context, "description": description[:140]}
        if url:
            body["target_url"] = url
        self._api("POST", "repos/%s/statuses/%s" % (self.slug, sha), body)

    def ci_state(self, sha, ignore_contexts=()) -> str:
        """success | failure | pending | none, over check runs and commit statuses on `sha`."""
        runs = (self._api("GET", "repos/%s/commits/%s/check-runs?per_page=100" % (self.slug, sha)) or {}).get("check_runs", [])
        status = self._api("GET", "repos/%s/commits/%s/status" % (self.slug, sha)) or {}
        states = []
        for r in runs:
            if r["status"] != "completed":
                states.append("pending")
            elif r["conclusion"] in ("success", "neutral", "skipped"):
                states.append("success")
            else:
                states.append("failure")
        for s in status.get("statuses", []):
            if s["context"] in ignore_contexts:
                continue
            states.append({"success": "success", "pending": "pending"}.get(s["state"], "failure"))
        if not states:
            return "none"
        if "failure" in states:
            return "failure"
        if "pending" in states:
            return "pending"
        return "success"

    def recent_runs(self, branch, limit=20) -> list:
        """Recent workflow runs on a branch, newest first."""
        out = self._gh("run", "list", "--branch", branch, "--limit", str(limit),
                       "--json", "databaseId,conclusion,status,headSha,url,workflowName,createdAt")
        return json.loads(out or "[]")

    def run_failed_log(self, run_id, max_chars=6000) -> str:
        out = self._gh("run", "view", str(run_id), "--log-failed", check=False)
        return out[-max_chars:]
