"""cli_audit: planted CLI defects are caught, the well-behaved CLI stays clean."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests._helpers import FIXTURES, SCRIPTS, by_check

AUDIT = SCRIPTS / "cli_audit.py"
FX = FIXTURES / "cli-audit"
PY = sys.executable


def audit(fixture, *opts, timeout=3):
    """Run the audit on `python <fixture>`; the command goes after `--`, so -o is placed before it."""
    out = Path(tempfile.mkdtemp())
    proc = subprocess.run([PY, str(AUDIT), "--timeout", str(timeout), *opts, "-o", str(out), "--", PY, str(FX / fixture)],
                          capture_output=True, text=True, timeout=120)
    results = json.loads((out / "results.json").read_text()) if (out / "results.json").exists() else None
    return proc, results


class TestCliAudit(unittest.TestCase):
    def test_good_cli_is_clean(self):
        proc, res = audit("good_cli.py")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(by_check(res, "fail"), {})
        self.assertEqual(by_check(res, "warn"), {})
        self.assertGreater(res["summary"]["pass"], 5)
        self.assertTrue(all(f["idea"] == 62 for f in res["findings"]))

    def test_good_cli_subcommands_are_audited(self):
        _, res = audit("good_cli.py")
        locs = [f["location"] for f in res["findings"] if f["check"] == "subcommand-help-missing"]
        self.assertEqual(len(locs), 2)
        self.assertTrue(any(l.endswith("greet") for l in locs) and any(l.endswith("count") for l in locs))

    def test_depth_zero_skips_subcommands(self):
        _, res = audit("good_cli.py", "--depth", "0")
        self.assertNotIn("subcommand-help-missing", by_check(res))

    def test_silent_help_hang_and_missing_version(self):
        proc, res = audit("bad_cli.py", "--strict", timeout=2)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("help-missing", by_check(res, "fail"))
        self.assertIn("bad-flag-exit-zero", by_check(res, "fail"))
        self.assertIn("no-args-hangs", by_check(res, "warn"))
        self.assertIn("version-missing", by_check(res, "warn"))

    def test_traceback_on_bad_input(self):
        _, res = audit("crash_cli.py")
        fails = by_check(res, "fail")
        self.assertIn("traceback-on-bad-input", fails)
        self.assertNotIn("help-missing", fails)
        self.assertNotIn("bad-flag-exit-zero", fails)
        self.assertNotIn("version-missing", by_check(res, "warn"))

    def test_errors_on_stdout_and_odd_exit_code(self):
        _, res = audit("stdout_cli.py")
        warns = by_check(res, "warn")
        self.assertIn("error-on-stdout", warns)
        self.assertIn("exit-code-inconsistent", warns)
        self.assertIn("200", warns["exit-code-inconsistent"][0]["message"])
        self.assertEqual(by_check(res, "fail"), {})

    def test_click_style_subcommand_without_help(self):
        _, res = audit("sub_cli.py")
        fails = by_check(res, "fail")
        self.assertEqual([f["location"].split()[-1] for f in fails["subcommand-help-missing"]], ["broken"])
        self.assertNotIn("help-missing", fails)
        self.assertEqual(by_check(res, "warn"), {})

    def test_cases_pass(self):
        proc, res = audit("good_cli.py", "--no-probe", "--cases", str(FX / "cases_pass.json"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(set(by_check(res)), {"case-failed"})
        self.assertEqual(by_check(res, "fail"), {})
        self.assertEqual(res["summary"]["pass"], 4)

    def test_cases_failures_say_which_expectation(self):
        _, res = audit("good_cli.py", "--no-probe", "--cases", str(FX / "cases_fail.json"))
        msgs = [f["message"] for f in by_check(res, "fail")["case-failed"]]
        self.assertEqual(len(msgs), 4)
        self.assertIn("expected exit 1, got 0", msgs[0])
        self.assertIn("stdout is missing '1 2 3'", msgs[1])
        self.assertIn("stdout contains 'hello'", msgs[2])
        self.assertIn("stderr is missing 'no such thing'", msgs[3])
        self.assertEqual(res["summary"]["pass"], 1)

    def test_stdin_case(self):
        with tempfile.TemporaryDirectory() as d:
            cases = Path(d) / "c.json"
            cases.write_text(json.dumps([{"args": ["-c", "import sys; print(sys.stdin.read().upper())"],
                                          "stdin": "abc", "stdout_contains": ["ABC"]}]))
            out = Path(d) / "out"
            subprocess.run([PY, str(AUDIT), "--no-probe", "--cases", str(cases), "-o", str(out), "--", PY],
                           capture_output=True, text=True, check=True)
            res = json.loads((out / "results.json").read_text())
            self.assertEqual(res["summary"]["pass"], 1)

    def test_missing_program_cannot_run(self):
        proc = subprocess.run([PY, str(AUDIT), "-o", tempfile.mkdtemp(), "--", "/no/such/program-xyz"],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("cannot start", proc.stderr)

    def test_no_probe_needs_cases(self):
        proc = subprocess.run([PY, str(AUDIT), "--no-probe", "--", PY], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)

    def test_help_works(self):
        proc = subprocess.run([PY, str(AUDIT), "--help"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
