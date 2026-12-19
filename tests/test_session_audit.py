"""Tests for session_audit.py: a bad and a good cookie-login app served by a local http.server
(each bad variant plants one idea-17 defect), plus static date pages for idea 18 with look-alikes.
Needs Playwright and Chromium; skipped when they are missing."""
import json
import os
import secrets
import sys
import tempfile
import threading
import unittest
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import FIXTURES, HAVE_BROWSER, SCRIPTS, by_check, run_check  # noqa: E402

AUDIT = SCRIPTS / "session_audit.py"
DATES = FIXTURES / "session-audit"
PASSWORD_ENV = "SESSION_AUDIT_TEST_PW"
PRIVATE = "Welcome back, Alice. Your balance is 120.00 and your orders are listed below."
# Built at runtime so no token-shaped literal sits in the repository.
FAKE_JWT = ".".join(["eyJ" + "hbGciOiJIUzI1NiJ9", "eyJzdWIiOiJhbGljZSJ9", "c2lnbmF0dXJl" + "c2lnbmF0dXJl"])


class App(BaseHTTPRequestHandler):
    """Cookie-login app. Class attributes set by `make_app` choose which defects it plants."""
    bad_cookie = open_protected = one_shot = logout_noop = no_store = csrf = anon_sid = False
    sessions = views = None
    password = ""

    def log_message(self, *args):
        pass

    def _send(self, body, status=200, headers=()):
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, where, headers=()):
        self.send_response(302)
        self.send_header("Location", where)
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()

    def _cookie(self, token):
        flags = "Path=/" if self.bad_cookie else "Path=/; HttpOnly; SameSite=Lax; Secure"
        return ("Set-Cookie", f"sessionid={token}; {flags}")

    def _signed_in(self):
        raw = SimpleCookie(self.headers.get("Cookie", ""))
        token = raw["sessionid"].value if "sessionid" in raw else ""
        return token in self.sessions

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            script = f"<script>localStorage.setItem('auth_token','{FAKE_JWT}')</script>" if self.bad_cookie else ""
            headers = [("Set-Cookie", "sessionid=anon" + secrets.token_hex(8) + "; Path=/")] if self.bad_cookie else []
            if self.csrf:  # readable by scripts on purpose, and never cleared on logout (Django, Angular)
                headers.append(("Set-Cookie", "csrftoken=" + secrets.token_hex(16) + "; Path=/; SameSite=Lax"))
                headers.append(("Set-Cookie", "XSRF-TOKEN=" + secrets.token_hex(16) + "; Path=/; SameSite=Lax"))
            if self.anon_sid:  # an anonymous cookie that exists before login and is untouched by it
                headers.append(("Set-Cookie", "visitor_sid=" + secrets.token_hex(16) + "; Path=/; HttpOnly; SameSite=Lax; Secure"))
            return self._send(f"<h1>Shop</h1><a href='/login'>Sign in</a>{script}", headers=headers)
        if path == "/login":
            return self._send("<h1>Sign in</h1><form method=post action=/login>"
                              "<input id=user name=user><input id=pass name=pw type=password>"
                              "<button id=submit>Sign in</button></form>")
        if path == "/account":
            headers = [("Cache-Control", "no-store")] if self.no_store else []
            if self.open_protected or self._signed_in():
                self.views.append(path)
                if self.one_shot and len(self.views) >= 2:  # login redirect and first load, then it expires
                    self.sessions.clear()
                return self._send(f"<h1>Account</h1><p>{PRIVATE}</p><a id=logout href='/logout'>Sign out</a>",
                                  headers=headers)
            return self._redirect("/login", headers)
        if path == "/logout":
            if self.logout_noop:
                return self._redirect("/login")
            gone = ("Set-Cookie", "sessionid=; Path=/; Max-Age=0")
            raw = SimpleCookie(self.headers.get("Cookie", ""))
            self.sessions.discard(raw["sessionid"].value if "sessionid" in raw else "")
            return self._redirect("/login", [gone])
        self._send("not found", 404)

    def do_POST(self):
        body = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
        if body.get("user") == ["alice"] and body.get("pw") == [self.password]:
            token = secrets.token_hex(16)
            self.sessions.add(token)
            App.issued.append(token)
            return self._redirect("/account", [self._cookie(token)])
        self._send("<h1>Sign in</h1><p>Wrong user or password.</p>", 401)


def make_app(**flags):
    sessions, password = set(), "pw-" + secrets.token_hex(6)
    handler = type("TestApp", (App,), {**flags, "sessions": sessions, "password": password, "views": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}", password


App.issued = []

STEPS = [{"goto": "/login"}, {"fill": "#user", "value": "alice"},
         {"fill": "#pass", "value_env": PASSWORD_ENV}, {"click": "#submit"}, {"expect_text": "Welcome back"}]


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestSessionAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.steps = Path(cls.tmp.name) / "steps.json"
        cls.steps.write_text(json.dumps(STEPS), encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def audit(self, password=None, **flags):
        """Run the audit against a fresh app; return (results, stdout, report dir, password)."""
        server, base, good_pw = make_app(**flags)
        self.addCleanup(server.shutdown)
        os.environ[PASSWORD_ENV] = good_pw if password is None else password
        self.addCleanup(os.environ.pop, PASSWORD_ENV, None)
        proc, results, out = run_check(AUDIT, base, "--login", self.steps, "--protected", "/account",
                                       "--logout-selector", "#logout", "--timezones", "UTC,Asia/Kolkata",
                                       "--locales", "en-US,de-DE")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return results, proc.stdout, out, good_pw

    def fails(self, results):
        return set(by_check(results, "fail"))

    def warns(self, results):
        return set(by_check(results, "warn"))

    def test_good_app_is_clean(self):
        results, *_ = self.audit(no_store=True)
        self.assertEqual(self.fails(results), set())
        self.assertEqual(self.warns(results), set())
        self.assertEqual(by_check(results, "skip"), {})

    def test_readable_anti_forgery_cookies_are_not_session_cookies(self):
        results, *_ = self.audit(csrf=True, no_store=True)
        self.assertEqual(self.fails(results), set())
        self.assertEqual(self.warns(results), set())

    def test_cookie_that_predates_login_is_not_a_kept_session(self):
        results, *_ = self.audit(anon_sid=True, no_store=True)
        self.assertEqual(self.fails(results), set())
        self.assertEqual(self.warns(results), set())

    def test_bad_cookies_are_caught(self):
        results, *_ = self.audit(bad_cookie=True, no_store=True)
        self.assertEqual(self.fails(results), {"cookie-not-httponly"})
        self.assertEqual(self.warns(results), {"cookie-not-secure", "cookie-no-samesite", "token-in-web-storage"})
        self.assertEqual(by_check(results, "warn")["cookie-not-secure"][0]["status"], "warn")  # localhost

    def test_protected_page_open_to_visitors(self):
        results, *_ = self.audit(open_protected=True, no_store=True)
        # the page also stays open after logout, which is the same hole seen from the other side
        self.assertEqual(self.fails(results), {"protected-open", "logout-keeps-session"})

    def test_session_lost_on_reload(self):
        results, *_ = self.audit(one_shot=True, no_store=True)
        self.assertEqual(self.fails(results), {"session-not-persisted"})

    def test_logout_that_keeps_the_session(self):
        results, *_ = self.audit(logout_noop=True, no_store=True)
        self.assertIn("logout-keeps-session", self.fails(results))

    def test_back_button_shows_private_page_after_logout(self):
        results, *_ = self.audit()  # a correct logout, but no Cache-Control: no-store
        self.assertEqual(self.fails(results), set())
        self.assertEqual(self.warns(results), {"back-button-shows-private"})

    def test_failed_login_skips_the_login_rules(self):
        results, *_ = self.audit(password="wrong-" + secrets.token_hex(4), no_store=True)
        skipped = by_check(results, "skip")
        self.assertEqual(set(skipped), {"login-failed", "protected-open", "session-not-persisted",
                                        "logout-keeps-session", "back-button-shows-private"})
        self.assertIn("step 5", skipped["login-failed"][0]["message"])
        self.assertEqual(self.fails(results), set())

    def test_no_cookie_value_or_password_is_ever_printed(self):
        results, stdout, out, password = self.audit(bad_cookie=True)
        text = stdout + (out / "results.json").read_text(encoding="utf-8") + (out / "index.html").read_text(encoding="utf-8")
        secrets_seen = [password, FAKE_JWT, *App.issued]
        self.assertTrue(App.issued)
        for secret in secrets_seen:
            self.assertNotIn(secret, text)

    def test_cookie_rules_run_without_a_login(self):
        server, base, _ = make_app(bad_cookie=True)
        self.addCleanup(server.shutdown)
        proc, results, _ = run_check(AUDIT, base, "--timezones", "UTC,Asia/Kolkata", "--locales", "en-US,de-DE")
        self.assertEqual(self.fails(results), {"cookie-not-httponly"})
        self.assertIn("token-in-web-storage", self.warns(results))

    def test_strict_exits_1_on_a_failure(self):
        server, base, _ = make_app(bad_cookie=True)
        self.addCleanup(server.shutdown)
        proc, _, _ = run_check(AUDIT, base, "--strict", "--timezones", "UTC,Asia/Kolkata", "--locales", "en-US,de-DE")
        self.assertEqual(proc.returncode, 1)

    def test_login_without_protected_cannot_run(self):
        proc, _, _ = run_check(AUDIT, "http://127.0.0.1:9", "--login", self.steps)
        self.assertEqual(proc.returncode, 2)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestDates(unittest.TestCase):
    def audit(self, name):
        proc, results, _ = run_check(AUDIT, DATES / name)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return results

    def test_defect_page_is_flagged_by_every_rule(self):
        results = self.audit("dates-bad")
        self.assertEqual(set(by_check(results, "fail")), {"invalid-date"})
        self.assertEqual(set(by_check(results, "warn")),
                         {"raw-timestamp", "time-ignores-timezone", "ambiguous-date", "locale-ignored"})

    def test_look_alikes_stay_clean(self):
        results = self.audit("dates-clean")
        self.assertEqual(set(by_check(results, "fail")), set())
        self.assertEqual(set(by_check(results, "warn")), set(), results["findings"])

    def test_single_language_page_is_not_flagged_for_locale(self):
        results = self.audit("dates-single")
        self.assertNotIn("locale-ignored", by_check(results, "warn"))
        self.assertIn("locale-ignored", by_check(results, "pass"))

    def test_raw_timestamp_in_a_code_block_is_ignored(self):
        results = self.audit("dates-clean")
        self.assertIn("raw-timestamp", by_check(results, "pass"))


if __name__ == "__main__":
    unittest.main()
