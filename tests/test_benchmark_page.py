"""Tests for tools/render_benchmark_page.py and the committed docs/benchmarks/index.html."""
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "render_benchmark_page.py"
PAGE = ROOT / "docs" / "benchmarks" / "index.html"
RUNS = ROOT / "evals" / "benchmark-runs"


def run_tool(*args):
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, timeout=120)


def independent_token_total():
    """Sum worker tokens straight from the traces, without using the renderer."""
    total = 0
    for yml in sorted(RUNS.glob("*/*/*/trace/run.yml")):
        txt = yml.read_text(encoding="utf-8")
        m = re.search(r"^tokens_total_measured:\s*(\d+)", txt, re.M)
        total += int(m.group(1)) if m else sum(int(x) for x in re.findall(r"tokens_total:\s*(\d+)", txt))
    return total


class TestCommittedPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = PAGE.read_text(encoding="utf-8")

    def test_check_passes_against_committed_page(self):
        proc = run_tool("--check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_grand_total_matches_independent_sum(self):
        want = independent_token_total()
        self.assertGreater(want, 0)
        m = re.search(r'data-grand-total="(\d+)">([\d,]+)<', self.html)
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), want)
        self.assertEqual(m.group(2), f"{want:,}")

    def test_no_scripts_or_external_assets(self):
        self.assertNotIn("<script", self.html)
        self.assertNotRegex(self.html, r"(?i)(src|href)\s*=\s*[\"']?https?:")
        self.assertNotIn("http://", self.html)
        self.assertNotIn("https://", self.html)
        self.assertNotIn("@import", self.html)
        self.assertNotIn("<img", self.html)

    def test_relative_links_resolve(self):
        links = re.findall(r'href="([^"]+)"', self.html)
        self.assertGreater(len(links), 50)
        broken = [h for h in links
                  if not h.startswith("#") and not (PAGE.parent / h.split("#")[0]).resolve().exists()]
        self.assertEqual(broken, [])

    def test_every_trace_is_linked(self):
        for trace in sorted(RUNS.glob("*/*/*/trace/run.yml")) + sorted(RUNS.glob("*/*/*/trace/result.json")):
            rel = trace.relative_to(RUNS).as_posix()
            self.assertIn(f'href="../../evals/benchmark-runs/{rel}"', self.html)

    def test_charts_are_labelled_and_tabulated(self):
        self.assertGreaterEqual(self.html.count("<svg"), 5)
        self.assertEqual(self.html.count("<svg"), self.html.count("<title id="))
        self.assertIn("Worker tokens (measured", self.html)
        self.assertIn("not recorded", self.html)  # missing crosstool fields are stated, not hidden


class TestDeterminismAndFreshness(unittest.TestCase):
    def test_output_is_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "a.html", Path(tmp) / "b.html"
            self.assertEqual(run_tool("-o", str(a)).returncode, 0)
            self.assertEqual(run_tool("-o", str(b)).returncode, 0)
            self.assertEqual(a.read_bytes(), b.read_bytes())
            self.assertEqual(a.read_bytes(), PAGE.read_bytes())
            self.assertNotIn(str(ROOT), a.read_text(encoding="utf-8"))

    def test_added_trace_changes_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "benchmark-runs"
            shutil.copytree(RUNS, runs)
            before = Path(tmp) / "before.html"
            after = Path(tmp) / "after.html"
            run_tool("--runs", str(runs), "-o", str(before))
            new = runs / "2026-12-11-r3" / "adaptive" / "t11" / "trace"
            new.mkdir(parents=True)
            (new / "run.yml").write_text(
                "task: t11-extra\narm: adaptive\nworker_launches: 1\nagents:\n"
                "  - {agent: builder, tokens_total: 777}\ntokens_total_measured: 777\n"
                "recovery_rounds: 0\ndefects_found_after_completion: 0\n", encoding="utf-8")
            run_tool("--runs", str(runs), "-o", str(after))
            self.assertNotEqual(before.read_bytes(), after.read_bytes())
            self.assertIn(f"{independent_token_total() + 777:,}", after.read_text(encoding="utf-8"))
            self.assertEqual(run_tool("--runs", str(runs), "-o", str(after), "--check").returncode, 0)
            stale = run_tool("--runs", str(runs), "-o", str(before), "--check")  # rendered before the trace
            self.assertEqual(stale.returncode, 1)
            self.assertIn("STALE", stale.stderr)


def runs_without_a_token_figure():
    """Direct-mode traces that say `tokens: not-reported`, found without the renderer."""
    count = 0
    for yml in sorted(RUNS.glob("*/*/*/trace/run.yml")):
        txt = yml.read_text(encoding="utf-8")
        if (re.search(r"^worker_launches:\s*0", txt, re.M) and "tokens_total" not in txt
                and re.search(r"tokens:\s*not-reported", txt)):
            count += 1
    return count


class TestUnmeteredRuns(unittest.TestCase):
    """R22: a run whose tokens are not-reported is 'not recorded', never 0."""

    @classmethod
    def setUpClass(cls):
        cls.html = PAGE.read_text(encoding="utf-8")

    def test_limits_sentence_counts_them(self):
        want = runs_without_a_token_figure()
        self.assertGreater(want, 0)
        m = re.search(r"Runs with no token figure recorded: (\d+)", self.html)
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), want)
        self.assertIn("Token totals on this page do not include those runs", self.html)

    def test_task_cell_says_not_recorded(self):
        rows = re.findall(r"<tr>.*?</tr>", self.html, re.S)
        slice_t2 = [r for r in rows if "2026-11-27-slice/adaptive/t2/trace/run.yml" in r]
        self.assertEqual(len(slice_t2), 1)
        cells = re.findall(r"<td[^>]*>(.*?)</td>", slice_t2[0], re.S)
        self.assertEqual(cells[3], "not recorded")


class TestParsing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tools"))
        import render_benchmark_page as r
        cls.r = r

    def test_defects_forms(self):
        d = self.r._defects
        self.assertEqual(d(("0", [])), 0)
        self.assertEqual(d(("[]", [])), 0)
        self.assertEqual(d(("0 (post-repair)", [])), 0)
        self.assertEqual(d(("", ["  - {id: D1}", "  - {id: D2}"])), 2)
        self.assertIsNone(d(None))

    def test_missing_fields_are_none(self):
        rec = self.r.parse_run_yml("task: x\narm: full\n")
        self.assertIsNone(rec["launches"])
        self.assertIsNone(rec["tokens"])
        self.assertIsNone(rec["gates"])

    def test_direct_mode_has_zero_tokens_and_block_gates(self):
        rec = self.r.parse_run_yml("worker_launches: 0\ngates:\n  qa: pass\n  review: approve\n")
        self.assertEqual(rec["tokens"], 0)
        self.assertEqual(rec["gates"], "qa: pass, review: approve")

    def test_not_reported_direct_run_is_flagged_unmetered(self):
        rec = self.r.parse_run_yml("worker_launches: 0\nagents:\n  - {agent: o, tokens: not-reported}\n")
        self.assertTrue(rec["unmetered"])
        self.assertEqual(rec["tokens"], 0)  # totals stay as they were
        self.assertFalse(self.r.parse_run_yml("worker_launches: 0\n")["unmetered"])


if __name__ == "__main__":
    unittest.main()
