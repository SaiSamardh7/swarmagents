"""layout_audit.py against a defect site (every rule planted) and a clean responsive site of look-alikes.
Heavy images are generated into a temp copy of the defect site, so no big binary is committed.
Needs Playwright and a Chromium build; skipped when they are missing."""
import os
import re
import shutil
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import FIXTURES, HAVE_BROWSER, SCRIPTS, by_check, run_check  # noqa: E402

AUDIT = SCRIPTS / "layout_audit.py"
DEFECTS = FIXTURES / "layout-audit" / "defects"
CLEAN = FIXTURES / "layout-audit" / "clean"
VIEWPORTS = ("phone", "tablet", "desktop")
ALL = set(VIEWPORTS)


def noise_png(path, width, height):
    """A valid PNG of random pixels stored uncompressed, so its size is about 3*width*height bytes."""
    raw = b"".join(b"\0" + os.urandom(width * 3) for _ in range(height))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw, 0)) + chunk(b"IEND", b""))


def where(finding):
    """('/layout.html', 'phone') from a location like '/layout.html @ phone: #clip'."""
    page, vp = re.match(r"(\S+) @ (\w+)", finding["location"]).groups()
    return page, vp


def viewports_of(results, check, page, status=None):
    return {where(f)[1] for f in by_check(results, status).get(check, []) if where(f)[0] == page}


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestDefectSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        site = Path(cls.tmp.name) / "site"
        shutil.copytree(DEFECTS, site)
        for name, rows in (("heavy-warn", 480), ("heavy-fail", 1400), ("legacy", 280)):
            noise_png(site / "img" / f"{name}.png", 256, rows)
        cls.proc, cls.results, cls.out = run_check(AUDIT, site, "--max-pages", 8)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def vps(self, check, page, status=None):
        return viewports_of(self.results, check, page, status)

    def test_committed_fixture_files_are_small(self):
        for path in (FIXTURES / "layout-audit").rglob("*"):
            if path.is_file():
                self.assertLess(path.stat().st_size, 50 * 1024, path)

    def test_horizontal_overflow_only_where_the_page_really_scrolls(self):
        self.assertEqual(self.vps("horizontal-overflow", "/overflow.html", "fail"), {"phone"})
        found = by_check(self.results, "fail")["horizontal-overflow"]
        self.assertEqual(len(found), 1)
        self.assertIn("#wide", found[0]["location"])
        self.assertEqual(self.vps("horizontal-overflow", "/offscreen.html"), set())

    def test_content_offscreen_names_both_ghosts_at_every_viewport(self):
        found = [f for f in by_check(self.results, "fail")["content-offscreen"] if where(f)[0] == "/offscreen.html"]
        self.assertEqual({where(f)[1] for f in found}, ALL)
        self.assertEqual({f["location"].split(": ")[1] for f in found}, {"#ghost-left", "#ghost-right"})

    def test_layout_warnings_per_viewport(self):
        self.assertEqual(self.vps("text-clipped", "/layout.html", "warn"), ALL)
        self.assertEqual(self.vps("elements-overlap", "/layout.html", "warn"), ALL)
        self.assertEqual(self.vps("tap-target-small", "/layout.html", "warn"), {"phone"})

    def test_fonts_reported_once_per_page(self):
        failed = [f for f in by_check(self.results, "fail")["font-failed"]]
        self.assertEqual([where(f)[0] for f in failed], ["/fonts.html"])
        self.assertIn("BrokenSans", failed[0]["message"])
        fallback = by_check(self.results, "warn")["font-fallback"]
        self.assertEqual([where(f)[0] for f in fallback], ["/fonts.html"])

    def test_image_rules(self):
        self.assertEqual(self.vps("image-oversized", "/images.html", "warn"), ALL)
        warn, fail = by_check(self.results, "warn"), by_check(self.results, "fail")
        self.assertEqual(len(warn["image-oversized"]), 3)
        self.assertEqual([f["evidence"].rsplit("/", 1)[1] for f in warn["image-heavy"]], ["heavy-warn.png"])
        self.assertEqual([f["evidence"].rsplit("/", 1)[1] for f in fail["image-heavy"]], ["heavy-fail.png"])
        self.assertEqual(sorted(f["evidence"].rsplit("/", 1)[1] for f in warn["image-legacy-format"]),
                         ["heavy-fail.png", "heavy-warn.png", "legacy.png"])
        self.assertEqual(len(warn["image-no-dimensions"]), 1)
        self.assertIn("small.png", warn["image-no-dimensions"][0]["message"])

    def test_exact_set_of_findings(self):
        got = {(where(f)[0], where(f)[1], f["check"], f["status"]) for f in self.results["findings"]
               if f["status"] in ("warn", "fail")}
        expected = {("/overflow.html", "phone", "horizontal-overflow", "fail")}
        expected |= {("/offscreen.html", vp, "content-offscreen", "fail") for vp in VIEWPORTS}
        expected |= {("/layout.html", vp, c, "warn") for vp in VIEWPORTS for c in ("text-clipped", "elements-overlap")}
        expected |= {("/layout.html", "phone", "tap-target-small", "warn"),
                     ("/fonts.html", "phone", "font-failed", "fail"), ("/fonts.html", "phone", "font-fallback", "warn")}
        expected |= {("/images.html", vp, "image-oversized", "warn") for vp in VIEWPORTS}
        expected |= {("/images.html", "phone", c, s) for c, s in (
            ("image-heavy", "warn"), ("image-heavy", "fail"), ("image-legacy-format", "warn"), ("image-no-dimensions", "warn"))}
        self.assertEqual(got, expected, self.proc.stdout)

    def test_every_finding_has_idea_and_one_screenshot_per_page_and_viewport(self):
        for f in self.results["findings"]:
            self.assertIn(f["idea"], (1, 12, 73), f)
        shots = list((self.out / "shots").glob("*.png"))
        self.assertEqual(len(shots), 6 * 3)  # index + 5 defect pages, three viewports

    def test_strict_fails_the_run(self):
        proc, _, _ = run_check(AUDIT, DEFECTS / "offscreen.html", "--viewports", "phone", "--strict")
        self.assertEqual(proc.returncode, 1)

    def test_heavy_thresholds_are_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            noise_png(Path(tmp) / "pic.png", 256, 100)  # about 75 KB
            (Path(tmp) / "index.html").write_text(
                '<!DOCTYPE html><html lang="en"><body><img src="pic.png" width="256" height="100" alt="x"></body></html>',
                encoding="utf-8")
            _, results, _ = run_check(AUDIT, tmp, "--viewports", "desktop", "--heavy-warn-kb", 50, "--heavy-fail-kb", 70)
        self.assertEqual(len(by_check(results, "fail")["image-heavy"]), 1)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestCleanSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc, cls.results, cls.out = run_check(AUDIT, CLEAN, "--strict")

    def test_look_alikes_stay_clean_at_all_viewports(self):
        bad = [(f["check"], f["location"]) for f in self.results["findings"] if f["status"] in ("warn", "fail")]
        self.assertEqual(bad, [], self.proc.stdout)
        self.assertEqual(self.proc.returncode, 0)

    def test_both_pages_audited_at_all_three_viewports(self):
        audited = {where(f) for f in self.results["findings"] if f["check"] == "page-audited"}
        self.assertEqual(audited, {(p, vp) for p in ("/", "/more.html") for vp in VIEWPORTS})
        self.assertEqual(len(list((self.out / "shots").glob("*.png"))), 6)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestCli(unittest.TestCase):
    def test_bad_target_cannot_run(self):
        proc, _, _ = run_check(AUDIT, "/no/such/place")
        self.assertEqual(proc.returncode, 2)

    def test_bad_viewport_cannot_run(self):
        proc, _, _ = run_check(AUDIT, CLEAN, "--viewports", "watch")
        self.assertEqual(proc.returncode, 2)

    def test_help_works(self):
        proc, _, _ = run_check(AUDIT, "--help")
        self.assertIn("--max-pages", proc.stdout)


if __name__ == "__main__":
    unittest.main()
