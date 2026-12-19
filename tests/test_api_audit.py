"""api_audit against a stdlib tasks API with every defect planted behind its own endpoint,
next to correct look-alikes that must stay clean. No network beyond 127.0.0.1."""
import hashlib
import hmac
import json
import os
import re
import socket
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from tests._helpers import FIXTURES, SCRIPTS, by_check, run_check

SCRIPT = SCRIPTS / "api_audit.py"
FIXTURE = FIXTURES / "api-audit"
SPEC = FIXTURE / "openapi.json"
# Fake secrets are built at runtime so no secret-shaped literal sits in the repository.
TOKEN = "fx" + "-" + "token" + "-" + "4821"
WEBHOOK_SECRET = "wh" + "sec" + "_" + "fixture9"
TASK = {"id": 1, "title": "Write tests", "done": False}  # optional "note" is absent on purpose
TRACE = ('Traceback (most recent call last):\n  File "/srv/app/views.py", line 88, in list_items\n'
         '    int(limit)\nValueError: invalid literal')
# path -> (needs a signature header, how it is checked, drops repeated event ids)
WEBHOOKS = {"/webhooks/good": (True, "hmac", True),
            "/webhooks/unsigned": (False, "hmac", True),
            "/webhooks/bad-signature": (True, "presence", True),
            "/webhooks/rejects-valid": (True, "wrong", True),
            "/webhooks/replay": (True, "hmac", False)}


def load_module():
    import importlib
    import sys
    sys.path.insert(0, str(SCRIPTS))
    try:
        return importlib.import_module("api_audit")
    finally:
        sys.path.remove(str(SCRIPTS))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def reply(self, status, obj=None, ctype="application/json; charset=utf-8", headers=()):
        body = (obj if isinstance(obj, str) else json.dumps(obj)).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def authed(self):
        return self.headers.get("Authorization", "") == f"Bearer {TOKEN}"

    def bad_limit(self, q):
        try:
            if "limit" in q and not 1 <= int(q["limit"][0]) <= 100:
                raise ValueError
        except ValueError:
            return "limit must be an integer between 1 and 100"
        if "status" in q and q["status"][0] not in ("open", "done"):
            return "status must be open or done"
        return None

    def limited(self, path, retry_after):
        now = time.time()
        stamps = [t for t in self.server.stamps.setdefault(path, []) if now - t < 1.0] + [now]
        self.server.stamps[path] = stamps
        if len(stamps) >= 8:
            return self.reply(429, {"error": "slow down"}, headers=[("Retry-After", "1")] if retry_after else [])
        self.reply(200, {"items": []})

    def do_GET(self):
        url = urlsplit(self.path)
        path, q = url.path, parse_qs(url.query)
        self.server.hits.append(("GET", path))
        has_auth = "Authorization" in self.headers
        try:
            if path == "/":
                self.reply(200, {"service": "tasks"})
            elif path == "/tasks":
                self.reply(200, [TASK])
            elif path.startswith("/tasks/"):
                ident = path.rsplit("/", 1)[1]
                if not ident.isdigit():
                    self.reply(400, {"error": "id must be a number"})
                elif ident == "1":
                    self.reply(200, TASK)
                else:
                    self.reply(404, {"error": "no such task"})
            elif path == "/secure/tasks":
                self.reply(200, {"items": [TASK]}) if self.authed() else self.reply(401, {"error": "unauthorized"})
            elif path == "/secure/not-enforced":
                self.reply(200, {"items": []}) if not has_auth or self.authed() else self.reply(401, {"error": "no"})
            elif path == "/secure/bad-token":
                self.reply(200, {"items": []}) if has_auth else self.reply(401, {"error": "no"})
            elif path == "/secure/wrong-status":
                self.reply(200, {"items": []}) if self.authed() else self.reply(400, {"error": "bad credentials"})
            elif path == "/secure/error-body":
                self.reply(200, {"items": []}) if self.authed() else self.reply(200, {"error": "unauthorized"})
            elif path == "/secure/leaky":
                if not self.authed():
                    self.reply(401, {"error": "unauthorized"})
                elif self.bad_limit(q):
                    self.reply(400, {"error": self.bad_limit(q), "request_authorization":
                                     self.headers.get("Authorization"), "trace": TRACE})
                else:
                    self.reply(200, {"items": []})
            elif path == "/defects/server-error":
                self.reply(500, {"error": "boom"})
            elif path == "/defects/rejects-valid":
                self.reply(400, {"error": "q not accepted"})
            elif path == "/defects/undocumented-status":
                self.reply(202, TASK)
            elif path == "/defects/schema-mismatch":
                self.reply(200, {"id": "one", "done": False})
            elif path == "/defects/wrong-content-type":
                self.reply(200, TASK, ctype="text/plain")
            elif path == "/defects/lenient":
                self.reply(200, {"items": []})
            elif path == "/defects/slow":
                time.sleep(0.6)
                self.reply(200, {"items": []})
            elif path == "/defects/hang":
                time.sleep(3)
                self.reply(200, {"items": []})
            elif path == "/clean/validates":
                err = self.bad_limit(q)
                self.reply(400, {"error": err}) if err else self.reply(200, {"items": []})
            elif path == "/limits/missing":
                self.reply(200, {"items": []})
            elif path == "/limits/ok":
                self.limited(path, True)
            elif path == "/limits/no-retry":
                self.limited(path, False)
            else:
                self.reply(404, {"error": "not found"})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        path = urlsplit(self.path).path
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.hits.append(("POST", path))
        if path in WEBHOOKS:
            return self.webhook(path, raw)
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if path == "/defects/write-lenient":
            return self.reply(201, {"id": 3, "title": "Write tests"})
        title, prio, status = (data or {}).get("title"), (data or {}).get("priority", 1), (data or {}).get("status", "open")
        ok = (isinstance(data, dict) and isinstance(title, str) and 0 < len(title) <= 50
              and isinstance(prio, int) and not isinstance(prio, bool) and 1 <= prio <= 5 and status in ("open", "done"))
        self.reply(201, {"id": 2, "title": title}) if ok else self.reply(400, {"error": "invalid task"})

    def webhook(self, path, raw):
        needs_sig, mode, dedup = WEBHOOKS[path]
        sig = self.headers.get("X-Signature")
        good = hmac.new(WEBHOOK_SECRET.encode(), raw + (b"\n" if mode == "wrong" else b""), hashlib.sha256).hexdigest()
        if sig is None and needs_sig:
            return self.reply(401, {"error": "missing signature"})
        if sig is not None and (len(sig) != 64 if mode == "presence" else not hmac.compare_digest(sig, good)):
            return self.reply(401, {"error": "bad signature"})
        event = json.loads(raw)["id"]
        if dedup and event in self.server.events:
            return self.reply(200, {"status": "duplicate"})
        self.server.events.add(event)
        self.reply(200, {"status": "processed", "n": len(self.server.events)})


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


def start_server():
    server = _Server(("127.0.0.1", 0), Handler)
    server.hits, server.stamps, server.events = [], {}, set()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def flagged(results):
    """{location: {check ids}} for every warn/fail on an API operation."""
    out = {}
    for f in results["findings"]:
        if f["status"] in ("warn", "fail") and re.match(r"[A-Z]+ /", f["location"]):
            out.setdefault(f["location"], set()).add(f["check"])
    return out


def audit(url, *args, spec=SPEC, env=None):
    with mock.patch.dict(os.environ, env or {}):
        return run_check(SCRIPT, "--spec", spec, "--base-url", url, *args)


class TestApiAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server, url = start_server()
        cls.proc, cls.results, cls.out = audit(
            url, "--allow-writes", "--auth-env", "FX_TOKEN", "--timeout", "1", "--slow-ms", "300",
            "--rate-limit-probe", "15", "--client-dir", FIXTURE / "frontend", env={"FX_TOKEN": TOKEN})
        cls.found = flagged(cls.results)
        cls.server.shutdown()

    def test_exact_checks_per_endpoint(self):
        expected = {
            "GET /secure/not-enforced": {"auth-not-enforced"},
            "GET /secure/bad-token": {"bad-token-accepted"},
            "GET /secure/wrong-status": {"auth-status-wrong"},
            "GET /secure/error-body": {"auth-status-wrong"},
            "GET /secure/leaky": {"error-leaks-internals"},
            "GET /defects/server-error": {"server-error"},
            "GET /defects/rejects-valid": {"valid-request-rejected"},
            "GET /defects/undocumented-status": {"undocumented-status"},
            "GET /defects/schema-mismatch": {"response-schema-mismatch"},
            "GET /defects/wrong-content-type": {"wrong-content-type"},
            "GET /defects/lenient": {"invalid-input-accepted"},
            "POST /defects/write-lenient": {"invalid-input-accepted"},
            "GET /defects/slow": {"slow-response"},
            "GET /defects/hang": {"no-response"},
            "GET /limits/missing": {"rate-limit-missing"},
            "GET /limits/no-retry": {"rate-limit-no-retry-after"},
        }
        self.assertEqual(self.found, expected, self.proc.stdout)

    def test_look_alikes_stay_clean(self):
        clean = ["GET /tasks", "GET /tasks/{id}", "POST /tasks", "GET /secure/tasks",
                 "GET /clean/validates", "GET /limits/ok"]
        passed = {f["location"] for f in self.results["findings"] if f["check"] == "operation-ok"}
        self.assertTrue(set(clean) <= passed, f"{set(clean) - passed} flagged")

    def test_client_calls_unknown_endpoint(self):
        hits = by_check(self.results, "fail").get("client-calls-unknown-endpoint", [])
        self.assertEqual(sorted(re.search(r"calls (\w+ [^\s,]+)", h["message"]).group(1) for h in hits),
                         ["DELETE /tasks/1", "GET /api/v2/legacy-tasks", "GET /reports/daily"])
        self.assertTrue(all(h["location"].endswith("app.js:" + h["location"].rsplit(":", 1)[1]) for h in hits))

    def test_secret_never_printed_or_saved(self):
        leak = by_check(self.results)["error-leaks-internals"][0]
        self.assertIn("[redacted]", leak["evidence"])  # the server echoed the credential back
        every_file = "".join(p.read_text(encoding="utf-8") for p in self.out.iterdir() if p.is_file())
        for text in (self.proc.stdout, self.proc.stderr, every_file):
            self.assertNotIn(TOKEN, text)

    def test_every_finding_has_idea_and_status_contract(self):
        self.assertEqual(self.proc.returncode, 0)
        for f in self.results["findings"]:
            self.assertIn(f["status"], ("pass", "warn", "fail", "skip"))
            if f["status"] in ("warn", "fail"):
                self.assertIsNotNone(f["idea"], f["check"])


class TestSafetyAndErrors(unittest.TestCase):
    def test_writes_not_sent_by_default(self):
        server, url = start_server()
        proc, results, _ = audit(url, "--strict", "--timeout", "1", "--auth-env", "FX_TOKEN",
                                 "--slow-ms", "300", env={"FX_TOKEN": TOKEN})
        server.shutdown()
        self.assertEqual({m for m, _ in server.hits}, {"GET"})
        self.assertIn("writes-skipped", by_check(results, "skip"))
        self.assertFalse(any(loc.startswith("POST") for loc in flagged(results)))
        self.assertEqual(proc.returncode, 1)  # --strict with real failures

    def test_without_credentials_secured_operations_are_skipped_but_auth_is_probed(self):
        server, url = start_server()
        _, results, _ = audit(url, "--timeout", "1")
        server.shutdown()
        self.assertIn("auth-credentials-missing", by_check(results, "skip"))
        self.assertEqual(flagged(results)["GET /secure/not-enforced"], {"auth-not-enforced"})
        self.assertNotIn("GET /secure/tasks", flagged(results))

    def test_unexercised_operations_never_pass(self):
        server, url = start_server()
        _, results, _ = audit(url, "--timeout", "1")  # no credential given
        passed = {f["location"] for f in results["findings"] if f["check"] == "operation-ok"}
        self.assertNotIn("GET /secure/tasks", passed)
        self.assertIn("GET /tasks", passed)
        spec = json.loads(SPEC.read_text(encoding="utf-8"))
        spec["paths"]["/form"] = {"post": {"requestBody": {"content": {"application/x-www-form-urlencoded": {
            "schema": {"type": "object"}}}}, "responses": {"200": {"description": "ok"}}}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "openapi.json"
            path.write_text(json.dumps(spec), encoding="utf-8")
            _, results, _ = audit(url, "--timeout", "1", "--allow-writes", spec=path)
        server.shutdown()
        loc = "POST /form"
        self.assertIn(loc, {f["location"] for f in results["findings"] if f["check"] == "request-not-built"})
        self.assertNotIn(loc, {f["location"] for f in results["findings"] if f["check"] == "operation-ok"})

    def test_request_failed_operation_is_recorded_as_skipped(self):
        mod = load_module()
        aud = mod.Auditor(mock.Mock(base_url="http://x", timeout=0.5), {}, mock.Mock(), "", [])
        op = mod.Op("GET", "/x", {}, [], False)
        aud.judge(op, mod.Req("GET", "/x"), mod.Resp(error="refused"), "valid")
        self.assertIn(op.loc, aud.skipped)

    def test_leak_scan_is_fast_on_hostile_body_and_still_catches_leaks(self):
        mod = load_module()
        t0 = time.perf_counter()
        for body in ("/a" * 100_000, "/a" * 100_000 + "x.py:1", "File \"" + "a" * 200_000):
            self.assertIsNone(mod.find_leak(body))
        self.assertLess(time.perf_counter() - t0, 2.0)
        self.assertTrue(mod.find_leak(TRACE))
        self.assertTrue(mod.find_leak("x" * 5000 + " SELECT id FROM users"))

    def test_yaml_spec_cannot_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "openapi.yaml"
            spec.write_text("openapi: 3.0.3\npaths: {}\n", encoding="utf-8")
            proc, results, _ = audit("http://127.0.0.1:9", spec=spec)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("YAML", proc.stderr)
        self.assertIsNone(results)

    def test_unset_auth_env_and_unreachable_api_cannot_run(self):
        proc, _, _ = audit("http://127.0.0.1:9", "--auth-env", "FX_UNSET_TOKEN")
        self.assertEqual(proc.returncode, 2)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc, _, _ = audit(f"http://127.0.0.1:{port}")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("cannot reach", proc.stderr)


class TestWebhooks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.spec = Path(cls.tmp.name) / "empty.json"
        cls.spec.write_text(json.dumps({"openapi": "3.0.3", "info": {}, "paths": {}}), encoding="utf-8")
        cls.server, cls.url = start_server()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.tmp.cleanup()

    def probe(self, path, *extra):
        proc, results, _ = audit(self.url, "--webhook-path", path, "--webhook-secret-env", "FX_WH", *extra,
                                 spec=self.spec, env={"FX_WH": WEBHOOK_SECRET})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn(WEBHOOK_SECRET, proc.stdout)
        return {f["check"] for f in results["findings"] if f["status"] in ("warn", "fail")}, results

    def test_each_planted_webhook_defect(self):
        expected = {"/webhooks/good": set(),
                    "/webhooks/unsigned": {"webhook-accepts-unsigned"},
                    "/webhooks/bad-signature": {"webhook-accepts-bad-signature"},
                    "/webhooks/rejects-valid": {"webhook-rejects-valid"},
                    "/webhooks/replay": {"webhook-replay-accepted"}}
        for path, checks in expected.items():
            with self.subTest(path):
                self.assertEqual(self.probe(path, "--allow-writes")[0], checks)

    def test_replay_probe_needs_allow_writes(self):
        checks, results = self.probe("/webhooks/replay")
        self.assertEqual(checks, set())
        self.assertIn("webhook-replay-accepted", by_check(results, "skip"))


class TestUnits(unittest.TestCase):
    def test_validator_and_client_scan_helpers(self):
        import sys
        sys.path.insert(0, str(SCRIPTS))
        import api_audit
        spec = json.loads(SPEC.read_text(encoding="utf-8"))
        task = {"$ref": "#/components/schemas/Task"}
        self.assertEqual(api_audit.validate(spec, TASK, task), [])  # optional 'note' absent is fine
        self.assertEqual(len(api_audit.validate(spec, {"id": "1"}, task)), 2)  # wrong type + missing title
        self.assertTrue(api_audit.path_matches("/tasks/{id}", "/tasks/{}"))
        self.assertFalse(api_audit.path_matches("/tasks/{id}", "/tasks/1/comments"))
        calls = api_audit.client_calls('fetch("/a", {method: "PUT"}); axios.get(`/b/${x}`); fetch("/c/" + id)')
        self.assertEqual(sorted((m, u) for m, u, _ in calls), [("GET", "/b/${x}"), ("GET", "/c/${}"), ("PUT", "/a")])


if __name__ == "__main__":
    unittest.main()
