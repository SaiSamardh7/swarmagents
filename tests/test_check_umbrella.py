"""Tests for skills/swarmagents/scripts/check.py, the GitHub Action and the example workflow.

The action and workflow are checked by structure only (no YAML library, and
nothing here can run a real GitHub Action).
"""
import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import FIXTURES, HAVE_BROWSER, ROOT, SCRIPTS  # noqa: E402

sys.path.insert(0, str(SCRIPTS))
import check  # noqa: E402

DEFECTS = FIXTURES / "doc-audit" / "defects.md"
CLEAN = FIXTURES / "doc-audit" / "clean.md"
ACTION = ROOT / ".github" / "actions" / "swarmagents-check" / "action.yml"
EXAMPLE = ROOT / "examples" / "github-action" / "swarmagents-check.yml"


def run_main(*argv, registry=None, scripts_dir=None):
    """Call check.main in-process; return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = check.main([str(a) for a in argv], registry=registry, scripts_dir=scripts_dir)
        except SystemExit as exit_:
            code = exit_.code
    return code, out.getvalue(), err.getvalue()


def run_into(tmp, *argv, **kw):
    out = Path(tmp) / "out"
    code, stdout, stderr = run_main("run", *argv, "-o", out, "--quiet", **kw)
    results = json.loads((out / "results.json").read_text()) if (out / "results.json").exists() else None
    return code, results, out, stderr


def entry(results, name):
    return next(c for c in results["checks"] if c["name"] == name)


class Registry(unittest.TestCase):
    def test_every_script_is_registered(self):
        on_disk = {p.stem for pat in ("*_audit.py", "*_scan.py", "*_diff.py", "*_verify.py")
                   for p in SCRIPTS.glob(pat)}
        self.assertEqual(on_disk - {c["name"] for c in check.REGISTRY}, set())
        for c in check.REGISTRY:
            self.assertTrue((SCRIPTS / c["script"]).is_file(), c["script"])

    def test_list_json(self):
        code, out, _ = run_main("list", "--json")
        rows = {r["name"]: r for r in json.loads(out)}
        self.assertEqual(code, 0)
        self.assertEqual(set(rows), {c["name"] for c in check.REGISTRY})
        self.assertTrue(rows["click_audit"]["needs_playwright"])
        self.assertFalse(rows["doc_audit"]["needs_playwright"])
        self.assertEqual(rows["secret_scan"]["kind"], "security")
        self.assertIn(63, rows["secret_scan"]["ideas"])
        self.assertTrue({r["kind"] for r in rows.values()} <= {"web", "docs", "api", "data", "security"})

    def test_list_text(self):
        code, out, _ = run_main("list")
        self.assertEqual(code, 0)
        self.assertIn("deploy_verify", out)


class DocsRuns(unittest.TestCase):
    def test_defects_and_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, results, _, _ = run_into(tmp, "--docs", DEFECTS, "--strict")
            self.assertEqual(code, 1)
            code, results, _, _ = run_into(tmp, "--docs", DEFECTS)
            self.assertEqual(code, 0)
            self.assertGreater(results["summary"]["fail"], 0)
            total = {k: sum(c["summary"][k] for c in results["checks"]) for k in check.CHECK_KEYS}
            self.assertEqual(results["summary"], total)
            self.assertEqual(results["tool"], "check")
            self.assertTrue(results["findings"])
            self.assertTrue(all(f.get("tool") for f in results["findings"]))
            self.assertEqual(entry(results, "doc_audit")["status"], "ran")
            self.assertEqual(entry(results, "cite_audit")["status"], "ran")
            code, results, _, _ = run_into(tmp, "--docs", CLEAN, "--strict")
            self.assertEqual(code, 0)
            self.assertEqual(results["summary"]["fail"], 0)

    def test_each_check_has_its_own_report_and_index_links_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, results, out, _ = run_into(tmp, "--docs", CLEAN, "--only", "doc_audit")
            self.assertTrue((out / "doc_audit" / "results.json").is_file())
            self.assertIn('href="doc_audit/index.html"', (out / "index.html").read_text())

    def test_not_configured_is_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, results, _, _ = run_into(tmp, "--docs", CLEAN)
            for name in ("api_audit", "db_audit", "cli_audit", "deploy_verify", "visual_diff"):
                self.assertEqual(entry(results, name)["status"], "not-configured", name)
            nc = [f for f in results["findings"] if f["check"] == "not-configured"]
            self.assertTrue({"api_audit", "db_audit"} <= {f["tool"] for f in nc})
            self.assertTrue(all(f["status"] == "skip" for f in nc))

    def test_only_and_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, results, _, _ = run_into(tmp, "--docs", CLEAN, "--only", "doc_audit")
            self.assertEqual([c["name"] for c in results["checks"]], ["doc_audit"])
            _, results, _, _ = run_into(tmp, "--docs", CLEAN, "--skip", "cite_audit")
            names = [c["name"] for c in results["checks"]]
            self.assertIn("doc_audit", names)
            self.assertNotIn("cite_audit", names)
            code, _, _, err = run_into(tmp, "--docs", CLEAN, "--only", "nope")
            self.assertEqual(code, 2)
            self.assertIn("unknown check", err)

    def test_nothing_to_run_exits_2(self):
        code, _, err = run_main("run")
        self.assertEqual(code, 2)
        self.assertIn("--site", err)


class ProjectRun(unittest.TestCase):
    def test_planted_secret_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            (proj / "settings.py").write_text('KEY = "' + "AKIA" + "QWERTYUIOP" + "ASDFGH" + '"\n')
            code, results, _, _ = run_into(tmp, "--project", proj, "--strict")
            self.assertEqual(entry(results, "secret_scan")["status"], "ran")
            self.assertEqual(entry(results, "dep_audit")["status"], "ran")
            secret = [f for f in results["findings"] if f["tool"] == "secret_scan" and f["status"] == "fail"]
            self.assertTrue(secret)
            self.assertEqual(code, 1)


class ConfigAndPolicy(unittest.TestCase):
    def test_config_supplies_args_and_disables(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "cfg.json"
            cfg.write_text(json.dumps({"checks": {
                "api_audit": {"args": ["--spec", str(Path(tmp) / "missing.json"), "--base-url", "http://127.0.0.1:9"]},
                "cite_audit": {"enabled": False}}}))
            _, results, _, _ = run_into(tmp, "--docs", CLEAN, "--config", cfg)
            api = entry(results, "api_audit")
            self.assertNotEqual(api["status"], "not-configured")  # it was launched with the given args
            self.assertEqual(entry(results, "cite_audit")["status"], "disabled")
            self.assertEqual(entry(results, "doc_audit")["status"], "ran")

    def test_config_args_reach_the_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "cfg.json"
            cfg.write_text(json.dumps({"checks": {"doc_audit": {"args": ["--bogus-flag"]}}}))
            _, results, _, _ = run_into(tmp, "--docs", CLEAN, "--only", "doc_audit", "--config", cfg)
            self.assertIn(entry(results, "doc_audit")["status"], ("could-not-run", "crashed"))

    def test_bad_config_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "cfg.json"
            cfg.write_text("{not json")
            code, _, _, err = run_into(tmp, "--docs", CLEAN, "--config", cfg)
            self.assertEqual(code, 2)
            self.assertIn("--config", err)

    def test_required_check_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            (proj / ".swarmagents.yml").write_text(
                "models:\n  x: y\npolicy:\n  required_checks:\n    - doc_audit   # comment\n    - api_audit\n")
            code, results, _, _ = run_into(tmp, "--project", proj, "--only", "dep_audit", "--strict")
            missing = [f for f in results["findings"] if f["check"] == "required-check-missing"]
            self.assertEqual({f["tool"] for f in missing}, {"doc_audit", "api_audit"})
            self.assertTrue(all(f["status"] == "fail" for f in missing))
            self.assertEqual(code, 1)

    def test_required_checks_items_at_the_key_indent(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".swarmagents.yml").write_text("policy:\n  required_checks:\n  - dep_audit\n  - secret_scan\n  other: 1\n")
            self.assertEqual(check.read_required(tmp), ["dep_audit", "secret_scan"])

    def test_required_inline_form_and_satisfied(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".swarmagents.yml").write_text("policy:\n  required_checks: [dep_audit, 'secret_scan']\n  other: 1\n")
            self.assertEqual(check.read_required(tmp), ["dep_audit", "secret_scan"])
            _, results, _, _ = run_into(tmp, "--project", tmp, "--only", "dep_audit,secret_scan")
            self.assertFalse([f for f in results["findings"] if f["check"] == "required-check-missing"])


class FakeChecks(unittest.TestCase):
    """The injectable registry and scripts directory exercise the failure paths."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.scripts = Path(self.tmp.name) / "scripts"
        self.scripts.mkdir()
        (self.scripts / "ok_audit.py").write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1]); out.mkdir(parents=True, exist_ok=True)\n"
            "(out / 'results.json').write_text(json.dumps({'tool': Path(sys.argv[0]).stem, 'summary': {'pass': 1, 'warn': 0, 'fail': 1, 'skip': 0},\n"
            " 'findings': [{'check': 'a', 'status': 'fail', 'message': 'bad', 'location': 'x:1', 'evidence': '', 'idea': None, 'shot': 'shots/a.png'},\n"
            " {'check': 'b', 'status': 'pass', 'message': 'ok', 'location': '', 'evidence': '', 'idea': None, 'shot': None}]}))\n")
        (self.scripts / "nope_audit.py").write_text("import sys\nprint('cannot run: Playwright missing', file=sys.stderr)\nsys.exit(2)\n")
        (self.scripts / "boom_audit.py").write_text("raise RuntimeError('boom')\n")
        (self.scripts / "slow_audit.py").write_text("import time\ntime.sleep(30)\n")
        self.registry = [{"name": n, "script": f"{n}.py", "kind": "docs", "browser": False, "ideas": [], "auto": "docs"}
                         for n in ("ok_audit", "nope_audit", "boom_audit", "slow_audit")]

    def run_fake(self, *extra):
        return run_into(self.tmp.name, "--docs", CLEAN, "--timeout", "2", *extra,
                        registry=self.registry, scripts_dir=self.scripts)

    def test_statuses(self):
        code, results, out, _ = self.run_fake("--strict")
        self.assertEqual(entry(results, "ok_audit")["status"], "ran")
        self.assertEqual(entry(results, "nope_audit")["status"], "could-not-run")
        self.assertEqual(entry(results, "boom_audit")["status"], "crashed")
        self.assertEqual(entry(results, "slow_audit")["status"], "crashed")
        by = {(f["tool"], f["check"]): f for f in results["findings"]}
        self.assertEqual(by[("nope_audit", "check-could-not-run")]["status"], "skip")
        self.assertIn("Playwright missing", by[("nope_audit", "check-could-not-run")]["message"])
        self.assertEqual(by[("boom_audit", "check-crashed")]["status"], "fail")
        self.assertIn("within 2 seconds", by[("slow_audit", "check-crashed")]["message"])
        self.assertEqual(by[("ok_audit", "a")]["shot"], "ok_audit/shots/a.png")
        self.assertEqual(code, 1)

    def test_stale_results_from_an_earlier_run_are_not_trusted(self):
        flaky = self.scripts / "flaky_audit.py"
        flaky.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "if Path(__file__).with_name('crash').exists():\n    sys.exit(1)\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1]); out.mkdir(parents=True, exist_ok=True)\n"
            "(out / 'results.json').write_text(json.dumps({'tool': 'flaky_audit', 'summary': {'pass': 1, 'warn': 0, 'fail': 0, 'skip': 0},\n"
            " 'findings': [{'check': 'b', 'status': 'pass', 'message': 'ok', 'location': '', 'evidence': '', 'idea': None, 'shot': None}]}))\n")
        self.registry.append({"name": "flaky_audit", "script": "flaky_audit.py", "kind": "docs", "browser": False,
                              "ideas": [], "auto": "docs"})
        code, results, _, _ = self.run_fake("--only", "flaky_audit", "--strict")
        self.assertEqual((entry(results, "flaky_audit")["status"], code), ("ran", 0))
        (self.scripts / "crash").write_text("")
        code, results, _, _ = self.run_fake("--only", "flaky_audit", "--strict")
        self.assertEqual(entry(results, "flaky_audit")["status"], "crashed")
        self.assertIn("check-crashed", {f["check"] for f in results["findings"]})
        self.assertEqual(code, 1)

    def test_a_users_own_files_in_the_report_directory_survive_and_stale_results_are_not_trusted(self):
        report = Path(self.tmp.name) / "out" / "boom_audit"
        report.mkdir(parents=True)
        (report / "notes.txt").write_text("mine\n")
        (report / "results.json").write_text(json.dumps({"tool": "boom_audit", "summary": {"pass": 1, "warn": 0, "fail": 0, "skip": 0},
                                                         "findings": []}))
        (report / "index.html").write_text("stale")
        code, results, _, _ = self.run_fake("--only", "boom_audit", "--strict")
        self.assertEqual(entry(results, "boom_audit")["status"], "crashed")
        self.assertEqual(code, 1)
        self.assertEqual((report / "notes.txt").read_text(), "mine\n")
        self.assertFalse((report / "results.json").exists())
        self.assertFalse((report / "index.html").exists())

    def test_results_from_another_tool_are_not_trusted(self):
        (self.scripts / "liar_audit.py").write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "out = Path(sys.argv[sys.argv.index('-o') + 1]); out.mkdir(parents=True, exist_ok=True)\n"
            "(out / 'results.json').write_text(json.dumps({'tool': 'other_audit', 'summary': {'pass': 1}, 'findings': []}))\n")
        self.registry.append({"name": "liar_audit", "script": "liar_audit.py", "kind": "docs", "browser": False,
                              "ideas": [], "auto": "docs"})
        _, results, _, _ = self.run_fake("--only", "liar_audit")
        self.assertEqual(entry(results, "liar_audit")["status"], "crashed")

    def test_required_could_not_run_fails(self):
        (Path(self.tmp.name) / ".swarmagents.yml").write_text("policy:\n  required_checks: [nope_audit]\n")
        _, results, _, _ = self.run_fake("--only", "ok_audit,nope_audit", "--project", self.tmp.name)
        by = {(f["tool"], f["check"]): f["status"] for f in results["findings"]}
        self.assertEqual(by[("nope_audit", "check-could-not-run")], "fail")
        self.assertEqual(by[("nope_audit", "required-check-missing")], "fail")

    def test_nothing_ran_exits_2(self):
        code, results, _, err = self.run_fake("--only", "nope_audit", "--strict")
        self.assertEqual(code, 2)
        self.assertIn("no check could run", err)

    def test_parallel_jobs(self):
        _, results, _, _ = self.run_fake("--jobs", "2", "--only", "ok_audit,nope_audit")
        self.assertEqual(entry(results, "ok_audit")["status"], "ran")


class Comment(unittest.TestCase):
    def test_comment_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, out, _ = run_into(tmp, "--docs", DEFECTS)
            code, text, _ = run_main("comment", out, "--max-findings", "3", "--artifact-url", "https://example.com/r")
            self.assertEqual(code, 0)
            self.assertTrue(text.startswith(check.MARKER))
            self.assertIn("failing", text)
            self.assertIn("| doc_audit |", text)
            self.assertIn("### Failing findings", text)
            self.assertIn("**doc_audit**", text)
            self.assertIn("https://example.com/r", text)
            self.assertIn("more in the full report", text)

    def test_comment_passed_verdict_and_warnings_collapsed(self):
        data = {"summary": {"pass": 1, "warn": 1, "fail": 0, "skip": 0},
                "checks": [{"name": "x", "status": "ran", "summary": {"pass": 1, "warn": 1, "fail": 0, "skip": 0}}],
                "findings": [{"tool": "x", "check": "w", "status": "warn", "message": "ping @someone | pipe",
                              "location": "p.html", "shot": "x/shots/w.png"}]}
        text = check.render_comment(data)
        self.assertIn("passed", text)
        self.assertIn("<details><summary>1 warnings</summary>", text)
        self.assertNotIn("@someone", text)
        self.assertIn("x/shots/w.png", text)

    def test_comment_headline_does_not_say_passed_when_a_check_did_not_run(self):
        row = {"summary": {"pass": 0, "warn": 0, "fail": 0, "skip": 1}}
        data = {"summary": {"pass": 1, "warn": 0, "fail": 0, "skip": 2}, "findings": [],
                "checks": [dict(row, name="x", status="ran"), dict(row, name="y", status="could-not-run"),
                           dict(row, name="z", status="not-configured")]}
        head = check.render_comment(data).splitlines()[1]
        self.assertNotIn("passed", head)
        self.assertIn("no failures; 1 checks did not run", head)
        self.assertIn("1 not configured", head)

    def test_comment_without_results(self):
        code, _, err = run_main("comment", tempfile.gettempdir() + "/definitely-missing-run")
        self.assertEqual(code, 2)


def run_blocks(text):
    """Yield the text of every `run:` block (inline or literal) in a workflow or action file."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", line)
        if not m:
            continue
        indent, rest = len(m.group(1)), m.group(2)
        if rest and rest[0] not in "|>":
            yield rest
            continue
        block = []
        for nxt in lines[i + 1:]:
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                break
            block.append(nxt)
        yield "\n".join(block)


class ActionStructure(unittest.TestCase):
    def test_action_keys(self):
        text = ACTION.read_text()
        for key in ("name:", "description:", "inputs:", "runs:", "using: composite", "steps:"):
            self.assertIn(key, text)
        for inp in ("site", "docs", "project", "config", "strict", "install-playwright", "comment", "python-version"):
            self.assertRegex(text, rf"(?m)^  {re.escape(inp)}:\s*$")
        self.assertRegex(text, r'(?m)^    default: "\."')
        self.assertIn("actions/upload-artifact", text)
        self.assertIn("actions/github-script", text)
        self.assertIn("GITHUB_STEP_SUMMARY", text)
        self.assertIn("<!-- swarmagents-check -->", text)
        self.assertNotIn("permissions:", text)
        self.assertTrue((ACTION.parent / "README.md").is_file())

    def test_upload_runs_even_on_failure(self):
        text = ACTION.read_text()
        step = text[text.index("Upload report"):]
        self.assertIn("always()", step.split("\n- ")[0].split("    - name:")[0])

    def test_comment_step_skips_forks_and_never_fails_the_job(self):
        text = ACTION.read_text()
        step = text[text.index("- name: Create or update the pull request comment"):text.index("- name: Pass on the check result")]
        self.assertIn("continue-on-error: true", step)
        self.assertRegex(step, r"HEAD_REPO: \$\{\{ github\.event\.pull_request\.head\.repo\.full_name \}\}")
        self.assertRegex(step, r"BASE_REPO: \$\{\{ github\.repository \}\}")
        script = step[step.index("script:"):]
        self.assertNotIn("${{", script)
        self.assertRegex(script, r"process\.env\.HEAD_REPO\s*!==\s*process\.env\.BASE_REPO")
        self.assertIn("core.warning", script)
        # the check's own status still decides the job
        self.assertIn('exit "${CHECK_STATUS:-2}"', text[text.index("- name: Pass on the check result"):])

    def test_no_expression_interpolation_in_run_blocks(self):
        for path in (ACTION, EXAMPLE):
            blocks = list(run_blocks(path.read_text()))
            for block in blocks:
                self.assertNotIn("${{ inputs.", block, path.name)
                self.assertNotIn("${{ github.event.", block, path.name)
                self.assertNotIn("${{inputs.", block, path.name)
        self.assertTrue(list(run_blocks(ACTION.read_text())))

    def test_uses_are_pinned(self):
        for path in (ACTION, EXAMPLE):
            uses = re.findall(r"^\s*(?:- )?uses:\s*(\S+)", path.read_text(), re.M)
            self.assertTrue(uses, path.name)
            for u in uses:
                self.assertTrue(u.startswith("./") or re.search(r"@v?\d", u), f"{path.name}: {u} is not pinned")

    def test_example_workflow(self):
        text = EXAMPLE.read_text()
        self.assertRegex(text, r"(?m)^on:\s*\n\s+pull_request:")
        self.assertRegex(text, r"(?m)^permissions:\s*\n  contents: read\n  pull-requests: write")
        self.assertIn("swarmagents-check", text)
        self.assertTrue((EXAMPLE.parent / "README.md").is_file())


@unittest.skipUnless(HAVE_BROWSER, "needs Playwright with a browser")
class WithBrowser(unittest.TestCase):
    def test_site_run_and_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = FIXTURES / "launch-audit" / "good"
            code, results, out, _ = run_into(tmp, "--site", good, "--only", "launch_audit,a11y_audit", "--pdf", "--strict")
            self.assertEqual(entry(results, "launch_audit")["status"], "ran")
            self.assertEqual(entry(results, "a11y_audit")["status"], "ran")
            self.assertTrue(all(f["tool"] in ("launch_audit", "a11y_audit") for f in results["findings"]))
            self.assertEqual((out / "report.pdf").read_bytes()[:4], b"%PDF")

    def test_pdf_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "r.html"
            src.write_text("<h1>hi</h1>")
            code, _, _ = run_main("pdf", src, "-o", Path(tmp) / "r.pdf")
            self.assertEqual(code, 0)
            self.assertEqual((Path(tmp) / "r.pdf").read_bytes()[:4], b"%PDF")


class Cli(unittest.TestCase):
    def test_script_runs_as_a_program(self):
        proc = subprocess.run([sys.executable, str(SCRIPTS / "check.py"), "list", "--json"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(json.loads(proc.stdout))


if __name__ == "__main__":
    unittest.main()
