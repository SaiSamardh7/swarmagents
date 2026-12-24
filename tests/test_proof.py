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
RUNS_ROOT = ROOT / "evals" / "benchmark-runs"

# Published in README.md, docs/benchmark-results-2026-11-27-slice.md,
# and docs/benchmark-results-2026-12-11-n3.md. Same graders for every campaign.
CLAIMED_SCORES = {1: "11/11", 2: "2/2", 3: "2/2", 4: "2/2", 5: "2/2",
                  6: "9/9", 7: "5/5", 8: "7/7", 9: "4/4", 10: "7/7"}
# campaign -> arm -> (launches, worker tokens, recoveries)
CLAIMED_TOTALS = {
    "2026-11-27-slice": {"adaptive": (20, 1_212_691, 2),
                         "full": (55, 3_376_077, 5)},
    "2026-12-11-r2": {"adaptive": (18, 985_366, 0),
                      "full": (52, 2_884_479, 2)},
    "2026-12-11-r3": {"adaptive": (18, 984_873, 0),
                      "full": (51, 2_824_836, 1)},
}


def fixture_dir(n):
    matches = sorted(FIXTURES.glob(f"t{n}-*"))
    assert len(matches) == 1, f"expected one fixture for t{n}, found {matches}"
    return matches[0]


class TestGraderReproduction(unittest.TestCase):
    """Every committed grader, run against every committed arm output,
    must return the exact score the scoreboard claims."""

    def test_graders_reproduce_published_scores(self):
        for campaign in CLAIMED_TOTALS:
            for arm in ("adaptive", "full"):
                for n, want in CLAIMED_SCORES.items():
                    with self.subTest(campaign=campaign, arm=arm, task=f"t{n}"):
                        grader = fixture_dir(n) / "grade.py"
                        workdir = RUNS_ROOT / campaign / arm / f"t{n}"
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
    def totals(campaign, arm):
        launches = tokens = recoveries = 0
        for task in sorted(p for p in (RUNS_ROOT / campaign / arm).iterdir() if p.is_dir()):
            txt = (task / "trace" / "run.yml").read_text(encoding="utf-8")
            launches += int(re.search(r"worker_launches:\s*(\d+)", txt).group(1))
            recoveries += int(re.search(r"recovery_rounds:\s*(\d+)", txt).group(1))
            measured = re.search(r"tokens_total_measured:\s*(\d+)", txt)
            tokens += (int(measured.group(1)) if measured else
                       sum(int(x) for x in re.findall(r"tokens_total:\s*(\d+)", txt)))
        return launches, tokens, recoveries

    def test_traces_sum_to_claims(self):
        for campaign, arms in CLAIMED_TOTALS.items():
            for arm, want in arms.items():
                with self.subTest(campaign=campaign, arm=arm):
                    self.assertEqual(self.totals(campaign, arm), want)

    def test_docs_quote_the_same_totals(self):
        quoted = {
            ROOT / "README.md": CLAIMED_TOTALS,
            ROOT / "docs" / "benchmark-results-2026-11-27-slice.md":
                {"2026-11-27-slice": CLAIMED_TOTALS["2026-11-27-slice"]},
            ROOT / "docs" / "benchmark-results-2026-12-11-n3.md": CLAIMED_TOTALS,
        }
        for doc, campaigns in quoted.items():
            text = doc.read_text(encoding="utf-8")
            for campaign, arms in campaigns.items():
                for arm, (launches, tokens, _) in arms.items():
                    with self.subTest(doc=doc.name, campaign=campaign, arm=arm):
                        self.assertIn(
                            f"{tokens:,}", text,
                            f"{doc.name} no longer quotes the {campaign} {arm} token total")


class TestCrossToolReproduction(unittest.TestCase):
    """The cross-tool campaign's graders and summary must keep reproducing
    from the committed run outputs (docs/benchmark-results-2026-12-11-crosstool.md)."""

    CROSSTOOL = RUNS_ROOT / "2026-12-11-crosstool"
    ARMS = ("bare", "gstack", "superpowers", "swarmagents")
    # dollars, as quoted in the results doc (sums of trace/result.json cost_usd)
    CLAIMED_COSTS = {"bare": "1.219", "gstack": "1.217",
                     "superpowers": "1.184", "swarmagents": "1.900"}

    def test_graders_reproduce_crosstool_scores(self):
        for arm in self.ARMS:
            for n, want in CLAIMED_SCORES.items():
                with self.subTest(arm=arm, task=f"t{n}"):
                    grader = fixture_dir(n) / "grade.py"
                    workdir = self.CROSSTOOL / arm / f"t{n}"
                    proc = subprocess.run(
                        [sys.executable, "-I", str(grader), str(workdir)],
                        capture_output=True, text=True, timeout=120,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                    self.assertIn(f"SCORE {want}", proc.stdout)

    def test_costs_sum_to_quoted_totals(self):
        import json
        doc = (ROOT / "docs" / "benchmark-results-2026-12-11-crosstool.md").read_text()
        for arm in self.ARMS:
            total = sum(
                json.loads((self.CROSSTOOL / arm / f"t{n}" / "trace" /
                            "result.json").read_text())["cost_usd"]
                for n in CLAIMED_SCORES)
            with self.subTest(arm=arm):
                self.assertEqual(f"{total:.3f}", self.CLAIMED_COSTS[arm])
                self.assertIn(f"${self.CLAIMED_COSTS[arm]}", doc)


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
                if target.startswith(("http://", "https://", "#", "mailto:", "data:")):
                    continue
                if not (md.parent / target.split("#")[0]).resolve().exists():
                    broken.append(f"{md.relative_to(ROOT)}: [{label}]({target})")
        self.assertEqual(broken, [])


if __name__ == "__main__":
    unittest.main()
