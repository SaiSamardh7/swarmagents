"""Run the QA click audit against a fixture site whose every control declares its
expected verdict (data-expect), so the audit's judgement is checked, not just its exit code.
Needs Playwright and a Chromium build; skipped when they are missing."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
