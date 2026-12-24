"""Serves the page, the runner's state.json, and drops the page's actions into the runner's inbox."""
import json
import os
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SHARED = Path(os.environ.get("FACTORY_SHARED", "/shared"))
PAGE = Path(__file__).with_name("page.html").read_bytes()
HOSTS = set(os.environ.get("ALLOWED_HOSTS", "localhost:8790,127.0.0.1:8790").split(","))
CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; " \
      "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def reply(self, code, body=b"{}", kind="application/json"):
        self.send_response(code)
        for k, v in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))),
                     ("Cache-Control", "no-store"), ("Content-Security-Policy", CSP),
                     ("X-Content-Type-Options", "nosniff")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def host_ok(self):   # stops other sites reaching the page through DNS rebinding
        return self.headers.get("Host", "") in HOSTS

    def do_GET(self):
        if not self.host_ok():
            return self.reply(403)
        if self.path == "/":
            return self.reply(200, PAGE, "text/html")
        if self.path == "/api/state":
            try:
                return self.reply(200, (SHARED / "state.json").read_bytes())
            except OSError:
                return self.reply(503)
        self.reply(404)

    def do_POST(self):
        # A browser only sends this header cross-site after a preflight, which is never granted.
        if not self.host_ok() or self.headers.get("X-Factory") != "1":
            return self.reply(403)
        size = int(self.headers.get("Content-Length") or 0)
        if self.path != "/api/action" or not 0 < size <= 65536:
            return self.reply(400)
        try:
            action = json.loads(self.rfile.read(size))
            assert isinstance(action, dict)
        except (ValueError, AssertionError):
            return self.reply(400)
        name = "%020d-%s" % (time.time_ns(), uuid.uuid4().hex[:8])
        tmp = SHARED / "inbox" / (name + ".tmp")
        tmp.write_text(json.dumps(action))
        tmp.rename(tmp.with_suffix(".json"))
        self.reply(202)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8790), Handler).serve_forever()
