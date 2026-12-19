"""Run the accessibility audit on a fixture page with every defect planted and on a
page of look-alikes that must stay clean. Needs Playwright and Chromium; skipped without."""
import subprocess
import sys
import tempfile
import unittest

from tests._helpers import FIXTURES, HAVE_BROWSER, SCRIPTS, by_check, run_check

AUDIT = SCRIPTS / "a11y_audit.py"
SITE = FIXTURES / "a11y-audit"

FAILS = {"keyboard-unreachable", "not-keyboard-operable", "keyboard-trap", "image-no-alt",
         "control-no-name", "input-no-label", "missing-lang", "low-contrast"}
WARNS = {"focus-not-visible", "positive-tabindex", "heading-skip", "no-h1", "multiple-h1",
         "no-main-landmark", "duplicate-id"}
WHERE = {"keyboard-unreachable": "#skipped", "not-keyboard-operable": "#fakebtn",
         "keyboard-trap": "#t1", "focus-not-visible": "#nofocus", "positive-tabindex": "#positive",
         "image-no-alt": "#noalt", "control-no-name": "#noname", "input-no-label": "#nolabel",
         "low-contrast": "#faint"}


class TestHelp(unittest.TestCase):
    def test_help_works_without_a_browser(self):
        proc = subprocess.run([sys.executable, str(AUDIT), "--help"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("--max-pages", proc.stdout)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestA11yAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # --max-pages 2 also follows the link to no-heading.html (the page with no <h1>)
        cls.proc, cls.res, cls.out = run_check(AUDIT, SITE / "defects.html", "--max-pages", 2, "--strict")
        cls.clean_proc, cls.clean, _ = run_check(AUDIT, SITE / "clean.html", "--max-pages", 1, "--strict")

    def test_defect_pages_report_exactly_the_planted_checks(self):
        self.assertEqual(set(by_check(self.res, "fail")), FAILS, self.proc.stdout)
        self.assertEqual(set(by_check(self.res, "warn")), WARNS, self.proc.stdout)
        self.assertEqual(self.proc.returncode, 1)

    def test_findings_name_the_offending_element(self):
        for check, selector in WHERE.items():
            with self.subTest(check=check):
                locations = [f["location"] for fs in by_check(self.res).values() for f in fs
                             if f["check"] == check and f["status"] != "pass"]
                self.assertIn(selector, locations)

    def test_every_finding_carries_an_idea_number(self):
        for f in self.res["findings"]:
            self.assertIn(f["idea"], (7, 8, 9), f)

    def test_failures_have_cropped_screenshots(self):
        for f in self.res["findings"]:
            if f["status"] == "fail":
                self.assertTrue(f["shot"], f)
                self.assertTrue((self.out / f["shot"]).exists(), f)

    def test_gradient_text_is_skipped_not_guessed(self):
        skips = by_check(self.res, "skip")
        self.assertEqual(list(skips), ["low-contrast"])
        self.assertEqual(skips["low-contrast"][0]["location"], "#grad")
        self.assertNotIn("#grad", [f["location"] for f in by_check(self.res, "fail").get("low-contrast", [])])

    def test_clean_page_has_no_fail_or_warn(self):
        self.assertEqual(self.clean_proc.returncode, 0, self.clean_proc.stdout)
        self.assertEqual(self.clean["summary"]["fail"], 0, self.clean_proc.stdout)
        self.assertEqual(self.clean["summary"]["warn"], 0, self.clean_proc.stdout)
        self.assertEqual(self.clean["summary"]["skip"], 0, self.clean_proc.stdout)

    def test_iframe_is_not_a_keyboard_trap(self):
        proc, res, _ = run_check(AUDIT, SITE / "iframe.html", "--max-pages", 1, "--strict")
        self.assertEqual(by_check(res, "fail"), {}, proc.stdout)
        self.assertEqual(by_check(res, "warn"), {}, proc.stdout)
        self.assertEqual([f["check"] for f in res["findings"] if f["status"] == "skip"], ["frames-not-audited"])

    def test_scrollable_regions_are_ordinary_tab_stops(self):
        proc, res, _ = run_check(AUDIT, SITE / "scrollers.html", "--max-pages", 1, "--strict")
        self.assertEqual(by_check(res, "fail"), {}, proc.stdout)
        self.assertEqual(by_check(res, "warn"), {}, proc.stdout)

    def test_no_strict_exits_zero(self):
        proc, _, _ = run_check(AUDIT, SITE / "defects.html", "--max-pages", 1)
        self.assertEqual(proc.returncode, 0)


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


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestEveryPageCheckOnADeadAddress(unittest.TestCase):
    def test_all_eight_page_checks_exit_2_when_the_start_page_cannot_open(self):
        url = "http://127.0.0.1:9/"  # nothing listens here
        for name in ("click_audit", "form_audit", "a11y_audit", "layout_audit", "launch_audit",
                     "perf_audit", "session_audit", "visual_diff"):
            with self.subTest(check=name):
                extra = ("snapshot", url, "--baseline", tempfile.mkdtemp()) if name == "visual_diff" else (url,)
                proc, _, _ = run_check(SCRIPTS / f"{name}.py", *extra)
                self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
                self.assertIn("cannot run:", proc.stderr)
                self.assertIn(url, proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
