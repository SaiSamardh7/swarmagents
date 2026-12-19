"""doc_audit: every rule fires on the planted defects in fixtures/doc-audit/defects.md at the
expected line, and the look-alikes in clean.md produce no fail or warn."""
import unittest

from tests._helpers import FIXTURES, SCRIPTS, by_check, run_check

AUDIT = SCRIPTS / "doc_audit.py"
DEFECTS = FIXTURES / "doc-audit" / "defects.md"
CLEAN = FIXTURES / "doc-audit" / "clean.md"

# check id -> (line numbers it must report in defects.md, status)
EXPECTED = {
    "toc-missing-heading": ([7, 8], "fail"),
    "heading-not-in-toc": ([49, 53], "warn"),
    "broken-anchor": ([23], "fail"),
    "broken-section-ref": ([12, 23, 55], "fail"),
    "heading-level-skip": ([51], "warn"),
    "duplicate-heading": ([43], "warn"),
    "table-total-mismatch": ([32], "fail"),
    "percent-column-sum": ([27], "warn"),
    "table-row-shape": ([37], "warn"),
    "figure-contradiction": ([25], "warn"),
    "mixed-date-format": ([45], "warn"),
    "ambiguous-date": ([45], "warn"),
    "mixed-currency-notation": ([46], "warn"),
    "mixed-units": ([46], "warn"),
    "term-defined-twice": ([47], "warn"),
}


def lines(findings):
    return sorted({int(f["location"].rsplit(":", 1)[1]) for f in findings})


class TestDocAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.proc, cls.res, _ = run_check(AUDIT, DEFECTS, "--quiet")
        cls.cproc, cls.cres, _ = run_check(AUDIT, CLEAN, "--quiet", "--strict")

    def test_every_rule_fires_at_its_line(self):
        found = by_check(self.res)
        for check, (want, status) in EXPECTED.items():
            with self.subTest(check=check):
                self.assertIn(check, found)
                self.assertEqual(lines(found[check]), want)
                self.assertTrue(all(f["status"] == status for f in found[check]))
                self.assertTrue(all(f["location"].startswith(str(DEFECTS)) and f["idea"] for f in found[check]))

    def test_no_unexpected_checks_and_exit_codes(self):
        self.assertEqual(set(by_check(self.res)) - set(EXPECTED), set())
        self.assertEqual(self.proc.returncode, 0)
        strict, _, _ = run_check(AUDIT, DEFECTS, "--quiet", "--strict")
        self.assertEqual(strict.returncode, 1)

    def test_total_mismatch_message_names_the_sum(self):
        msg = by_check(self.res)["table-total-mismatch"][0]["message"]
        self.assertIn("$5,100", msg)
        self.assertIn("5,000", msg)

    def test_mixed_date_message_quotes_the_documents_own_dates(self):
        _, res, _ = run_check(AUDIT, FIXTURES / "doc-audit" / "dates.md", "--quiet")
        f = by_check(res)["mixed-date-format"][0]
        self.assertTrue(f["location"].endswith("dates.md:5"), f["location"])
        for date in ("2026-03-01", "03/15/2026", "line 3"):
            self.assertIn(date, f["message"])
        for absent in ("03/04/2026", "2026-03-04"):
            self.assertNotIn(absent, f["message"])
            self.assertNotIn(absent, f["evidence"])

    def test_clean_document_has_no_findings(self):
        bad = [f for f in self.cres["findings"] if f["status"] in ("fail", "warn")]
        self.assertEqual(bad, [])
        self.assertEqual(self.cproc.returncode, 0)

    def test_clean_anchors_and_foreign_sections_are_not_failures(self):
        _, res, _ = run_check(AUDIT, FIXTURES / "doc-audit" / "clean-anchors.md", "--quiet")
        self.assertEqual([f for f in res["findings"] if f["status"] == "fail"], [])

    def test_missing_file_cannot_run(self):
        proc, res, _ = run_check(AUDIT, FIXTURES / "doc-audit" / "nope.md")
        self.assertEqual(proc.returncode, 2)
        self.assertIsNone(res)

    def test_help(self):
        proc, _, _ = run_check(AUDIT, "--help")
        self.assertIn("doc.md", proc.stdout)


if __name__ == "__main__":
    unittest.main()
