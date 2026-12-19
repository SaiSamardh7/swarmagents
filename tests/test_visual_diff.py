"""Run the before/after screenshot comparison (idea 10) on a two-version fixture site.

`before/` and `after/` differ on purpose: about.html has a moved and recoloured block,
tall.html grows by 20%, subtle.html changes a 4x4 px square (look-alike: below the
threshold), stable.html and index.html are pixel-identical (index only swaps a hidden
link), clock.html shows a live clock that is masked with --ignore, removed.html exists
only in before/ and added.html only in after/. Needs Playwright and Chromium."""
import tempfile
import unittest
from pathlib import Path

from tests._helpers import FIXTURES, HAVE_BROWSER, SCRIPTS, by_check, run_check

SCRIPT = SCRIPTS / "visual_diff.py"
SITE = FIXTURES / "visual-diff"
BEFORE, AFTER = SITE / "before", SITE / "after"


def per_page(results):
    """{page path: {(check, status), ...}} over all viewports."""
    out = {}
    for f in results["findings"]:
        out.setdefault(f["location"].split(" [")[0], set()).add((f["check"], f["status"]))
    return out


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestVisualDiff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name) / "baseline"
        proc, _, _ = run_check(SCRIPT, "snapshot", BEFORE, "--baseline", cls.base, "--ignore", ".clock")
        assert proc.returncode == 0, proc.stderr

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def compare(self, target, *extra, base=None):
        return run_check(SCRIPT, "compare", target, "--baseline", base or self.base, *extra)

    def test_manifest_records_pages_and_settings(self):
        import json
        m = json.loads((self.base / "manifest.json").read_text())
        self.assertEqual(sorted(m["pages"]), ["/", "/about.html", "/clock.html", "/removed.html",
                                              "/stable.html", "/subtle.html", "/tall.html"])
        self.assertEqual(sorted(m["pages"]["/"]), ["desktop", "phone"])
        entry = m["pages"]["/about.html"]["desktop"]
        self.assertTrue((self.base / entry["file"]).exists())
        self.assertEqual(entry["width"], 1280)
        self.assertEqual(m["settings"]["ignore"], [".clock"])
        self.assertEqual(m["settings"]["device_scale_factor"], 1)

    def test_same_site_twice_is_all_pass(self):
        for _ in range(2):  # determinism: two fresh captures both match the baseline
            proc, results, _ = self.compare(BEFORE, "--strict")
            self.assertEqual(proc.returncode, 0, proc.stdout)
            self.assertEqual(results["summary"]["fail"] + results["summary"]["warn"], 0)
            self.assertEqual(set(by_check(results)), {"visual-change"})
            self.assertEqual(results["summary"]["pass"], 14)

    def test_changed_site_gets_exact_verdict_per_page(self):
        proc, results, out = self.compare(AFTER)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(per_page(results), {
            "/": {("visual-change", "pass")},
            "/stable.html": {("visual-change", "pass")},
            "/clock.html": {("visual-change", "pass")},   # live clock masked by --ignore
            "/subtle.html": {("visual-change", "pass")},  # look-alike: tiny change under threshold
            "/about.html": {("visual-change", "fail")},
            "/tall.html": {("size-change", "fail")},
            "/removed.html": {("page-missing", "fail")},
            "/added.html": {("page-new", "warn")},
        })
        about = [f for f in by_check(results, "fail")["visual-change"] if "[desktop]" in f["location"]][0]
        self.assertRegex(about["message"], r"\d+(\.\d+)?% of pixels differ.*x=\d+ y=\d+ size \d+x\d+")
        self.assertTrue((out / about["shot"]).is_file())
        tall = by_check(results, "fail")["size-change"][0]
        self.assertTrue((out / tall["shot"]).is_file())  # diff over the overlap is still produced
        self.assertTrue(all(f["idea"] == 10 for f in results["findings"]))

    def test_strict_exits_1_on_changes(self):
        proc, _, _ = self.compare(AFTER, "--strict")
        self.assertEqual(proc.returncode, 1)

    def test_zero_threshold_catches_the_tiny_change(self):
        _, results, _ = self.compare(AFTER, "--threshold", "0")
        self.assertIn(("visual-change", "fail"), per_page(results)["/subtle.html"])
        self.assertEqual(per_page(results)["/stable.html"], {("visual-change", "pass")})

    def test_masking_is_what_keeps_the_clock_quiet(self):
        base = Path(self.tmp.name) / "clock-unmasked"
        clock = BEFORE / "clock.html"
        proc, _, _ = run_check(SCRIPT, "snapshot", clock, "--baseline", base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        _, results, _ = self.compare(clock, base=base)
        self.assertEqual(per_page(results)["/clock.html"], {("visual-change", "fail")})
        proc, _, _ = self.compare(clock, "--ignore", ".clock", base=base)
        self.assertEqual(proc.returncode, 2)  # settings differ from the baseline

    def test_cannot_run_without_baseline(self):
        proc, results, _ = self.compare(BEFORE, base=Path(self.tmp.name) / "empty")
        self.assertEqual(proc.returncode, 2)
        self.assertIsNone(results)
        self.assertIn("no baseline", proc.stderr)

    def test_cannot_run_when_viewports_differ(self):
        proc, _, _ = self.compare(BEFORE, "--viewports", "desktop")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("settings differ", proc.stderr)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestDeadStartPage(unittest.TestCase):
    """R14: a start page that cannot be opened is exit 2 through cannot_run, naming the URL."""

    def test_connection_refused_on_the_start_page_cannot_run(self):
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{s.getsockname()[1]}/"  # nothing listens here once it is closed
        proc, _, _ = run_check(SCRIPT, "snapshot", url, "--baseline", tempfile.mkdtemp())
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("cannot run:", proc.stderr)
        self.assertIn(url, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
