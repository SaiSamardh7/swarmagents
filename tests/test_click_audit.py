"""Run the QA click audit against a fixture site whose every control declares its
expected verdict (data-expect), so the audit's judgement is checked, not just its exit code.
Needs Playwright and a Chromium build; skipped when they are missing."""
import json
import re
import subprocess
import sys
import tempfile
import os
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import browser_available, run_check  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / "skills" / "swarmagents" / "scripts" / "click_audit.py"
SITE = ROOT / "tests" / "fixtures" / "click-audit-site"

try:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as _pw:
        _pw.chromium.launch().close()
    HAVE_BROWSER = True
except Exception:  # missing package or browser build
    HAVE_BROWSER = False


def expectations():
    """{'#id': verdict} for every control in the fixture pages."""
    out = {}
    for page in SITE.glob("*.html"):
        for tag in re.findall(r"<[^>]*data-expect=[^>]*>", page.read_text(encoding="utf-8")):
            out["#" + re.search(r'id="([^"]+)"', tag).group(1)] = re.search(r'data-expect="(\w+)"', tag).group(1)
    return out


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestClickAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.proc = subprocess.run(
            [sys.executable, str(AUDIT), str(SITE), "-o", cls.tmp.name, "--strict", "--no-external"],
            capture_output=True, text=True, timeout=300)
        cls.data = json.loads((Path(cls.tmp.name) / "results.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_control_gets_its_expected_verdict(self):
        got = {r["selector"]: r["status"] for r in self.data["results"]}
        for selector, expected in expectations().items():
            with self.subTest(control=selector):
                self.assertIn(selector, got, f"{selector} was never tested\n{self.proc.stdout}")
                self.assertEqual(got[selector], expected, self.proc.stdout)

    def test_revealed_controls_are_tested_inside_their_state(self):
        apply = next(r for r in self.data["results"] if r["selector"] == "#modal-apply")
        self.assertEqual(apply["revealed_by"], ["#open-modal"])

    def test_crawls_linked_pages_once(self):
        urls = [p["url"] for p in self.data["pages"]]
        self.assertEqual(len(urls), 3, urls)  # /, about.html, junk.html; /index.html is the same page

    def junk_on(self, page_name):
        page = next(p for p in self.data["pages"] if p["url"].endswith(page_name))
        return page["junk"]

    def test_finds_every_kind_of_leftover_junk(self):
        kinds = {j["kind"] for j in self.junk_on("junk.html")}
        self.assertEqual(kinds, {
            "placeholder text", "broken value", "template leftover", "default page title",
            "broken image", "placeholder image", "placeholder link", "empty heading",
            "empty section"}, self.proc.stdout)
        snippets = " ".join(j["snippet"] for j in self.junk_on("junk.html"))
        for expected in ("Lorem ipsum", "TODO", "$NaN", "[object Object]", "{{ user.firstName }}"):
            self.assertIn(expected, snippets)

    def test_leaves_look_alikes_alone(self):
        snippets = " ".join(j["snippet"] for j in self.junk_on("junk.html"))
        for innocent in ("null hypothesis", "$25", "hidden paragraph", "let name"):
            self.assertNotIn(innocent, snippets)
        self.assertEqual(self.junk_on("about.html"), [])
        self.assertEqual(self.data["pages"][0]["junk"], [])  # index.html is clean

    def test_click_that_renders_undefined_is_junk(self):
        greet = next(r for r in self.data["results"] if r["selector"] == "#greet")
        self.assertEqual(greet["status"], "junk")
        self.assertIn("Hello, undefined", " ".join(greet["problems"]))

    def test_strict_fails_and_report_is_written(self):
        self.assertEqual(self.proc.returncode, 1, self.proc.stdout + self.proc.stderr)
        self.assertGreater(self.data["failing"], 0)
        report = (Path(self.tmp.name) / "index.html").read_text(encoding="utf-8")
        self.assertIn("Save changes", report)
        self.assertIn("Leftover junk on this page", report)
        self.assertTrue(any((Path(self.tmp.name) / r["shot"]).exists()
                            for r in self.data["results"] if r["shot"]))


EXTRAS = SITE / "extras"


def audit(page, *args):
    """Run the audit on one extras fixture; return (proc, results.json, {selector: result})."""
    proc, data, _ = run_check(AUDIT, EXTRAS / page, "--no-external", "--no-junk", "--no-screens", *args)
    return proc, data, {r["selector"]: r for r in data["results"]}


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestReloadCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc, cls.data, cls.got = audit("reload.html", "--check-reload")

    def test_note_that_lives_only_in_memory_is_unsaved(self):
        res = self.got["#add-note"]
        self.assertEqual(res["status"], "unsaved", self.proc.stdout)
        self.assertIn("never saved", " ".join(res["problems"]))

    def test_saved_note_and_toggle_are_not_flagged(self):
        self.assertEqual(self.got["#add-saved"]["status"], "works", self.proc.stdout)
        self.assertEqual(self.got["#toggle"]["status"], "works", self.proc.stdout)

    def test_unsaved_is_failing_and_reaches_the_contract_findings(self):
        self.assertEqual(self.data["counts"]["unsaved"], 1)
        self.assertGreaterEqual(self.data["failing"], 1)
        hit = [f for f in self.data["findings"] if f["check"] == "click-unsaved"]
        self.assertEqual([(f["status"], f["idea"]) for f in hit], [("fail", 4)])

    def test_without_the_flag_nothing_is_reloaded(self):
        _, _, got = audit("reload.html")
        self.assertEqual(got["#add-note"]["status"], "works")


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestNetworkModes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.offline = audit("network.html", "--network", "offline")
        cls.slow = audit("network.html", "--network", "slow")
        cls.online = audit("network.html")

    def test_offline_silent_failure_is_flagged(self):
        res = self.offline[2]["#sync-now"]
        self.assertEqual(res["status"], "silent", self.offline[0].stdout)
        self.assertEqual(res["problems"], ["the request failed offline and the page showed nothing"])

    def test_offline_error_message_counts_as_working(self):
        for sel in ("#refresh", "#save-profile"):
            self.assertEqual(self.offline[2][sel]["status"], "works", self.offline[0].stdout)

    def test_slow_click_without_feedback_gets_a_warning_but_keeps_its_verdict(self):
        res = self.slow[2]["#load-report"]
        self.assertEqual(res["status"], "works", self.slow[0].stdout)
        self.assertEqual(len(res["warnings"]), 1)
        warns = [f for f in self.slow[1]["findings"] if f["status"] == "warn"]
        self.assertTrue(any("Load report" in f["message"] for f in warns))

    def test_slow_click_with_instant_feedback_stays_clean(self):
        res = self.slow[2]["#save-profile"]
        self.assertEqual((res["status"], res["warnings"]), ("works", []), self.slow[0].stdout)

    def test_default_run_is_unchanged(self):
        proc, data, got = self.online
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertTrue(all(r["status"] == "works" and r["warnings"] == [] for r in got.values()))
        self.assertEqual(data["browsers"], ["chromium"])


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestContractAndBrowserField(unittest.TestCase):
    def test_results_carry_check_results_v1_keys_and_old_keys(self):
        _, data, _ = audit("reload.html")
        self.assertEqual((data["schema"], data["tool"]), ("swarmagents-check/1", "click_audit"))
        self.assertEqual(sum(data["summary"].values()), len(data["findings"]))
        for key in ("counts", "failing", "page_junk", "results", "pages"):
            self.assertIn(key, data)
        self.assertTrue(all(r["browser"] == "chromium" for r in data["results"]))
        self.assertTrue(all(p["browser"] == "chromium" for p in data["pages"]))

    def test_full_site_findings_map_verdicts(self):
        proc, data, _ = run_check(AUDIT, SITE, "--no-external", "--no-screens")
        by_status = {f["check"]: f["status"] for f in data["findings"]}
        self.assertEqual(by_status["click-works"], "pass")
        self.assertEqual(by_status["click-dead"], "fail")
        self.assertEqual(by_status["click-skipped"], "skip")
        self.assertIn("junk-broken-image", by_status)
        self.assertIn(12, {f["idea"] for f in data["findings"] if f["check"] == "junk-broken-image"})

    def test_bad_browser_name_is_rejected(self):
        proc = subprocess.run([sys.executable, str(AUDIT), str(EXTRAS), "--browser", "netscape"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("chromium, webkit, firefox", proc.stderr)


class TestOtherEngines(unittest.TestCase):
    def check_engine(self, name):
        proc, data, got = audit("network.html", "--network", "offline", "--browser", name)
        self.assertEqual(data["browsers"], [name], proc.stdout)
        self.assertTrue(all(r["browser"] == name for r in data["results"]))
        self.assertEqual(got["#sync-now"]["status"], "silent", proc.stdout)
        self.assertEqual(got["#refresh"]["status"], "works", proc.stdout)
        self.assertIn(f"[{name}]", proc.stdout)
        self.assertIn(name, (Path(run_check.holders[-1].name) / "index.html").read_text(encoding="utf-8"))

    @unittest.skipUnless(browser_available("webkit"), "webkit not installed")
    def test_webkit(self):
        self.check_engine("webkit")

    @unittest.skipUnless(browser_available("firefox"), "firefox not installed")
    def test_firefox(self):
        self.check_engine("firefox")


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestMissingBrowser(unittest.TestCase):
    """Hide the other engines from Playwright by pointing it at a cache that holds only Chromium."""

    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            exe = Path(pw.chromium.executable_path)
        cache = next((d.parent for d in exe.parents if d.name.startswith("chromium")), None)
        cls.tmp = tempfile.TemporaryDirectory()
        if cache and cache.is_dir():
            for entry in cache.iterdir():
                if entry.name.startswith(("chromium", "ffmpeg")):
                    (Path(cls.tmp.name) / entry.name).symlink_to(entry)
        cls.env = dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_audit(self, *args):
        out = tempfile.mkdtemp(dir=self.tmp.name)
        proc = subprocess.run([sys.executable, str(AUDIT), str(EXTRAS / "network.html"), "--no-external",
                               "--no-screens", "-o", out, *args], capture_output=True, text=True,
                              timeout=300, env=self.env)
        return proc, json.loads((Path(out) / "results.json").read_text(encoding="utf-8")) \
            if (Path(out) / "results.json").exists() else None

    def test_missing_browser_is_reported_and_skipped(self):
        proc, data = self.run_audit("--browser", "chromium,webkit")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(data["browsers"], ["chromium"])
        self.assertEqual([m["browser"] for m in data["missing_browsers"]], ["webkit"])
        self.assertIn("playwright install webkit", proc.stdout)
        self.assertTrue(any(f["check"] == "browser-not-installed" and f["status"] == "skip"
                            for f in data["findings"]))

    def test_missing_browser_fails_only_under_strict(self):
        proc, _ = self.run_audit("--browser", "chromium,webkit", "--strict")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)

    def test_nothing_launchable_cannot_run(self):
        proc, _ = self.run_audit("--browser", "webkit")
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("playwright install webkit", proc.stderr)

    def test_missing_path_cannot_run(self):
        for extra in ((), ("--strict",)):
            with self.subTest(extra=extra):
                proc = subprocess.run([sys.executable, str(AUDIT), str(ROOT / "no-such-dir" / "x"), "-o",
                                       tempfile.mkdtemp(dir=self.tmp.name), *extra],
                                      capture_output=True, text=True, timeout=120, env=self.env)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("cannot run:", proc.stderr)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestOffsiteSubmit(unittest.TestCase):
    """R30: a submit control whose form posts to another origin is not clicked; the rest is still audited."""

    def test_cross_origin_form_is_skipped_and_nothing_reaches_the_other_server(self):
        import http.server
        import threading
        seen = []

        class Outside(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _any(self):
                seen.append((self.command, self.path, self.rfile.read(int(self.headers.get("Content-Length", 0)))))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = do_PUT = _any

        outside = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Outside)
        other = f"http://127.0.0.1:{outside.server_address[1]}"

        class First(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = (SITE / "offsite" / "form.html").read_text(encoding="utf-8").replace("__OTHER__", other).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        first = http.server.ThreadingHTTPServer(("127.0.0.1", 0), First)
        for srv in (first, outside):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            proc, res, _ = run_check(AUDIT, f"http://127.0.0.1:{first.server_address[1]}/", "--no-screens", "--no-external")
        finally:
            first.shutdown()
            outside.shutdown()
        self.assertEqual([r for r in seen if r[0] != "GET"], [], proc.stdout)
        self.assertFalse([r for r in seen if b"example.com" in r[2] or "example.com" in r[1]], seen)
        by_sel = {}
        for f in res["findings"]:
            by_sel.setdefault(f["location"].split(" ", 1)[1], []).append(f)
        host = f"127.0.0.1:{outside.server_address[1]}"
        for sel in ("#news-go", "#own-formaction"):
            fs = by_sel[sel]
            self.assertEqual([(f["check"], f["status"]) for f in fs], [("click-offsite-form", "skip")], proc.stdout)
            self.assertIn(host, fs[0]["message"])
            self.assertNotIn("/collect", json.dumps(fs))
        self.assertEqual([(f["check"], f["status"]) for f in by_sel["#ok-btn"]], [("click-works", "pass")], proc.stdout)
        # with --no-external a link to another site is never requested (it is never clicked either way)
        self.assertEqual([r for r in seen if r[1].startswith("/about")], [], seen)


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
