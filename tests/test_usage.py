import json
import time

from sandbox import SandboxCase


def event(status, used=None, resets_in=3600, kind="five_hour"):
    return json.dumps({"type": "rate_limit_event", "rate_limit_info": {
        "status": status, "utilization": used, "resetsAt": int(time.time()) + resets_in, "rateLimitType": kind}})


class UsageCase(SandboxCase):
    def usage(self, status, used=None, resets_in=3600):
        w = {"five_hour": {"status": status, "utilization": used, "resets_at": time.time() + resets_in}}
        (self.sb.repo / "factory" / "jobs").mkdir(exist_ok=True)
        (self.sb.repo / "factory" / "jobs" / "usage.json").write_text(json.dumps(w))

    def new_job(self, **refine):
        self.sb.ok("job", "create", self.sb.gh.create_issue("Do it", "Please.", ["factory"]))
        j = self.sb.job()
        self.sb.refine(j, **refine)
        return j

    def queue(self):
        return json.loads(self.sb.ok("job", "queue"))


class Routing(UsageCase):
    def routed(self, j):
        self.sb.ok("route", j["id"])
        return self.sb.job(j["id"])["agents"]

    def test_builder_follows_risk_and_complexity(self):
        j = self.new_job()
        for risk, complexity, model in (("low", 3, "haiku"), ("low", 2, "sonnet"), ("medium", 3, "sonnet"),
                                        ("medium", 2, "opus"), ("high", 3, "opus")):
            self.sb.refine(j, risk=risk, scores=(3, complexity, 3))
            self.assertEqual(self.routed(j)["builder"], model, (risk, complexity))

    def test_config_without_builder_uses_defaults(self):
        p = self.sb.repo / "factory" / "config.json"
        cfg = json.loads(p.read_text())
        del cfg["builder"], cfg["usage"]
        p.write_text(json.dumps(cfg))
        self.assertEqual(self.routed(self.new_job())["builder"], "haiku")

    def test_only_low_risk_gets_cheaper_near_the_limit(self):
        self.usage("allowed_warning")
        j = self.new_job(risk="low", scores=(3, 2, 3))
        self.assertEqual(self.routed(j), {"builder": "haiku", "reviewers": {"code": "haiku"}})
        self.sb.refine(j, risk="medium", scores=(3, 2, 3))
        self.assertEqual(self.routed(j), {"builder": "opus", "reviewers": {"code": "sonnet"}})
        self.usage("allowed", 0.8, resets_in=-5)  # that window is over
        self.sb.refine(j, risk="low", scores=(3, 2, 3))
        self.assertEqual(self.routed(j)["builder"], "sonnet")

    def test_high_risk_waits_and_frees_its_slot(self):
        self.usage("allowed_warning", 0.95)
        j = self.new_job(risk="high")
        self.assertIn("HOLD until", self.sb.ok("route", j["id"]))
        self.assertIn("usage limit", self.sb.refused("job", "advance", j["id"], "build"))
        q = self.queue()
        self.assertEqual((q["waiting"], q["active"], q["slots"]), ([j["id"]], [], 1))
        self.assertEqual(self.sb.ok("job", "queue", "--count").strip(), "0")
        # After the reset it is ready again, at full strength.
        p = self.sb.repo / "factory" / "jobs" / j["id"] / "job.json"
        p.write_text(json.dumps(dict(json.loads(p.read_text()), hold_until=time.time() - 1)))
        self.usage("allowed")
        self.assertEqual(self.queue()["active"], [j["id"]])
        self.sb.ok("route", j["id"])
        self.sb.ok("job", "advance", j["id"], "build")
        self.assertEqual(self.sb.job()["agents"]["builder"], "opus")


class Autorun(UsageCase):
    def command(self, script, minutes=1):
        p = self.sb.repo / "factory" / "config.json"
        cfg = json.loads(p.read_text())
        cfg["autorun"] = {"command": ["bash", "-c", script], "timeout_minutes": minutes}
        p.write_text(json.dumps(cfg))

    def test_records_usage_then_waits_out_a_spent_limit(self):
        self.sb.gh.create_issue("Do it", "Please.", ["factory"])
        self.command("echo not json; echo '%s'" % event("rejected"))
        self.assertIn("finished with 0", self.sb.ok("autorun"))
        self.assertIn("usage limit reached", self.sb.ok("autorun"))

    def test_timeout_stops_the_whole_run(self):
        self.sb.gh.create_issue("Do it", "Please.", ["factory"])
        self.command("sleep 60 & sleep 60", minutes=0.02)
        start = time.time()
        self.assertEqual(self.sb.run("autorun")[0], 124)
        self.assertLess(time.time() - start, 20)
