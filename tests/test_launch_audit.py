"""Run the launch audit against a planted-defect "bad" site and a look-alike "good" site,
both served by a small stdlib http.server with the HTTP behaviour each rule needs.
Needs Playwright and a Chromium build; skipped when they are missing."""
import functools
import http.server
import os
import sys
import threading
import unittest
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import FIXTURES, HAVE_BROWSER, SCRIPTS, by_check, run_check  # noqa: E402

AUDIT = SCRIPTS / "launch_audit.py"
SITES = FIXTURES / "launch-audit"
# Fake exposed files, built at runtime: signatures only, nothing secret-shaped.
EXPOSED = {
    "/.env": b"APP_ENV=production\nDEBUG=true\n",
    "/.git/config": b"[core]\n\trepositoryformatversion = 0\n",
    "/.git/HEAD": b"ref: refs/heads/main\n",
    "/.DS_Store": b"\x00\x00\x00\x01Bud1" + b"\x00" * 16,
    "/config.json": b'{"debug": true}',
    "/backup.zip": b"PK\x03\x04" + b"\x00" * 16,
    "/.htpasswd": b"admin:" + b"$apr1$" + b"abc$def\n",
    "/server-status": b"<html><title>Apache Server Status for localhost</title></html>",
    "/phpinfo.php": b"<html><h1>PHP Version 8.2</h1></html>",
    "/wp-config.php.bak": b"<?php\ndefine('DB_NAME', 'x');\n",
}


class Site(http.server.SimpleHTTPRequestHandler):
    mode = "good"  # good: real 404 page | bad: bare 404, exposed files | soft: bad, but unknown paths answer 200

    def log_message(self, *args):
        pass

    def _missing(self):
        if self.mode == "soft":
            self.path = "/index.html"
            return http.server.SimpleHTTPRequestHandler.do_GET(self)
        if self.mode == "good":
            body = (Path(self.directory) / "404.html").read_bytes()
            self.send_response(404)
        else:
            return self.send_error(404)  # the server's raw default page: no link back
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if self.mode != "good" and path in EXPOSED:
            self.send_response(200)
            self.send_header("Content-Length", str(len(EXPOSED[path])))
            self.end_headers()
            return self.wfile.write(EXPOSED[path])
        real = self.translate_path(path)
        index = os.path.join(real, "index.html")
        if not os.path.exists(real) or (self.mode == "good" and os.path.isdir(real) and not os.path.exists(index)):
            return self._missing()
        if self.mode == "soft" and path == "/favicon.ico":
            return self._missing()
        super().do_GET()


def serve(site, mode):
    handler = functools.partial(type("H", (Site,), {"mode": mode}), directory=str(SITES / site))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/"


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestLaunchAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.servers = []
        cls.runs = {}
        for key, site, mode, extra in [("bad", "bad", "bad", ["--name", "Lumen"]),
                                       ("prod", "bad", "bad", ["--production"]),
                                       ("soft", "bad", "soft", []),
                                       ("good", "good", "good", ["--name", "Lumen", "--strict"])]:
            server, url = serve(site, mode)
            cls.servers.append(server)
            proc, results, _ = run_check(AUDIT, url, *extra)
            cls.runs[key] = (proc, results)

    @classmethod
    def tearDownClass(cls):
        for s in cls.servers:
            s.shutdown()

    def ids(self, key, status):
        return set(by_check(self.runs[key][1], status))

    def test_bad_site_fails_exactly_these_rules(self):
        self.assertEqual(self.ids("bad", "fail"),
                         {"missing-viewport", "og-image-broken", "exposed-path", "checklist-metadata",
                          "checklist-exposed-paths"})

    def test_bad_site_warns_on_these_rules(self):
        self.assertEqual(self.ids("bad", "warn"),
                         {"bare-404-page", "missing-description", "missing-favicon", "missing-og-title",
                          "missing-og-image", "duplicate-title", "name-inconsistent", "doubled-word",
                          "mixed-spelling", "localhost-link", "source-map-exposed", "debug-leftover",
                          "directory-listing", "checklist-error-pages", "checklist-copy",
                          "checklist-dev-leftovers"})

    def test_every_exposed_path_is_reported_without_contents(self):
        found = by_check(self.runs["bad"][1])["exposed-path"]
        self.assertEqual({f["location"] for f in found}, set(EXPOSED))
        for f in found:
            self.assertRegex(f["evidence"], r"^GET /\S+ -> 200$")

    def test_name_variants_and_copy_findings(self):
        results = by_check(self.runs["bad"][1])
        variants = {f["evidence"] for f in results["name-inconsistent"]}
        self.assertEqual(variants, {"lumen", "LUMEN", "Lu men"})
        self.assertEqual({f["evidence"] for f in results["doubled-word"]}, {"is is", "the the"})
        labels = " ".join(f["message"] for f in results["mixed-spelling"])
        for pair in ("e-mail", "web site", "colour", "log in"):
            self.assertIn(pair, labels)

    def test_off_origin_og_image_is_skipped_not_fetched(self):
        skips = by_check(self.runs["bad"][1], "skip")["og-image-broken"]
        self.assertEqual(len(skips), 1)
        self.assertIn("cdn.invalid", skips[0]["evidence"])

    def test_soft_404_fails(self):
        self.assertIn("no-404-status", self.ids("soft", "fail"))
        self.assertNotIn("bare-404-page", self.ids("soft", "warn"))
        self.assertNotIn("no-404-status", self.ids("bad", "fail"))

    def test_localhost_link_is_warn_by_default_and_fail_in_production(self):
        self.assertIn("localhost-link", self.ids("bad", "warn"))
        self.assertIn("localhost-link", self.ids("prod", "fail"))
        self.assertNotIn("localhost-link", self.ids("prod", "warn"))

    def test_good_site_is_clean(self):
        proc, results = self.runs["good"]
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual([f["check"] for f in results["findings"] if f["status"] in ("fail", "warn")], [])
        self.assertEqual({c for c, f in by_check(results, "pass").items()},
                         {f"checklist-{n}" for n in
                          ("error-pages", "metadata", "copy", "dev-leftovers", "exposed-paths")})

    def test_bad_site_strict_exit_and_checklist_table(self):
        proc, results, out = run_check(AUDIT, serve_once(), "--strict", "--quiet")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("Launch checklist", (out / "index.html").read_text(encoding="utf-8"))

    def test_root_and_index_html_are_one_page(self):
        for target in (SITES / "one-page" / "index.html", SITES / "one-page"):
            with self.subTest(target=target.name):
                proc, results, _ = run_check(AUDIT, target, "--quiet")
                self.assertNotIn("duplicate-title", by_check(results), proc.stdout)

    def test_two_different_pages_with_one_title_still_warn(self):
        for target in (SITES / "two-pages" / "index.html", SITES / "two-pages"):
            with self.subTest(target=target.name):
                _, results, _ = run_check(AUDIT, target, "--quiet")
                found = by_check(results, "warn").get("duplicate-title")
                self.assertTrue(found)
                self.assertIn("2 pages share", found[0]["message"])


def serve_once():
    server, url = serve("bad", "bad")
    TestLaunchAudit.servers.append(server)
    return url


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
