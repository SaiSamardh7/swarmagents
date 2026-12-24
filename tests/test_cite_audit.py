"""Run the citation audit against report fixtures whose URLs point at a local server.

The server (127.0.0.1, random port) serves the source pages in
tests/fixtures/cite-audit/sources/ and returns chosen statuses: 404, 403, 429, a
redirect to the home page, a "Page not found" 200 and a PDF. No test touches the
internet. Report templates carry a {BASE} placeholder rendered at test time.
"""
import http.server
import tempfile
import threading
import unittest
from pathlib import Path

from tests._helpers import FIXTURES, SCRIPTS, by_check, run_check

AUDIT = SCRIPTS / "cite_audit.py"
FIX = FIXTURES / "cite-audit"
SOURCES = FIX / "sources"


class Handler(http.server.BaseHTTPRequestHandler):
    hits = {}

    def log_message(self, *args):
        pass

    def send(self, code, body=b"", ctype="text/html; charset=utf-8", headers=()):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        Handler.hits[path] = Handler.hits.get(path, 0) + 1
        if path == "/":
            self.send(200, (SOURCES / "home.html").read_bytes())
        elif path == "/missing":
            self.send(404, b"<h1>Not Found</h1>")
        elif path == "/forbidden":
            self.send(403, b"no")
        elif path == "/ratelimited":
            self.send(429, b"slow down")
        elif path == "/moved":
            self.send(302, headers=[("Location", "/")])
        elif path == "/soft404":
            self.send(200, (SOURCES / "soft404.html").read_bytes())
        elif path == "/files/paper.pdf":
            self.send(200, b"%PDF-1.4 fake", "application/pdf")
        elif path.startswith("/sources/") and (SOURCES / path[9:]).is_file():
            self.send(200, (SOURCES / path[9:]).read_bytes())
        else:
            self.send(404, b"nope")


class TestCiteAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Handler.hits = {}
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.tmp = tempfile.TemporaryDirectory()
        cls.md = cls.render("report.md.tmpl", "report.md")
        cls.html = cls.render("report.html.tmpl", "report.html")
        cls.proc, cls.res, _ = run_check(AUDIT, cls.md)
        cls.hits = dict(Handler.hits)
        cls.hproc, cls.hres, _ = run_check(AUDIT, cls.html)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.tmp.cleanup()

    @classmethod
    def render(cls, template, name):
        out = Path(cls.tmp.name) / name
        out.write_text((FIX / template).read_text(encoding="utf-8").replace("{BASE}", cls.base), encoding="utf-8")
        return out

    def hits_of(self, res, check, status=None):
        return by_check(res, status).get(check, [])

    def blob(self, findings):
        return " ".join(f["message"] + f["evidence"] + f["location"] for f in findings)

    def test_exit_and_schema(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stderr)
        self.assertEqual(self.res["tool"], "cite_audit")
        strict, _, _ = run_check(AUDIT, self.md, "--strict", "--offline")
        self.assertEqual(strict.returncode, 1)  # missing targets fail even offline
        self.assertTrue(all(f["idea"] in (33, 34, 41) for f in self.res["findings"]))

    def test_dead_links(self):
        text = self.blob(self.hits_of(self.res, "link-dead", "fail"))
        self.assertIn("/missing", text)
        self.assertIn("127.0.0.1:1/gone", text)  # unreachable host
        self.assertEqual(len(self.hits_of(self.res, "link-dead", "fail")), 2)
        self.assertNotIn("forbidden", text)

    def test_refused_is_skip_not_dead(self):
        text = self.blob(self.hits_of(self.res, "link-refused", "skip"))
        self.assertIn("/forbidden", text)
        self.assertIn("/ratelimited", text)

    def test_soft_404(self):
        text = self.blob(self.hits_of(self.res, "link-soft-404", "warn"))
        self.assertIn("/moved", text)
        self.assertIn("/soft404", text)
        self.assertNotIn("acme.html", text)

    def test_source_fetched_once(self):
        self.assertEqual(self.hits["/sources/acme.html"], 1)

    def test_pdf_is_unreadable_skip(self):
        self.assertIn("paper.pdf", self.blob(self.hits_of(self.res, "source-unreadable", "skip")))

    def test_missing_targets_and_unused(self):
        text = self.blob(self.hits_of(self.res, "citation-missing-target", "fail"))
        self.assertIn("[9]", text)
        self.assertIn("[^2]", text)
        self.assertEqual(len(self.hits_of(self.res, "citation-missing-target", "fail")), 2)
        unused = self.blob(self.hits_of(self.res, "reference-unused", "warn"))
        self.assertIn("[7]", unused)
        self.assertNotIn("[pdf]", unused)
        self.assertNotIn("[1]", unused)
        self.assertNotIn("[^1]", unused)

    def test_fabricated_quote_fails_lookalikes_clean(self):
        quotes = self.hits_of(self.res, "quote-not-in-source", "fail")
        self.assertEqual(len(quotes), 1, [q["evidence"] for q in quotes])
        self.assertIn("complete refunds", quotes[0]["evidence"])  # curly quotes, whitespace, apostrophes, ellipsis stay clean

    def test_figures(self):
        warned = self.blob(self.hits_of(self.res, "figure-not-in-source", "warn"))
        self.assertIn("7.5%", warned)
        self.assertIn("$900 million", warned)
        for ok in ("12%", "4,200", "$4.2B", "$4.2 billion"):  # formatting differences are not defects
            self.assertNotIn(f"figure '{ok}'", warned)
        self.assertEqual(len(self.hits_of(self.res, "figure-not-in-source", "warn")), 2)

    def test_uncited_claims(self):
        flagged = self.hits_of(self.res, "claim-uncited", "warn")
        text = self.blob(flagged)
        self.assertIn("Studies show", text)
        self.assertIn("largest provider in Europe", text)
        self.assertEqual(len(flagged), 2, [f["evidence"] for f in flagged])
        for clean in ("Monday", "99.9%", "62%", "Largest Providers"):
            self.assertNotIn(clean, text)

    def test_html_report(self):
        self.assertIn("/missing", self.blob(self.hits_of(self.hres, "link-dead", "fail")))
        self.assertEqual(len(self.hits_of(self.hres, "link-dead", "fail")), 1)
        self.assertIn("complete refunds", self.blob(self.hits_of(self.hres, "quote-not-in-source", "fail")))
        self.assertEqual(self.hits_of(self.hres, "figure-not-in-source", "warn"), [])  # "12 percent" matches
        claims = self.blob(self.hits_of(self.hres, "claim-uncited", "warn"))
        self.assertIn("Research suggests", claims)
        self.assertNotIn("99%", claims)  # <pre> is code

    def test_offline_skips_fetch_rules_but_runs_structure(self):
        before = dict(Handler.hits)
        proc, res, _ = run_check(AUDIT, self.md, "--offline")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(Handler.hits, before)  # nothing was fetched
        for rule in ("link-dead", "link-soft-404", "quote-not-in-source", "figure-not-in-source"):
            self.assertTrue(self.hits_of(res, rule, "skip"), rule)
            self.assertFalse(self.hits_of(res, rule, "fail") + self.hits_of(res, rule, "warn"), rule)
        self.assertTrue(self.hits_of(res, "citation-missing-target", "fail"))
        self.assertTrue(self.hits_of(res, "reference-unused", "warn"))
        self.assertTrue(self.hits_of(res, "claim-uncited", "warn"))

    def test_clean_report_passes(self):
        clean = Path(self.tmp.name) / "clean.md"
        clean.write_text(f"Adoption grew 12% [1].\n\nThe market is a market.\n\n## References\n\n"
                         f"1. Review. {self.base}/sources/acme.html\n", encoding="utf-8")
        proc, res, _ = run_check(AUDIT, clean, "--strict")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual([f for f in res["findings"] if f["status"] in ("fail", "warn")], [])

    def test_numeric_intervals_are_not_citations(self):
        proc, res, _ = run_check(AUDIT, FIX / "clean-intervals.md", "--offline")
        self.assertEqual(self.hits_of(res, "citation-missing-target", "fail"), [])
        late = Path(self.tmp.name) / "late.md"  # a document that really has references still fails on [9]
        late.write_text("Growth is up [1]. Range [0, 1] is fine but [9] is not.\n\n## References\n\n1. A. http://x.invalid/a\n",
                        encoding="utf-8")
        _, res, _ = run_check(AUDIT, late, "--offline")
        fails = self.hits_of(res, "citation-missing-target", "fail")
        self.assertEqual(len(fails), 1)
        self.assertIn("[9]", self.blob(fails))

    def test_bad_input_cannot_run(self):
        proc, _, _ = run_check(AUDIT, Path(self.tmp.name) / "nope.md")
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
