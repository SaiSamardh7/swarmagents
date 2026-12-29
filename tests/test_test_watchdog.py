"""Tests for tools/test_watchdog.py: the per-test time-budget watchdog.

Pure verdict/timeout logic is checked directly (deterministic); the kill, the
no-budget and not-passing paths, and --update-baseline are checked end to end
against the wdcase_*.py fixture suite, which the repo's own test*.py discovery
never collects.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
from _helpers import FIXTURES, TOOLS, by_check, run_check  # noqa: E402
import test_watchdog as wd  # noqa: E402

WATCHDOG = TOOLS / "test_watchdog.py"
SUITE = FIXTURES / "watchdog"
FAST = "wdcase_sample.SampleTests.test_fast"
SLOW = "wdcase_sample.SampleTests.test_slow"
FAILING = "wdcase_sample.SampleTests.test_failing"
CHILD = "wdcase_sample.SampleTests.test_leaves_child"
FAST_CHILD = "wdcase_sample.SampleTests.test_fast_leaves_child"


def write_budgets(tests):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump({"schema": wd.BUDGETS_SCHEMA, "tests": tests}, f)
    f.close()
    return f.name


class TimingVerdict(unittest.TestCase):
    def test_killed_always_fails(self):
        self.assertEqual(wd.timing_verdict(99, 1.0, True, 1.5), ("fail", "killed-over-budget"))
        # Even with no budget, a killed test is a failure.
        self.assertEqual(wd.timing_verdict(99, None, True, 1.5), ("fail", "killed-over-budget"))

    def test_no_budget_is_skip(self):
        self.assertEqual(wd.timing_verdict(0.5, None, False, 1.5), ("skip", "no-budget"))

    def test_within_budget_passes(self):
        self.assertEqual(wd.timing_verdict(1.4, 1.0, False, 1.5), ("pass", "within-budget"))
        # Exactly at budget x slack is still within.
        self.assertEqual(wd.timing_verdict(1.5, 1.0, False, 1.5), ("pass", "within-budget"))

    def test_slower_than_slack_warns(self):
        self.assertEqual(wd.timing_verdict(1.6, 1.0, False, 1.5), ("warn", "slow"))


class HardTimeout(unittest.TestCase):
    def test_budget_times_kill_factor(self):
        self.assertEqual(wd.hard_timeout(10.0, 3.0, 2.0, 60.0), 30.0)

    def test_floored_by_min_timeout(self):
        self.assertEqual(wd.hard_timeout(0.1, 3.0, 2.0, 60.0), 2.0)

    def test_no_budget_uses_default(self):
        self.assertEqual(wd.hard_timeout(None, 3.0, 2.0, 60.0), 60.0)
        self.assertEqual(wd.hard_timeout(None, 3.0, 5.0, 2.0), 5.0)  # min floors the default too


class LoadBudgets(unittest.TestCase):
    def test_missing_default_is_empty(self):
        self.assertEqual(wd.load_budgets(Path("/no/such/file.json"), explicit=False), {})

    def test_reads_tests_map(self):
        path = Path(write_budgets({FAST: 2, SLOW: 0.5}))
        self.assertEqual(wd.load_budgets(path, explicit=False), {FAST: 2.0, SLOW: 0.5})


def run_watchdog(*args):
    proc, results, out = run_check(WATCHDOG, SUITE, "--pattern", "wdcase_*.py", *args, timeout=120)
    assert results, proc.stdout + proc.stderr
    return proc, results, out


class WatchdogRun(unittest.TestCase):
    """One run over the whole fixture suite with a tiny budget for the slow case."""

    @classmethod
    def setUpClass(cls):
        budgets = write_budgets({FAST: 5.0, SLOW: 0.1, FAST_CHILD: 5.0})
        # kill-factor 2 and min-timeout 1 so the slow case is killed at ~1s; default-timeout 2
        # bounds the no-budget cases.
        cls.proc, cls.results, _ = run_watchdog(
            "--budgets", budgets, "--kill-factor", "2", "--slack", "1.5",
            "--min-timeout", "1", "--default-timeout", "2", "--strict")

    def test_slow_test_is_killed(self):
        killed = by_check(self.results, "fail").get("killed-over-budget", [])
        ids = {f["location"] for f in killed}
        self.assertIn(SLOW, ids)

    def test_fast_test_passes_within_budget(self):
        passed = by_check(self.results, "pass").get("within-budget", [])
        self.assertIn(FAST, {f["location"] for f in passed})

    def test_failing_test_is_reported_not_passing(self):
        warned = by_check(self.results, "warn").get("test-not-passing", [])
        self.assertIn(FAILING, {f["location"] for f in warned})

    def test_strict_exit_code_is_one_when_a_test_is_killed(self):
        self.assertEqual(self.proc.returncode, 1)

    def test_grandchild_spawning_test_is_also_killed(self):
        # Proves the group kill handled a test that outlived its own child without hanging the run.
        killed = {f["location"] for f in by_check(self.results, "fail").get("killed-over-budget", [])}
        self.assertIn(CHILD, killed)

    def test_fast_test_that_backgrounds_a_child_is_not_false_killed(self):
        # Regression: a quick-passing test leaving a stdout-inheriting child that outlives the
        # kill timeout must be timed as fast and pass, not blocked on the pipe and reported killed.
        passed = {f["location"] for f in by_check(self.results, "pass").get("within-budget", [])}
        killed = {f["location"] for f in by_check(self.results, "fail").get("killed-over-budget", [])}
        self.assertIn(FAST_CHILD, passed)
        self.assertNotIn(FAST_CHILD, killed)


class NoBudget(unittest.TestCase):
    def test_test_without_a_budget_is_skip_not_pass(self):
        _, results, _ = run_watchdog("--budgets", write_budgets({SLOW: 0.1}),
                                     "-k", "test_fast", "--default-timeout", "5")
        no_budget = by_check(results, "skip").get("no-budget", [])
        self.assertIn(FAST, {f["location"] for f in no_budget})


class UpdateBaseline(unittest.TestCase):
    def test_records_a_passing_test(self):
        path = Path(tempfile.mkdtemp()) / "budgets.json"
        run_watchdog("--budgets", str(path), "-k", "test_fast", "--update-baseline", "--default-timeout", "5")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["schema"], wd.BUDGETS_SCHEMA)
        self.assertIn(FAST, data["tests"])
        self.assertGreater(data["tests"][FAST], 0)

    def test_does_not_record_a_failing_test(self):
        path = Path(tempfile.mkdtemp()) / "budgets.json"
        run_watchdog("--budgets", str(path), "-k", "test_failing", "--update-baseline", "--default-timeout", "5")
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn(FAILING, data["tests"])


class Edges(unittest.TestCase):
    def test_no_matching_tests_is_a_clean_skip(self):
        proc, results, _ = run_check(WATCHDOG, SUITE, "--pattern", "nothing_*.py")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(results["summary"]["fail"], 0)
        self.assertTrue(by_check(results, "skip").get("no-tests"))

    def test_kill_factor_below_slack_is_refused(self):
        proc, _, _ = run_check(WATCHDOG, SUITE, "--slack", "3", "--kill-factor", "2")
        self.assertEqual(proc.returncode, 2)  # cannot-run

    def test_explicit_missing_budgets_is_cannot_run(self):
        proc, _, _ = run_check(WATCHDOG, SUITE, "--pattern", "wdcase_*.py",
                               "--budgets", "/no/such/budgets-file.json")
        self.assertEqual(proc.returncode, 2)

    def test_malformed_budgets_is_cannot_run(self):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        f.write("{ not valid json")
        f.close()
        proc, _, _ = run_check(WATCHDOG, SUITE, "--pattern", "wdcase_*.py", "--budgets", f.name)
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
