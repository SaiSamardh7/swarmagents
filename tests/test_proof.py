"""Proof-integrity tests: the published benchmark claims must keep reproducing
from the committed fixtures, run outputs, and traces on every push.
No model calls — deterministic graders and arithmetic only."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "evals" / "benchmark-fixtures"
RUNS = ROOT / "evals" / "benchmark-runs" / "2026-11-27-slice"

# Published in README.md and docs/benchmark-results-2026-11-27-slice.md.
CLAIMED_SCORES = {1: "11/11", 2: "2/2", 3: "2/2", 4: "2/2", 5: "2/2",
                  6: "9/9", 7: "5/5", 8: "7/7", 9: "4/4", 10: "7/7"}
CLAIMED_TOTALS = {"adaptive": (20, 1_212_691, 2),   # launches, worker tokens, recoveries
                  "full": (55, 3_376_077, 5)}


def fixture_dir(n):
    matches = sorted(FIXTURES.glob(f"t{n}-*"))
    assert len(matches) == 1, f"expected one fixture for t{n}, found {matches}"
    return matches[0]


class TestGraderReproduction(unittest.TestCase):
    """Every committed grader, run against every committed arm output,
    must return the exact score the scoreboard claims."""

    def test_graders_reproduce_published_scores(self):
        for arm in ("adaptive", "full"):
            for n, want in CLAIMED_SCORES.items():
                with self.subTest(arm=arm, task=f"t{n}"):
                    grader = fixture_dir(n) / "grade.py"
                    workdir = RUNS / arm / f"t{n}"
                    proc = subprocess.run(
                        [sys.executable, "-I", str(grader), str(workdir)],
                        capture_output=True, text=True, timeout=120,
                    )
                    output = proc.stdout + proc.stderr
                    self.assertEqual(proc.returncode, 0, output)
                    self.assertIn(f"SCORE {want}", proc.stdout, output)


class TestTraceArithmetic(unittest.TestCase):
    """The raw traces must sum to the published totals, to the digit."""

    @staticmethod
    def totals(arm):
        launches = tokens = recoveries = 0
        for task in sorted(p for p in (RUNS / arm).iterdir() if p.is_dir()):
            txt = (task / "trace" / "run.yml").read_text(encoding="utf-8")
            launches += int(re.search(r"worker_launches:\s*(\d+)", txt).group(1))
            recoveries += int(re.search(r"recovery_rounds:\s*(\d+)", txt).group(1))
            measured = re.search(r"tokens_total_measured:\s*(\d+)", txt)
            tokens += (int(measured.group(1)) if measured else
                       sum(int(x) for x in re.findall(r"tokens_total:\s*(\d+)", txt)))
        return launches, tokens, recoveries

    def test_traces_sum_to_claims(self):
        for arm, want in CLAIMED_TOTALS.items():
            with self.subTest(arm=arm):
                self.assertEqual(self.totals(arm), want)

    def test_docs_quote_the_same_totals(self):
        for doc in (ROOT / "README.md",
                    ROOT / "docs" / "benchmark-results-2026-11-27-slice.md"):
            text = doc.read_text(encoding="utf-8")
            for arm, (launches, tokens, _) in CLAIMED_TOTALS.items():
                with self.subTest(doc=doc.name, arm=arm):
                    self.assertIn(f"{tokens:,}", text,
                                  f"{doc.name} no longer quotes the {arm} token total")


class TestAllMarkdownLinks(unittest.TestCase):
    """Every relative link in every committed .md resolves.
    (test_structure covers the READMEs; this covers everything else.)"""

    def test_repo_wide_links(self):
        broken = []
        for md in sorted(ROOT.rglob("*.md")):
            if ".git" in md.parts:
                continue
            text = md.read_text(encoding="utf-8")
            for label, target in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", text):
                if target.startswith(("http://", "https://", "#", "mailto:")):
                    continue
                if not (md.parent / target.split("#")[0]).resolve().exists():
                    broken.append(f"{md.relative_to(ROOT)}: [{label}]({target})")
        self.assertEqual(broken, [])


if __name__ == "__main__":
    unittest.main()
