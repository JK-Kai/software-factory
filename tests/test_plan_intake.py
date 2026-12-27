import json

from sandbox import SandboxCase

STORY = "As a night reader, I want a dark theme, so that the page doesn't glare."
PLAN = {
    "title": "Dark mode",
    "summary": "Let people switch to a dark theme.",
    "items": [
        {"key": "a", "title": "Add colour tokens", "story": STORY, "body": "Tokens.", "acceptance": ["tokens exist"]},
        {"key": "b", "title": "Add the toggle", "story": STORY, "body": "Toggle.", "acceptance": ["toggle works"], "depends_on": ["a"]},
    ],
}


class Plan(SandboxCase):
    config = {"approval": "auto"}

    def new_plan(self, plan):
        out = self.sb.ok("plan", "new", "I want dark mode")
        pid, path = out.split()
        with open(path + "/plan.json", "w") as f:
            json.dump(plan, f)
        return pid

    def test_invalid_plan_is_refused(self):
        bad = dict(PLAN, items=[dict(PLAN["items"][1])])
        pid = self.new_plan(bad)
        self.assertIn("not an earlier item", self.sb.refused("plan", "show", pid))

    def test_features_need_a_user_story(self):
        no_story = {k: v for k, v in PLAN["items"][0].items() if k != "story"}
        self.assertIn("As a <who>", self.sb.refused("plan", "show", self.new_plan(dict(PLAN, items=[no_story]))))
        self.sb.ok("plan", "show", self.new_plan(dict(PLAN, items=[dict(no_story, kind="bug")])))
        self.sb.ok("plan", "create", self.new_plan(PLAN))
        self.assertIn("## User story\n\nAs a night reader", self.sb.gh.issues()[1]["body"])

    def test_create_is_idempotent_and_parent_closes_with_children(self):
        pid = self.new_plan(PLAN)
        self.assertIn("2. [b] Add the toggle", self.sb.ok("plan", "show", pid))
        self.sb.ok("plan", "create", pid)
        self.sb.ok("plan", "create", pid)  # again: no duplicates
        issues = self.sb.gh.issues()
        self.assertEqual([i["title"] for i in issues], ["Dark mode", "Add colour tokens", "Add the toggle"])
        parent, a, b = [i["number"] for i in issues]
        q = json.loads(self.sb.ok("job", "queue"))
        self.assertEqual((q["new"], q["held"]), ([a], [b]))
        # Once a is done, b is released; merging b closes the parent.
        self.sb.gh.close_issue(a)  # as if a's job merged
        self.assertEqual(json.loads(self.sb.ok("job", "queue"))["new"], [b])
        self.sb.ok("job", "create", b)
        jb = self.sb.job()
        self.sb.refine(jb)
        self.sb.ok("route", jb["id"])
        self.sb.ok("job", "advance", jb["id"], "build")
        jb = self.sb.job()
        self.sb.build(jb)
        self.sb.ok("job", "advance", jb["id"], "gate")
        self.sb.ok("gate", jb["id"])
        self.sb.ok("job", "advance", jb["id"], "review")
        self.sb.write(jb, "round-1/review-code.md", "VERDICT: PASS\n")
        self.sb.ok("job", "advance", jb["id"], "confidence")
        self.sb.write(jb, "confidence.md", "CONFIDENCE: 5\nrisk: 5 x\nsecurity: 5 x\ncorrectness: 5 x\nreversibility: 5 x\n")
        self.sb.ok("job", "advance", jb["id"], "approve")
        self.sb.write(jb, "decision.md", "DECISION: APPROVE\n")
        self.sb.ok("job", "merge", jb["id"])
        self.assertEqual(self.sb.gh.issue(parent)["state"], "closed")


class Intake(SandboxCase):
    def test_ci_failure_makes_one_issue(self):
        state = json.loads(self.sb.state.read_text())
        state["runs"] = [
            {"databaseId": 2, "status": "completed", "conclusion": "failure", "headSha": "abc123def4567",
             "url": "https://example.test/run/2", "workflowName": "CI", "createdAt": "2"},
            {"databaseId": 1, "status": "completed", "conclusion": "success", "headSha": "0000",
             "url": "https://example.test/run/1", "workflowName": "CI", "createdAt": "1"},
            {"databaseId": 3, "status": "completed", "conclusion": "success", "headSha": "abc",
             "url": "https://example.test/run/3", "workflowName": "Pages", "createdAt": "2"},
        ]
        self.sb.state.write_text(json.dumps(state))
        self.sb.ok("intake-scan")
        self.sb.ok("intake-scan")
        issues = self.sb.gh.issues()
        self.assertEqual(len(issues), 1)
        self.assertTrue(issues[0]["title"].startswith("[CI] CI fails on main at abc123d"))
        self.assertIn("factory", issues[0]["labels"])
