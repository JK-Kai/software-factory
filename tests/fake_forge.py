"""A stand-in for forge_github.Forge, backed by a JSON file (FACTORY_FAKE_STATE), so the scripts
can be driven end to end without GitHub."""
import json
import os

MARK_ORIGIN = "<!-- factory-origin: %s -->"


class Forge:
    def __init__(self, repo_dir):
        self.path = os.environ["FACTORY_FAKE_STATE"]

    def _load(self):
        with open(self.path) as f:
            return json.load(f)

    def _save(self, s):
        with open(self.path, "w") as f:
            json.dump(s, f, indent=2)

    def _next(self, s):
        s["next"] += 1
        return s["next"]

    # issues
    def issue(self, number):
        i = dict(self._load()["issues"][str(number)])
        return i

    def issues(self, label=None, state="open"):
        out = []
        for i in self._load()["issues"].values():
            if i["state"] == state and (label is None or label in i["labels"]):
                out.append(dict(i))
        return sorted(out, key=lambda i: i["number"])

    def create_issue(self, title, body, labels=()):
        s = self._load()
        n = self._next(s)
        s["issues"][str(n)] = {"number": n, "title": title, "body": body, "author": "owner", "labels": list(labels),
                               "state": "open", "url": "https://example.test/issues/%d" % n, "comments": []}
        self._save(s)
        return n

    def edit_issue(self, number, body):
        s = self._load()
        s["issues"][str(number)]["body"] = body
        self._save(s)

    def find_issue_by_origin(self, origin):
        for i in self._load()["issues"].values():
            if MARK_ORIGIN % origin in i["body"]:
                return i["number"]
        return None

    def comment_issue(self, number, body, author="factory-bot"):
        s = self._load()
        target = s["issues"].get(str(number)) or s["prs"][str(number)]
        target.setdefault("comments", []).append({"author": author, "body": body, "created_at": "now"})
        self._save(s)

    def label(self, number, add=(), remove=()):
        s = self._load()
        i = s["issues"][str(number)]
        i["labels"] = [l for l in i["labels"] if l not in remove] + [l for l in add if l not in i["labels"]]
        self._save(s)

    def close_issue(self, number, reason="completed"):
        s = self._load()
        s["issues"][str(number)]["state"] = "closed"
        self._save(s)

    def ensure_labels(self, names):
        pass

    # pull requests
    def pr(self, number):
        return dict(self._load()["prs"][str(number)])

    def pr_for_branch(self, branch):
        for p in self._load()["prs"].values():
            if p["branch"] == branch:
                return dict(p)
        return None

    def pr_open(self, branch, base, title, body, draft=True):
        s = self._load()
        for p in s["prs"].values():
            if p["branch"] == branch and p["state"] == "open":
                p.update(title=title, body=body)
                self._save(s)
                return dict(p)
        n = self._next(s)
        s["prs"][str(n)] = {"number": n, "url": "https://example.test/pull/%d" % n, "state": "open", "draft": draft,
                            "head_sha": "", "branch": branch, "base": base, "title": title, "body": body, "comments": []}
        self._save(s)
        return dict(s["prs"][str(n)])

    def pr_comment(self, number, body):
        self.comment_issue(number, body)

    def pr_ready(self, number):
        s = self._load()
        s["prs"][str(number)]["draft"] = False
        self._save(s)

    def pr_merge(self, number, method="squash", sha=None):
        s = self._load()
        if s.get("merge_error"):
            raise RuntimeError(s["merge_error"])
        s["prs"][str(number)].update(state="merged", merged_sha=sha, method=method)
        self._save(s)

    def set_status(self, sha, context, state, description, url=None):
        s = self._load()
        s["statuses"].append({"sha": sha, "context": context, "state": state, "description": description})
        self._save(s)

    def ci_state(self, sha, ignore_contexts=()):
        s = self._load()
        return s["ci"].get(sha, s["ci_default"])

    def recent_runs(self, branch, limit=20):
        return self._load()["runs"]

    def run_failed_log(self, run_id, max_chars=6000):
        return "FAIL: test_something"


def new_state(path):
    with open(path, "w") as f:
        json.dump({"next": 0, "issues": {}, "prs": {}, "statuses": [], "ci": {}, "ci_default": "success",
                   "runs": []}, f)
