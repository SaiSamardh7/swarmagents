"""Tests for the zero-dependency helper tools in tools/."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VALIDATE = ROOT / "tools" / "validate_config.py"
EXPORT = ROOT / "tools" / "export_run_report.py"
DASHBOARD = ROOT / "tools" / "render_run_dashboard.py"
FIXTURE_RUN = ROOT / "evals" / "benchmark-fixtures" / "t10-resume" / ".swarmagents" / "runs" / "run-01"


def run(*args):
    return subprocess.run([sys.executable, "-I", *map(str, args)],
                          capture_output=True, text=True, timeout=60)


class TestValidateConfig(unittest.TestCase):
    def test_sample_config_is_valid(self):
        """The committed sample must always satisfy the validator — this is the
        guard that keeps .swarmagents.example.yml and the schema from drifting."""
        proc = run(VALIDATE, ROOT / ".swarmagents.example.yml")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OK", proc.stdout)

    def test_help_is_not_read_as_a_file_name(self):
        proc = run(VALIDATE, "--help")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("usage:", proc.stdout)

    def test_invalid_config_is_rejected(self):
        bad = (
            "models:\n  wizard: gpt\n"
            "execution:\n  mode: turbo\n  optimize_for: vibes\n  max_repair_rounds: lots\n"
            "cost_reporting:\n  enabled: maybe\n  checkpoints_percent: [90, 10]\n"
            "  on_budget_exhausted: panic\nmystery:\n  x: 1\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.yml"
            path.write_text(bad, encoding="utf-8")
            proc = run(VALIDATE, path)
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        for fragment in ("unknown role", "mode", "optimize_for", "max_repair_rounds",
                         "enabled", "checkpoints_percent", "on_budget_exhausted",
                         "unknown section"):
            self.assertIn(fragment, proc.stdout, proc.stdout)

    def test_missing_file_message(self):
        proc = run(VALIDATE, Path(tempfile.gettempdir()) / "does-not-exist.yml")
        self.assertEqual(proc.returncode, 1)
        self.assertIn(".swarmagents.example.yml", proc.stderr)


class TestExportRunReport(unittest.TestCase):
    def test_fixture_run_renders_and_verifies(self):
        proc = run(EXPORT, FIXTURE_RUN, "--strict")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        report = proc.stdout
        self.assertIn("# Run report — run-01", report)
        self.assertIn("**Status:** 3 done, 2 ready", report)
        for task in ("BLD-01", "BLD-02", "BLD-03", "BLD-04", "BLD-05"):
            self.assertIn(task, report)
        self.assertEqual(report.count("verified (sha256 match)"), 3, report)
        self.assertIn("Raw work graph", report)

    def test_strict_fails_on_tampered_artifact(self):
        """Copy the fixture, flip one byte of a done artifact: --strict must exit 1."""
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            shutil.copytree(FIXTURE_RUN.parents[2], project)
            storage = project / "storage.py"
            storage.write_text(storage.read_text(encoding="utf-8") + "\n# tampered\n",
                               encoding="utf-8")
            proc = run(EXPORT, project / ".swarmagents" / "runs" / "run-01", "--strict")
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("MISMATCH", proc.stdout)


class TestRenderRunDashboard(unittest.TestCase):
    def test_fixture_run_renders_html(self):
        proc = run(DASHBOARD, FIXTURE_RUN, "--strict")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        page = proc.stdout
        self.assertIn("<!DOCTYPE html>", page)
        self.assertIn("Run run-01", page)
        for task in ("BLD-01", "BLD-02", "BLD-03", "BLD-04", "BLD-05"):
            self.assertIn(task, page)
        self.assertEqual(page.count("verified (sha256 match)"), 3, page)
        self.assertIn("Raw work graph", page)
        # everything untrusted is escaped: no raw angle brackets from content
        self.assertNotIn("<script", page.lower())

if __name__ == "__main__":
    unittest.main()
