"""Tests for tools/contract_check.py, tools/doctor.py, the policy keys in
validate_config.py, and the starter plans (ideas 25, 26, 32, 50, 51, 96, 99)."""
import fnmatch
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _helpers import FIXTURES, ROOT, TOOLS, by_check, run_check  # noqa: E402

sys.path.insert(0, str(ROOT / "skills" / "swarmagents" / "scripts"))
sys.path.insert(0, str(TOOLS))
import _report  # noqa: E402
import doctor  # noqa: E402

CONTRACT = TOOLS / "contract_check.py"
DOCTOR = TOOLS / "doctor.py"
VALIDATE = TOOLS / "validate_config.py"
FX = FIXTURES / "contract-check"
CONTRACTS_MD = ROOT / "skills" / "swarmagents" / "references" / "contracts.md"
PLANS = ROOT / "skills" / "swarmagents" / "references" / "starter-plans.md"


def contract_run(*paths):
    return run_check(CONTRACT, *paths)


def at(findings, name):
    return [f for f in findings if name in f["location"]]


class TestContractCheck(unittest.TestCase):
    def test_valid_set_is_clean_and_lookalike_is_skipped(self):
        proc, res, _ = contract_run(FX / "valid")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(res["summary"]["fail"], 0, proc.stdout)
        self.assertEqual(res["summary"]["warn"], 0, proc.stdout)
        self.assertEqual(res["summary"]["pass"], 4)
        skipped = by_check(res, "skip")["unrecognised-artifact"]
        self.assertEqual([Path(f["location"]).name for f in skipped], ["notes.yml"])

    def test_planted_defects(self):
        proc, res, _ = contract_run(FX / "valid", FX / "defects")
        fails, warns = by_check(res, "fail"), by_check(res, "warn")
        missing = at(fails["missing-field"], "missing-field.yml")
        self.assertTrue(any("wave is required" in f["message"] for f in missing), missing)
        self.assertFalse(any("rationale" in f["message"] or "budget" in f["message"] for f in missing),
                         "optional and all-optional fields must not be required")
        enums = " ".join(f["message"] for f in at(fails["bad-enum"], "bad-enum.yml"))
        self.assertIn("wizard", enums)
        self.assertIn("half-done", enums)
        shapes = " ".join(f["message"] for f in at(fails["wrong-shape"], "wrong-shape.yml"))
        self.assertIn("ownership should be a map", shapes)
        self.assertIn("verification should be a list", shapes)
        self.assertIn("mood", at(warns["unknown-field"], "unknown-field.yml")[0]["message"])
        self.assertEqual(len(by_check(res, "skip")["unrecognised-artifact"]), 2)  # notes.yml and unrecognised.yml
        # each defect file trips only its own rule
        for name, rule in (("bad-enum", "bad-enum"), ("unknown-field", "unknown-field"),
                           ("wrong-shape", "wrong-shape")):
            tripped = {f["check"] for f in res["findings"] if f["location"].endswith(name + ".yml")
                       and f["status"] != "pass"}
            self.assertEqual(tripped, {rule}, name)

    def test_cross_artifact_rules(self):
        _, res, _ = contract_run(FX / "valid", FX / "defects")
        drift = by_check(res, "fail")["contract-version-drift"][0]["message"]
        for expected in ("orders-api", "BE-01", "BE-04", "WAVE-01", "1.0", "2.0"):
            self.assertIn(expected, drift)
        dep = by_check(res, "fail")["unknown-dependency"]
        self.assertEqual(len(dep), 1)  # BE-02 -> BE-01 and BE-04 -> BE-01 are known; only BE-99 is not
        self.assertIn("BE-99", dep[0]["message"])
        self.assertIn("ZZ-77", by_check(res, "warn")["orphan-result"][0]["message"])
        self.assertIn("BE-05", by_check(res, "warn")["missing-rationale"][0]["message"])

    def test_artifact_without_task_id_is_named_by_its_file_not_none(self):
        _, res, _ = contract_run(FX / "no-task-id")
        cross = [f for f in res["findings"] if f["check"] in
                 ("unknown-dependency", "missing-rationale", "orphan-result", "contract-version-drift")]
        self.assertEqual({f["check"] for f in cross}, {"unknown-dependency", "missing-rationale", "orphan-result",
                                                        "contract-version-drift"})
        for f in cross:
            self.assertNotIn("None", f["message"], f["message"])
        self.assertIn("anonymous-item.yml", by_check(res, "warn")["missing-rationale"][0]["message"])
        self.assertIn("anonymous-result.yml", by_check(res, "warn")["orphan-result"][0]["message"])

    def test_lookalikes_stay_clean_across_artifacts(self):
        _, res, _ = contract_run(FX / "valid")
        for rule in ("contract-version-drift", "unknown-dependency", "orphan-result", "missing-rationale"):
            self.assertNotIn(rule, by_check(res))

    def test_strict_exit_and_missing_target(self):
        proc, _, _ = run_check(CONTRACT, FX / "defects", "--strict")
        self.assertEqual(proc.returncode, 1)
        proc, _, _ = run_check(CONTRACT, FX / "no-such-dir")
        self.assertEqual(proc.returncode, 2)
        proc, _, _ = run_check(CONTRACT, FX / "valid", "--contracts", FX / "nope.md")
        self.assertEqual(proc.returncode, 2)

    def test_rationale_is_documented_in_contracts(self):
        text = CONTRACTS_MD.read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"(?m)^rationale: string\|null", text)), 2)

    def test_checks_every_contract_example_in_contracts_md(self):
        """The schema is learned from contracts.md, so it must at least know all nine."""
        sys.path.insert(0, str(TOOLS))
        import contract_check
        self.assertEqual(len(contract_check.load_contracts(CONTRACTS_MD)), 9)


class TestPolicyConfig(unittest.TestCase):
    def validate(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "c.yml"
            path.write_text(text, encoding="utf-8")
            proc = subprocess.run([sys.executable, "-I", str(VALIDATE), str(path)],
                                  capture_output=True, text=True)
        return proc

    def test_example_with_policy_is_valid(self):
        proc = subprocess.run([sys.executable, "-I", str(VALIDATE), str(ROOT / ".swarmagents.example.yml")],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("policy:", (ROOT / ".swarmagents.example.yml").read_text(encoding="utf-8"))

    def test_valid_policy_in_both_list_styles(self):
        proc = self.validate('policy:\n  forbidden_paths:\n    - "infra/**"\n    - .github/**  # ci\n'
                             "  required_checks: [click_audit, secret_scan]\n"
                             "  require_named_approval: true\n  max_files_per_item: 12\n")
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_planted_policy_defects(self):
        proc = self.validate("policy:\n  require_named_approval: false\n  max_files_per_item: 0\n"
                             "  required_checks: [bad name]\n  forbidden_paths: infra\n  retries: 3\n")
        self.assertEqual(proc.returncode, 1)
        for fragment in ("cannot be disabled", "max_files_per_item", "must be a check script name",
                         "policy.forbidden_paths: must be a list", "policy.retries: unknown key"):
            self.assertIn(fragment, proc.stdout)

    def test_empty_block_list_and_null_cap_are_judged_correctly(self):
        self.assertEqual(self.validate("policy:\n  forbidden_paths: []\n  max_files_per_item: null\n").returncode, 0)
        proc = self.validate("policy:\n  forbidden_paths:\n  require_named_approval: true\n")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("must be a list", proc.stdout)


def rep():
    return _report.Report("doctor", "t", quiet=True)


def statuses(report):
    return {(f["check"], f["status"]) for f in report.findings}


class TestDoctor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name) / "project"
        self.project.mkdir()
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        old = os.environ.get("HOME")
        os.environ["HOME"] = str(self.home)
        self.addCleanup(lambda: os.environ.__setitem__("HOME", old) if old else os.environ.pop("HOME", None))

    def test_python_version(self):
        r = rep()
        doctor.check_python(r, (3, 8, 10))
        self.assertIn(("python-too-old", "fail"), statuses(r))
        self.assertIn("3.9", r.findings[0]["message"])
        r = rep()
        doctor.check_python(r, (3, 9, 0))
        self.assertEqual(statuses(r), {("python-version", "pass")})

    def test_git_with_controlled_path(self):
        fake = Path(self.tmp.name) / "bin"
        fake.mkdir()
        git = fake / "git"
        git.write_text("#!/bin/sh\n")
        git.chmod(0o755)
        old = os.environ["PATH"]
        self.addCleanup(lambda: os.environ.__setitem__("PATH", old))
        os.environ["PATH"] = str(fake)
        r = rep()
        doctor.check_git(r)
        self.assertEqual(statuses(r), {("git-present", "pass")})
        os.environ["PATH"] = str(Path(self.tmp.name) / "empty")
        r = rep()
        doctor.check_git(r)
        self.assertEqual(statuses(r), {("git-missing", "warn")})
        self.assertIn("xcode-select --install", r.findings[0]["message"])
        r = rep()
        doctor.check_optional_tools(r)
        self.assertEqual({s for _, s in statuses(r)}, {"skip"})
        self.assertIn("pip install pip-audit", r.findings[0]["message"])

    def test_skill_install_locations(self):
        self.assertIsNone(doctor.find_skill(self.project))
        r = rep()
        doctor.check_skill(r, None)
        self.assertIn(("skill-not-installed", "warn"), statuses(r))
        self.assertIn("/plugin marketplace add", r.findings[0]["message"])
        for base in (self.project / ".claude" / "skills", self.home / ".claude" / "skills",
                     self.home / ".claude" / "plugins" / "cache" / "mkt" / "swarmagents" / "0.5.0" / "skills"):
            skill = base / "swarmagents"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("---\nname: swarmagents\n---\n")
            self.assertEqual(doctor.find_skill(self.project), skill)
            (skill / "SKILL.md").unlink()
        self.assertIsNone(doctor.find_skill(self.project), "an empty skill directory is not an install")

    def test_config_missing_invalid_valid(self):
        r = rep()
        doctor.check_config(r, self.project)
        self.assertEqual(statuses(r), {("config-missing", "warn")})
        self.assertIn("--init", r.findings[0]["message"])
        (self.project / ".swarmagents.yml").write_text("execution:\n  mode: turbo\n")
        r = rep()
        doctor.check_config(r, self.project)
        self.assertEqual(statuses(r), {("config-invalid", "fail")})
        self.assertIn("validate_config.py", r.findings[0]["message"])
        (self.project / ".swarmagents.yml").write_text("execution:\n  mode: lean\n")
        r = rep()
        doctor.check_config(r, self.project)
        self.assertEqual(statuses(r), {("config-valid", "pass")})

    def test_browser_checks_with_injected_environment(self):
        def no_playwright(name):
            raise ImportError(name)
        r = rep()
        doctor.check_browser(r, import_module=no_playwright)
        self.assertEqual(statuses(r), {("playwright-missing", "warn"), ("browser-missing", "skip")})
        self.assertIn("pip install playwright", r.findings[0]["message"])

        def cannot_launch():
            raise RuntimeError("Executable doesn't exist")
        r = rep()
        doctor.check_browser(r, import_module=lambda name: None, launch=cannot_launch)
        self.assertEqual(statuses(r), {("playwright-present", "pass"), ("browser-missing", "warn")})
        self.assertIn("playwright install chromium", r.findings[1]["message"])
        r = rep()
        doctor.check_browser(r, import_module=lambda name: None, launch=lambda: None)
        self.assertEqual(statuses(r), {("playwright-present", "pass"), ("browser-present", "pass")})

    def test_script_compile_check_does_not_run_scripts(self):
        scripts = self.project / "skills" / "swarmagents" / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "good.py").write_text("import module_that_does_not_exist\nraise SystemExit(9)\n")
        (scripts / "bad.py").write_text("def broken(:\n")
        r = rep()
        doctor.check_scripts(r, doctor.scripts_dir(self.project, None))
        self.assertEqual(statuses(r), {("script-broken", "fail")})
        self.assertEqual(len(r.findings), 1)
        self.assertIn("bad.py", r.findings[0]["message"])
        (scripts / "bad.py").write_text("x = 1\n")
        r = rep()
        doctor.check_scripts(r, doctor.scripts_dir(self.project, None))
        self.assertEqual(statuses(r), {("scripts-compile", "pass")})

    def run_doctor(self, *args, path=None):
        env = {**os.environ, "HOME": str(self.home), "PATH": path or ""}
        out = Path(self.tmp.name) / "out"
        return subprocess.run([sys.executable, str(DOCTOR), str(self.project), *args, "-o", str(out)],
                              capture_output=True, text=True, env=env), out

    def test_cli_end_to_end_and_exit_codes(self):
        proc, out = self.run_doctor()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("git-missing", proc.stdout)
        self.assertIn("config-missing", proc.stdout)
        self.assertTrue((out / "results.json").exists())
        (self.project / ".swarmagents.yml").write_text("execution:\n  mode: turbo\n")
        proc, _ = self.run_doctor("--strict")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("config-invalid", proc.stdout)

    def test_init_writes_defaults_once_and_never_overwrites(self):
        proc, _ = self.run_doctor("--init", "--yes")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        config = self.project / ".swarmagents.yml"
        text = config.read_text(encoding="utf-8")
        self.assertIn("orchestrator: null", text)
        self.assertNotRegex(text, r"(?m)^\s+\w+: (claude|gpt|gemini)")
        self.assertEqual(doctor.validate_config.validate(config), [])
        self.assertNotIn("config-missing", proc.stdout)
        config.write_text("execution:\n  mode: solo\n")
        proc, _ = self.run_doctor("--init", "--yes")
        self.assertEqual(config.read_text(encoding="utf-8"), "execution:\n  mode: solo\n")
        self.assertIn("left untouched", proc.stdout)

    def test_init_refuses_a_dangling_symlink_and_creates_nothing_at_its_target(self):
        target = Path(self.tmp.name) / "elsewhere" / "victim.txt"
        target.parent.mkdir()
        link = self.project / ".swarmagents.yml"
        os.symlink(target, link)
        written, message = doctor.init_config(self.project)
        self.assertFalse(written)
        self.assertIn("already exists", message)
        self.assertFalse(target.exists())
        proc, _ = self.run_doctor("--init", "--yes")
        self.assertIn("left untouched", proc.stdout)
        self.assertFalse(target.exists())
        self.assertTrue(link.is_symlink())

    def test_init_interactive_answers_and_enter_for_default(self):
        replies = iter(["speed", "", "hard-stop"])
        written, _ = doctor.init_config(self.project, interactive=True, ask=lambda q: next(replies))
        self.assertTrue(written)
        text = (self.project / ".swarmagents.yml").read_text(encoding="utf-8")
        self.assertIn("optimize_for: speed", text)
        self.assertIn("token_budget: null", text)
        self.assertIn("on_budget_exhausted: hard-stop", text)
        self.assertEqual(doctor.validate_config.validate(self.project / ".swarmagents.yml"), [])

    def test_init_rejects_invalid_answers(self):
        replies = iter(["vibes", "lots", "panic"])
        doctor.init_config(self.project, interactive=True, ask=lambda q: next(replies))
        config = self.project / ".swarmagents.yml"
        self.assertIn("optimize_for: balanced", config.read_text(encoding="utf-8"))
        self.assertEqual(doctor.validate_config.validate(config), [])


def parse_graph(block):
    items = []
    for line in block.splitlines():
        m = re.match(r"\s*- \{(.*)\}\s*$", line)
        if not m:
            continue
        fields = dict(re.findall(r"(\w+): (\[[^\]]*\]|[^,\[\]]+(?: [^,\[\]]+)*)(?:,|$)", m.group(1)))
        listify = lambda v: [x.strip() for x in v.strip("[]").split(",") if x.strip()]
        items.append({"id": fields["id"].strip(), "wave": int(fields["wave"]),
                      "depends_on": listify(fields["depends_on"]), "writes": listify(fields["writes"])})
    return items


def overlaps(a, b):
    if a == b or fnmatch.fnmatch(a, b) or fnmatch.fnmatch(b, a):
        return True
    return any(p.endswith("/**") and q.startswith(p[:-2]) for p, q in ((a, b), (b, a)))


class TestStarterPlans(unittest.TestCase):
    def plans(self):
        text = PLANS.read_text(encoding="utf-8")
        sections = re.split(r"(?m)^## ", text)[1:]
        return {s.splitlines()[0]: s for s in sections}

    def test_five_plans_with_every_required_part(self):
        plans = self.plans()
        self.assertEqual(list(plans), ["Landing page", "Small CRUD web app", "REST API with a database",
                                       "Research report", "Data analysis"])
        for name, body in plans.items():
            for part in ("**Fits:**", "**Mode:**", "```yaml", "**Fix first:**", "**Testing gate:**"):
                self.assertIn(part, body, f"{name}: missing {part}")
        self.assertIn("not staffing targets", PLANS.read_text(encoding="utf-8").split("## ")[0])

    def test_every_graph_is_internally_valid(self):
        for name, body in self.plans().items():
            items = parse_graph(re.search(r"```yaml\n(.*?)```", body, re.S).group(1))
            self.assertGreaterEqual(len(items), 2, name)
            ids = [i["id"] for i in items]
            self.assertEqual(len(ids), len(set(ids)), f"{name}: duplicate id")
            for item in items:
                for dep in item["depends_on"]:
                    self.assertIn(dep, ids, f"{name}: {item['id']} depends on unknown {dep}")
                    self.assertLess(next(i for i in items if i["id"] == dep)["wave"], item["wave"],
                                    f"{name}: {item['id']} is not after {dep}")
            for n, a in enumerate(items):
                for b in items[n + 1:]:
                    if a["wave"] != b["wave"]:
                        continue
                    for pa in a["writes"]:
                        for pb in b["writes"]:
                            self.assertFalse(overlaps(pa, pb),
                                             f"{name}: {a['id']} and {b['id']} both write {pa} / {pb} in wave {a['wave']}")

    def test_checker_catches_what_the_test_claims_to_catch(self):
        """Guard the guard: the overlap and dependency logic must flag planted defects."""
        graph = parse_graph("  - {id: A, wave: 1, depends_on: [], writes: [src/**]}\n"
                            "  - {id: B, wave: 1, depends_on: [Z], writes: [src/x.py]}\n")
        self.assertEqual([i["depends_on"] for i in graph], [[], ["Z"]])
        self.assertTrue(overlaps("src/**", "src/x.py"))
        self.assertFalse(overlaps("web/**", "server/**"))
        self.assertFalse(overlaps("src/a.py", "src/b.py"))

    def test_gate_checks_name_real_scripts(self):
        scripts = {p.stem for p in (ROOT / "skills" / "swarmagents" / "scripts").glob("*.py")}
        for name, body in self.plans().items():
            gate = body.split("**Testing gate:**")[1]
            for script in re.findall(r"`(\w+)\.py`", gate):
                self.assertIn(script, scripts, f"{name}: {script}.py does not exist")


if __name__ == "__main__":
    unittest.main()
