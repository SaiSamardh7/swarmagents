"""Run the form audit against fixtures: one defective form per rule, plus look-alikes that must stay clean.
Needs Playwright and a Chromium build; skipped when they are missing."""
import http.server
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import FIXTURES, HAVE_BROWSER, SCRIPTS, run_check  # noqa: E402

AUDIT = SCRIPTS / "form_audit.py"
SITE = FIXTURES / "form-audit"

DEFECTS = {
    "#f-crash": {"form-crash"},
    "#f-inject": {"html-injection"},
    "#f-nofeedback": {"no-validation-feedback"},
    "#f-email": {"invalid-email-accepted"},
    "#f-long": {"long-input-breaks-layout"},
    "#f-space": {"whitespace-accepted"},
    "#f-badvalid": {"valid-submission-fails"},
    "#f-assoc": {"error-not-associated"},
}
CLEAN = ["#c-native", "#c-js", "#c-echo", "#c-search"]


def verdicts(results):
    """{form selector: {check ids that warned or failed}}"""
    out = {}
    for f in results["findings"]:
        sel = f["location"].split(" [")[0]
        out.setdefault(sel, set())
        if f["status"] in ("warn", "fail"):
            out[sel].add(f["check"])
    return out


class _Api(http.server.SimpleHTTPRequestHandler):
    """Static fixtures plus POST /api/save, which answers 500 to any non-ASCII body."""

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(SITE), **kw)

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.send_response(500 if any(b > 127 for b in body) else 200)
        self.send_header("Content-Length", "0")
        self.end_headers()


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestFormAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dproc, cls.defects, _ = run_check(AUDIT, SITE / "defects.html", "--strict")
        cls.cproc, cls.clean, _ = run_check(AUDIT, SITE / "clean.html", "--strict")

    def test_each_defective_form_gets_exactly_its_rule(self):
        got = verdicts(self.defects)
        for sel, expected in DEFECTS.items():
            with self.subTest(form=sel):
                self.assertEqual(got.get(sel), expected, self.dproc.stdout)

    def test_defect_severities(self):
        sev = {f["check"]: f["status"] for f in self.defects["findings"] if f["status"] in ("warn", "fail")}
        for check in ("form-crash", "html-injection", "valid-submission-fails"):
            self.assertEqual(sev[check], "fail")
        for check in ("no-validation-feedback", "invalid-email-accepted", "long-input-breaks-layout",
                      "whitespace-accepted", "error-not-associated"):
            self.assertEqual(sev[check], "warn")
        self.assertTrue(all(f["idea"] == 6 for f in self.defects["findings"]))

    def test_custom_widget_form_is_skipped_with_a_reason(self):
        skips = [f for f in self.defects["findings"] if f["status"] == "skip" and f["location"] == "#f-custom"]
        self.assertEqual([f["check"] for f in skips], ["form-skipped"])
        self.assertIn("custom widget", skips[0]["message"])

    def test_strict_exits_1_on_defects(self):
        self.assertEqual(self.dproc.returncode, 1)

    def test_clean_page_has_no_warnings_or_failures(self):
        self.assertEqual(self.clean["summary"]["fail"] + self.clean["summary"]["warn"], 0, self.cproc.stdout)
        self.assertEqual(self.cproc.returncode, 0)

    def test_every_clean_form_was_tested_and_passed(self):
        passed = {f["location"] for f in self.clean["findings"] if f["check"] == "form-ok"}
        self.assertEqual(passed, set(CLEAN), self.cproc.stdout)

    def test_directory_target_crawls_linked_pages(self):
        proc, res, _ = run_check(AUDIT, SITE, "--quiet")
        self.assertEqual(proc.returncode, 0)
        forms = {f["location"].split(" [")[0] for f in res["findings"]}
        self.assertTrue(set(DEFECTS) <= forms and set(CLEAN) <= forms)

    def test_server_error_is_a_form_crash(self):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Api)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            proc, res, _ = run_check(AUDIT, f"http://127.0.0.1:{server.server_address[1]}/server.html")
        finally:
            server.shutdown()
        self.assertEqual(verdicts(res).get("#f-server"), {"form-crash"}, proc.stdout)
        crash = [f for f in res["findings"] if f["check"] == "form-crash"]
        self.assertIn("HTTP 500", crash[0]["evidence"])

    def test_empty_submission_without_required_attribute_crashes(self):
        proc, res, _ = run_check(AUDIT, SITE / "no-required.html")
        crash = [f for f in res["findings"] if f["check"] == "form-crash"]
        self.assertEqual([f["location"] for f in crash], ["#f-emptycrash [empty-all]"], proc.stdout)
        self.assertEqual(verdicts(res), {"#f-emptycrash": {"form-crash"}})

    def test_forms_never_submit_to_another_origin(self):
        """R3: an HTML form with a foreign action is skipped; a script POST to another origin is blocked."""
        seen = []

        class Outside(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _any(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                seen.append(self.command)
                self.send_response(200)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = do_PUT = do_OPTIONS = _any

        outside = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Outside)
        threading.Thread(target=outside.serve_forever, daemon=True).start()
        other = f"http://127.0.0.1:{outside.server_address[1]}/subscribe"
        page = (
            '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>t</title></head><body>'
            f'<form id="f-html" action="{other}" method="post"><label>Name <input name="name"></label>'
            "<button>Join</button></form>"
            '<form id="f-script"><label>Name <input name="name"></label><button>Send</button>'
            '<div id="o" role="status"></div></form><script>'
            "document.getElementById('f-script').addEventListener('submit', e => { e.preventDefault();"
            f"fetch('{other}', {{method: 'POST', body: 'x'}}).then(() => {{ o.textContent = 'Saved'; }})"
            ".catch(() => { o.textContent = 'Network error'; }); });</script></body></html>")

        class First(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = page.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        first = http.server.ThreadingHTTPServer(("127.0.0.1", 0), First)
        threading.Thread(target=first.serve_forever, daemon=True).start()
        try:
            proc, res, _ = run_check(AUDIT, f"http://127.0.0.1:{first.server_address[1]}/")
        finally:
            first.shutdown()
            outside.shutdown()
        self.assertEqual([m for m in seen if m not in ("GET", "HEAD")], [], proc.stdout)
        found = {(f["location"], f["check"], f["status"]) for f in res["findings"]}
        self.assertIn(("#f-html", "form-skipped", "skip"), found, proc.stdout)
        msg = [f for f in res["findings"] if f["location"] == "#f-html"][0]["message"]
        self.assertIn("another site", msg)
        self.assertIn(f"127.0.0.1:{outside.server_address[1]}", msg)
        self.assertEqual(sum(f["location"] == "#f-html" for f in res["findings"]), 1)
        self.assertIn(("#f-script", "cross-origin-blocked", "skip"), found, proc.stdout)
        self.assertEqual(verdicts(res).get("#f-script", set()), set(), proc.stdout)
        self.assertEqual(verdicts(res).get("#f-html", set()), set())

    def test_missing_target_cannot_run(self):
        proc, _, _ = run_check(AUDIT, SITE / "nope.html")
        self.assertEqual(proc.returncode, 2)

    def test_help_works(self):
        proc, _, _ = run_check(AUDIT, "--help")
        self.assertIn("--max-pages", proc.stdout)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestDeadStartPage(unittest.TestCase):
    """R14: a start page that cannot be opened is exit 2 through cannot_run, naming the URL."""

    def test_connection_refused_on_the_start_page_cannot_run(self):
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{s.getsockname()[1]}/"  # nothing listens here once it is closed
        proc, _, _ = run_check(AUDIT, url)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("cannot run:", proc.stderr)
        self.assertIn(url, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
