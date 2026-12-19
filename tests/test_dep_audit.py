"""dep_audit with fake pip-audit / npm executables on PATH: no network, no real tools needed."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests._helpers import SCRIPTS, by_check

AUDIT = SCRIPTS / "dep_audit.py"

PIP_JSON = {"dependencies": [
    {"name": "flask", "version": "0.12", "vulns": [{"id": "PYSEC-2019-179", "fix_versions": ["1.0"], "aliases": []}]},
    {"name": "requests", "version": "2.31.0", "vulns": []}]}
NPM_JSON = {"vulnerabilities": {
    "lodash": {"name": "lodash", "severity": "high", "via": [{"source": 1, "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc"}],
               "fixAvailable": {"name": "lodash", "version": "4.17.21"}},
    "minimist": {"name": "minimist", "severity": "moderate", "via": [{"source": 2, "url": "https://github.com/advisories/GHSA-dddd-eeee-ffff"}],
                 "fixAvailable": True}}}
CLEAN_NPM = {"vulnerabilities": {}}


def fake_tool(directory, name, payload, exit_code=1):
    """An executable that prints canned JSON, like a tool that found something."""
    path = Path(directory) / name
    path.write_text(f"#!{sys.executable}\nimport sys\nprint({json.dumps(payload)!r})\nsys.exit({exit_code})\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def audit(project, path_dirs, *args):
    out = tempfile.mkdtemp()
    env = dict(os.environ, PATH=os.pathsep.join(map(str, path_dirs)))
    proc = subprocess.run([sys.executable, str(AUDIT), str(project), "-o", out, *args],
                          capture_output=True, text=True, env=env)
    return proc, json.loads((Path(out) / "results.json").read_text())


class TestDepAudit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = Path(self.tmp.name, "proj")
        self.bin = Path(self.tmp.name, "bin")
        self.proj.mkdir()
        self.bin.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, text):
        (self.proj / name).write_text(text)

    def test_pip_audit_vulnerability_maps_to_fail(self):
        self.put("requirements.txt", "flask==0.12\nrequests==2.31.0\n")
        fake_tool(self.bin, "pip-audit", PIP_JSON)
        proc, res = audit(self.proj, [self.bin], "--strict")
        vuln = by_check(res, "fail")["vulnerable-dependency"]
        self.assertEqual(len(vuln), 1)
        for needle in ("flask", "0.12", "PYSEC-2019-179", "1.0"):
            self.assertIn(needle, vuln[0]["message"])
        self.assertEqual(vuln[0]["idea"], 64)
        self.assertEqual(proc.returncode, 1)

    def test_relative_project_path_is_not_doubled(self):
        self.put("requirements.txt", "requests==2.31.0\n")
        record = Path(self.tmp.name, "record.json")
        tool = self.bin / "pip-audit"
        tool.write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                        f"open({str(record)!r}, 'w').write(json.dumps([sys.argv[1:], os.getcwd()]))\n"
                        f"print({json.dumps({'dependencies': PIP_JSON['dependencies'][1:]})!r})\n")
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        out = tempfile.mkdtemp()
        env = dict(os.environ, PATH=str(self.bin))
        proc = subprocess.run([sys.executable, str(AUDIT), "proj", "-o", out], cwd=self.tmp.name,
                              capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(record.exists(), "pip-audit never ran: " + proc.stdout)
        argv, cwd = json.loads(record.read_text())
        requirements = Path(argv[argv.index("-r") + 1])
        self.assertTrue((Path(cwd) / requirements).is_file(), (argv, cwd))
        self.assertEqual(Path(cwd).resolve(), self.proj.resolve())

    def test_pip_audit_clean_is_pass_not_skip(self):
        self.put("requirements.txt", "requests==2.31.0\n")
        fake_tool(self.bin, "pip-audit", {"dependencies": [PIP_JSON["dependencies"][1]]}, exit_code=0)
        _, res = audit(self.proj, [self.bin])
        self.assertIn("python-dependencies", by_check(res, "pass"))
        self.assertEqual(res["summary"]["skip"] + res["summary"]["fail"], 0)

    def test_pip_audit_garbage_output_is_skip(self):
        self.put("requirements.txt", "requests==2.31.0\n")
        fake_tool(self.bin, "pip-audit", "not json at all")
        _, res = audit(self.proj, [self.bin])
        self.assertIn("audit-not-run", by_check(res, "skip"))
        self.assertNotIn("python-dependencies", by_check(res))

    def test_npm_audit_severity_mapping(self):
        self.put("package.json", '{"dependencies": {"lodash": "^4.0.0"}}')
        self.put("package-lock.json", json.dumps({"packages": {"node_modules/lodash": {"version": "4.17.10"}}}))
        fake_tool(self.bin, "npm", NPM_JSON)
        _, res = audit(self.proj, [self.bin])
        high = by_check(res, "fail")["vulnerable-dependency"]
        low = by_check(res, "warn")["vulnerable-dependency"]
        self.assertEqual(len(high), 1)
        self.assertEqual(len(low), 1)
        for needle in ("lodash", "4.17.10", "GHSA-aaaa-bbbb-cccc", "lodash@4.17.21"):
            self.assertIn(needle, high[0]["message"])
        self.assertIn("minimist", low[0]["message"])

    def test_npm_clean_is_pass(self):
        self.put("package.json", '{"dependencies": {"left-pad": "1.3.0"}}')
        self.put("package-lock.json", "{}")
        fake_tool(self.bin, "npm", CLEAN_NPM, exit_code=0)
        _, res = audit(self.proj, [self.bin])
        self.assertIn("node-dependencies", by_check(res, "pass"))

    def test_missing_tools_are_skips_with_install_command(self):
        self.put("requirements.txt", "requests==2.31.0\n")
        self.put("package.json", '{"dependencies": {"left-pad": "1.3.0"}}')
        self.put("package-lock.json", "{}")
        _, res = audit(self.proj, [])  # empty PATH
        skips = by_check(res, "skip")["audit-not-run"]
        text = " ".join(f["message"] for f in skips)
        self.assertIn("pip-audit is not installed", text)
        self.assertIn("pip install pip-audit", text)
        self.assertIn("npm is not installed", text)
        self.assertIn("nodejs.org", text)
        self.assertEqual(res["summary"]["pass"], 0)

    def test_unpinned_requirements(self):
        self.put("requirements.txt", "flask\nrequests==2.31.0\nnumpy>=1.20\n-r base.txt\n# note\ngit+https://x/y.git\n")
        self.put("pyproject.toml", '[project]\nname = "x"\ndependencies = [\n  "click",\n  "rich==13.0",\n]\n')
        _, res = audit(self.proj, [])
        warns = by_check(res, "warn")["unpinned-dependency"]
        self.assertEqual(sorted(f["evidence"] for f in warns), ["click", "flask"])

    def test_package_json_ranges_and_lockfile(self):
        self.put("package.json", json.dumps({"dependencies": {"a": "*", "b": "latest", "c": "^1.2.0", "d": "1.0.0"},
                                             "devDependencies": {"e": "*"}}))
        _, res = audit(self.proj, [])
        self.assertEqual(sorted(f["evidence"] for f in by_check(res, "warn")["unpinned-dependency"]),
                         ["a: *", "b: latest", "e: *"])
        self.assertIn("no-lockfile", by_check(res, "warn"))
        self.assertIn("package-lock.json", by_check(res, "skip")["audit-not-run"][0]["message"])

    def ranges(self):
        _, res = audit(self.proj, [])
        return sorted(f["evidence"] for f in by_check(res, "warn").get("version-range-no-lockfile", []))

    def test_python_ranges_without_lockfile_warn(self):
        self.put("requirements.txt", "requests>=2.0\nflask~=2.0\nnumpy>1.0\nrich==13.0\nclick==8.*\nsix<2,>=1\n")
        self.assertEqual(self.ranges(), ["click==8.*", "flask~=2.0", "numpy>1.0", "requests>=2.0", "six<2,>=1"])

    def test_python_ranges_with_lockfile_stay_clean(self):
        self.put("requirements.txt", "requests>=2.0\nflask~=2.0\n")
        self.put("uv.lock", "")
        self.assertEqual(self.ranges(), [])

    def test_package_json_ranges_without_lockfile_warn(self):
        self.put("package.json", json.dumps({"dependencies": {"a": "^1.2.0", "b": "~2.0.1", "c": ">=3", "d": "1.0.0",
                                                              "e": "1.x", "f": "git+https://x/y.git"}}))
        self.assertEqual(self.ranges(), ["a: ^1.2.0", "b: ~2.0.1", "c: >=3", "e: 1.x"])

    def test_package_json_ranges_with_lockfile_stay_clean(self):
        self.put("package.json", '{"dependencies": {"a": "^1.2.0", "b": "~2.0.1"}}')
        self.put("package-lock.json", "{}")
        self.assertEqual(self.ranges(), [])

    def test_lockfile_present_means_no_lockfile_warning(self):
        self.put("package.json", '{"dependencies": {"a": "1.0.0"}}')
        self.put("yarn.lock", "")
        _, res = audit(self.proj, [])
        self.assertNotIn("no-lockfile", by_check(res))

    def test_no_manifests_is_a_skip(self):
        _, res = audit(self.proj, [])
        self.assertIn("no-manifests", by_check(res, "skip"))

    def test_missing_directory_cannot_run(self):
        proc = subprocess.run([sys.executable, str(AUDIT), str(self.proj / "nope")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
