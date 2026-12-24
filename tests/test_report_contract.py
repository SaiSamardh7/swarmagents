"""The check-results v1 contract every check script shares (scripts/_report.py)."""
import contextlib
import http.server
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.parse import unquote_plus

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))
import _report  # noqa: E402
from _helpers import HAVE_BROWSER as _HAVE_BROWSER, run_check  # noqa: E402


class TestReportContract(unittest.TestCase):
    def make(self):
        rep = _report.Report("demo_audit", "target.md", quiet=True)
        rep.add("rule-a", "fail", "broken", location="target.md:3", evidence="x" * 500, idea=36)
        rep.add("rule-b", "warn", "maybe")
        rep.add("rule-c", "pass", "fine")
        return rep

    def test_results_json_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.make().finish(tmp)
            data = json.loads((Path(tmp) / "results.json").read_text(encoding="utf-8"))
            self.assertTrue((Path(tmp) / "index.html").exists())
        self.assertEqual(data["schema"], "swarmagents-check/1")
        self.assertEqual(data["tool"], "demo_audit")
        self.assertEqual(data["summary"], {"pass": 1, "warn": 1, "fail": 1, "skip": 0})
        first = data["findings"][0]
        self.assertEqual(set(first), {"check", "status", "message", "location", "evidence", "idea", "shot"})
        self.assertLessEqual(len(first["evidence"]), 300)

    def test_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.make().finish(tmp), 0)               # not strict
            self.assertEqual(self.make().finish(tmp, strict=True), 1)  # strict + fail
            warn_only = _report.Report("demo_audit", "t", quiet=True)
            warn_only.add("rule-b", "warn", "maybe")
            self.assertEqual(warn_only.finish(tmp, strict=True), 0)    # warn never fails

    def test_unknown_status_is_rejected(self):
        with self.assertRaises(ValueError):
            _report.Report("demo_audit", "t", quiet=True).add("x", "broken", "nope")

    def test_html_escapes_findings(self):
        rep = _report.Report("demo_audit", "t", quiet=True)
        rep.add("x", "fail", "<script>alert(1)</script>")
        self.assertNotIn("<script>alert(1)</script>", _report.render_html(rep.data()))


try:
    import playwright.sync_api as _pw_api
except ImportError:
    _pw_api = None


@unittest.skipIf(_pw_api is None, "Playwright is not importable")
class TestLaunchFailure(unittest.TestCase):
    def test_missing_browser_and_chrome_is_cannot_run(self):
        def boom(**kw):
            raise _pw_api.Error("Executable doesn't exist")
        fake = type("PW", (), {"chromium": type("B", (), {"launch": staticmethod(boom)})})()
        with self.assertRaises(SystemExit) as caught:
            _report.launch(fake)
        self.assertEqual(caught.exception.code, 2)

    def test_script_exits_2_with_install_command_and_no_traceback(self):
        with _pw_api.sync_playwright() as pw:
            try:
                pw.chromium.launch(channel="chrome").close()
                self.skipTest("an installed Chrome would satisfy the fallback")
            except _pw_api.Error:
                pass
        scripts = Path(_report.__file__).parent
        with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryDirectory() as out:
            env = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=empty)
            proc = subprocess.run([sys.executable, str(scripts / "perf_audit.py"), str(scripts), "-o", out],
                                  capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 2, proc.stderr)
        self.assertIn("playwright install", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)


PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360f8"
                    "cfc0f01f0005000201a5f645400000000049454e44ae426082")


class _Outside(http.server.BaseHTTPRequestHandler):
    """The second origin: records every request it receives (method, path with query, body, upgrade)."""
    log = None

    def log_message(self, *a):
        pass

    def _any(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.log.append((self.command, self.path, body, self.headers.get("Upgrade", "")))
        data = {"/style.css": b"body{margin:0}", "/pixel.png": PNG}.get(self.path.split("?")[0], b"")
        kind = {"/style.css": "text/css", "/pixel.png": "image/png"}.get(self.path.split("?")[0], "text/plain")
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_OPTIONS = _any


class _Origin(http.server.BaseHTTPRequestHandler):
    """The audited origin: serves the leak fixtures with __OTHER__ replaced; /go307 redirects to the second origin."""
    other = ""

    def log_message(self, *a):
        pass

    def do_GET(self):
        page = Path(__file__).resolve().parent / "fixtures" / "form-audit" / "leaks" / self.path.lstrip("/")
        if not page.is_file():
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body = page.read_text(encoding="utf-8").replace("__OTHER__", self.server.other).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(307)
        self.send_header("Location", self.server.other + "/collect-307")
        self.send_header("Content-Length", "0")
        self.end_headers()


class TestGuardUnits(unittest.TestCase):
    """The guard's matching and its Playwright requirement, without a browser."""

    class _Ctx:
        browser = None

        def route(self, *a):
            pass

        def route_web_socket(self, *a):
            pass

    class _Req:
        def __init__(self, url, body=None):
            self.url, self.post_data_buffer = url, body

    def test_typed_value_is_matched_whatever_its_case(self):
        g = _report.Guard(self._Ctx(), "http://127.0.0.1:1/", [], typed=["qa@Example.com"])
        self.assertTrue(g._carries(self._Req("http://other.test/c?e=QA%40EXAMPLE.COM")))
        self.assertTrue(g._carries(self._Req("http://other.test/c", b"e=qa%40example.com")))
        self.assertFalse(g._carries(self._Req("http://other.test/style.css")))

    def test_playwright_without_websocket_routing_cannot_run(self):
        class Old:
            browser = None

            def route(self, *a):
                pass
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(io.StringIO()) as err:
            _report.Guard(Old(), "http://127.0.0.1:1/", [])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("1.48", err.getvalue())


@unittest.skipUnless(_HAVE_BROWSER, "playwright + chromium not installed")
class TestSharedOriginGuard(unittest.TestCase):
    """R27a and R30: what the second server really receives while click_audit and form_audit run
    against a page that tries three routes out (redirect after POST, typed values in a GET, WebSocket)."""
    SCRIPTS = {"click_audit": ("--no-screens", "--no-external"), "form_audit": ()}

    def setUp(self):
        self.outside = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Outside)
        self.outside.log = []
        self.origin = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Origin)
        self.origin.other = f"http://127.0.0.1:{self.outside.server_address[1]}"
        for srv in (self.outside, self.origin):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.shutdown)

    def run_all(self, page):
        out = {}
        for name, extra in self.SCRIPTS.items():
            self.outside.log.clear()
            proc, res, _ = run_check(Path(_report.__file__).parent / f"{name}.py",
                                     f"http://127.0.0.1:{self.origin.server_address[1]}/{page}", *extra)
            out[name] = (proc, res, list(self.outside.log))
        return out

    def test_post_redirected_to_another_origin_delivers_no_body(self):
        for name, (proc, res, got) in self.run_all("redirect.html").items():
            with self.subTest(script=name):
                self.assertEqual([g for g in got if g[0] != "GET" or g[2]], [], proc.stdout)
                self.assertFalse([g for g in got if "collect-307" in g[1]], got)

    def test_typed_values_in_a_cross_origin_get_are_blocked_but_static_assets_load(self):
        for name, (proc, res, got) in self.run_all("get.html").items():
            with self.subTest(script=name):
                # an empty or blank value is nothing the audit typed; any real value must not arrive
                sent = [unquote_plus(g[1].split("e=", 1)[1]).strip() for g in got if "/collect-get" in g[1]]
                self.assertEqual([v for v in sent if len(v) >= 6], [], got)
                paths = {g[1] for g in got}
                self.assertIn("/style.css", paths, "the guard must not block ordinary cross-origin assets")
                self.assertIn("/pixel.png", paths)

    def test_cross_origin_websocket_is_refused(self):
        for name, (proc, res, got) in self.run_all("ws.html").items():
            with self.subTest(script=name):
                self.assertEqual([g for g in got if g[3].lower() == "websocket"], [], got)
                self.assertEqual([g for g in got if g[1] == "/sock"], [], got)

    def test_blocked_routes_are_reported_by_host_only(self):
        for page in ("redirect.html", "get.html", "ws.html"):
            for name, (proc, res, got) in self.run_all(page).items():
                with self.subTest(script=name, page=page):
                    blob = json.dumps(res)
                    for secret in ("qa@example.com", "qa%40example.com", "user@example.com", "user%40example.com"):
                        self.assertNotIn(secret, blob)
                    self.assertNotIn("/collect", blob)


if __name__ == "__main__":
    unittest.main()
