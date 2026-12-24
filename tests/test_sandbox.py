"""sandbox.py: the user must pick a scale, planted defects are caught, a healthy app stays clean, and
the walls hold. Isolation itself is tested on macOS only; elsewhere the runs use --isolation copy."""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests._helpers import FIXTURES, SCRIPTS, by_check

sys.path.insert(0, str(SCRIPTS))
import sandbox  # noqa: E402

SCRIPT = SCRIPTS / "sandbox.py"
MAC = sys.platform == "darwin"
START = f"'{sys.executable}' app.py" if not MAC else "python3 app.py"
CRASH = ("python3 -c \"import os, urllib.request; "
         "urllib.request.urlopen(os.environ['BASE_URL'] + '/crash-for-tests')\" && sleep 1")
JOURNEY = {"journeys": ["python3 .sandbox-tests/journey.py add"],
           "after_restart": ["python3 .sandbox-tests/journey.py check"]}


class SandboxCase(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.dir = Path(holder.name).resolve()
        self.project, self.tmp, self.out = self.dir / "project", self.dir / "tmp", self.dir / "out"
        self.project.mkdir()
        self.tmp.mkdir()
        (self.project / "app.py").write_text((FIXTURES / "sandbox" / "app" / "app.py").read_text())

    def command(self, *args, plan=None, isolation=None):
        argv = [sys.executable, str(SCRIPT), "--project", str(self.project), "-o", str(self.out),
                "--isolation", isolation or ("os" if MAC else "copy"), *args]
        if plan is not None:
            (self.dir / "plan.json").write_text(json.dumps(plan))
            argv += ["--plan", str(self.dir / "plan.json")]
        return argv

    def run_box(self, *args, plan=None, isolation=None):
        """Run it; also assert that no sandbox directory is left behind."""
        proc = subprocess.run(self.command(*args, plan=plan, isolation=isolation), capture_output=True, text=True,
                              timeout=120, env=dict(os.environ, TMPDIR=str(self.tmp)))
        if "--keep" not in args:
            self.assertEqual(list(self.tmp.glob("swarm-sandbox-*")), [])
        path = self.out / "results.json"
        return proc, json.loads(path.read_text()) if path.exists() else None

    def app_run(self, mode="", *args, scale="full", **plan):
        plan = {"start": START, "env": {"MODE": mode}, **plan}
        return self.run_box("--scale", scale, "--tests", str(FIXTURES / "sandbox"), *args, plan=plan)


class TestScaleIsTheUsersChoice(SandboxCase):
    def test_without_a_scale_nothing_runs_and_the_question_is_printed(self):
        proc, res = self.run_box(plan={"test": ["touch ran"]})
        self.assertEqual(proc.returncode, 2)
        self.assertIsNone(res)
        self.assertFalse(self.out.exists())
        for word in ("Ask them", "quick", "standard", "full", "custom"):
            self.assertIn(word, proc.stderr)

    def test_only_does_not_replace_the_scale(self):
        self.assertEqual(self.run_box("--only", "test", plan={"test": ["true"]})[0].returncode, 2)

    def test_phases_outside_the_scale_are_reported_as_not_tested(self):
        proc, res = self.run_box("--scale", "quick", "--strict", plan={"test": ["true"], "start": START})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        skipped = {f["location"]: f["message"] for f in by_check(res, "skip")["phase-not-run"]}
        self.assertEqual(set(skipped), {"install", "build", "journeys", "load", "restart", "checks"})
        self.assertIn("not part of the quick scale", skipped["load"])

    def test_the_skill_tells_agents_to_ask(self):
        skill = (SCRIPTS.parent / "SKILL.md").read_text(encoding="utf-8")
        reference = (SCRIPTS.parent / "references" / "sandbox-testing.md").read_text(encoding="utf-8")
        self.assertIn("references/sandbox-testing.md", skill)
        self.assertIn("ask the user what scale", skill)
        for scale in sandbox.SCALES:
            self.assertIn(f"**{scale.capitalize()}**", reference)

    def test_custom_scale_needs_only(self):
        self.assertEqual(self.run_box("--scale", "custom", plan={"test": ["true"]})[0].returncode, 2)
        proc, res = self.run_box("--scale", "custom", "--only", "test", plan={"test": ["true"]})
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("tests-failed", by_check(res, "pass"))

    def test_scales_grow(self):
        quick, standard, full = (set(sandbox.SCALES[s]) for s in ("quick", "standard", "full"))
        self.assertTrue(quick < standard < full)

    def test_only_adds_start_when_the_app_is_needed(self):
        args = sandbox.parser().parse_args(["--scale", "full", "--only", "load"])
        self.assertEqual(sandbox.pick_phases(args), {"load", "start"})
        proc, _ = self.run_box("--scale", "full", "--only", "everything", plan={"test": ["true"]})
        self.assertEqual(proc.returncode, 2)


class TestPhases(SandboxCase):
    def test_a_healthy_app_passes_every_phase(self):
        (self.project / "build.sh").write_text("echo built > built.txt")
        proc, res = self.app_run("", "--strict", "--only", "install,build,test,start,journeys,load,restart",
                                 install=["true"], build=["sh build.sh"], test=["grep built built.txt"], **JOURNEY)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(by_check(res, "fail"), {})
        passed = by_check(res, "pass")
        for check in ("install-failed", "build-failed", "tests-failed", "start-failed", "smoke", "journeys-failed",
                      "load-errors", "restart-failed", "after-restart-failed", "left-running", "app-died",
                      "left-behind-processes", "project-changed"):
            self.assertIn(check, passed)
        self.assertIn("3 of 3", passed["tests-failed"][0]["message"])
        self.assertFalse((self.project / "built.txt").exists(), "the build must happen in the copy")
        self.assertFalse((self.project / "items.txt").exists())

    def test_failed_install_stops_the_rest(self):
        proc, res = self.run_box("--scale", "quick", "--strict",
                                 plan={"install": ["echo no such package; exit 7"], "test": ["true"], "start": START})
        self.assertEqual(proc.returncode, 1)
        fail = by_check(res, "fail")
        self.assertEqual(set(fail), {"install-failed"})
        self.assertIn("exited with 7", fail["install-failed"][0]["message"])
        self.assertIn("no such package", fail["install-failed"][0]["evidence"])
        self.assertIn("the install phase failed", str(by_check(res, "skip")))

    def test_flaky_tests_are_told_from_broken_ones(self):
        flaky = "echo x >> n; test $(wc -l < n) -ne 2"
        _, res = self.run_box("--scale", "full", "--only", "test", plan={"test": [flaky, "false"]})
        fail = by_check(res, "fail")
        self.assertIn("1 of 3", fail["tests-flaky"][0]["message"])
        self.assertIn("3 of 3", fail["tests-failed"][0]["message"])

    def test_a_command_that_hangs_is_stopped(self):
        t0 = time.time()
        _, res = self.run_box("--scale", "quick", "--timeout", "1", plan={"test": ["sleep 60"]})
        self.assertLess(time.time() - t0, 20)
        self.assertIn("no result within 1s", by_check(res, "fail")["tests-failed"][0]["message"])

    def test_an_app_that_crashes_or_stays_silent_does_not_start(self):
        _, res = self.app_run("crash", scale="quick")
        found = by_check(res, "fail")["start-failed"][0]
        self.assertIn("exited with 1", found["message"])
        self.assertIn("missing setting", found["evidence"])
        _, res = self.app_run("silent", "--ready-timeout", "1", scale="quick")
        self.assertIn("did not answer", by_check(res, "fail")["start-failed"][0]["message"])

    def test_server_errors_fail_the_smoke_request(self):
        _, res = self.app_run("error", scale="quick")
        self.assertIn("500", by_check(res, "fail")["smoke"][0]["message"])

    def test_errors_under_a_burst(self):
        _, res = self.app_run("overload", "--only", "load")
        self.assertIn("load-errors", by_check(res, "fail"))
        self.assertIn("smoke", by_check(res, "pass"))

    def test_data_lost_in_a_restart(self):
        _, res = self.app_run("forgets", "--only", "journeys,restart", **JOURNEY)
        self.assertIn("journeys-failed", by_check(res, "pass"))
        self.assertEqual(set(by_check(res, "fail")), {"after-restart-failed"})

    def test_a_process_that_outlives_the_app(self):
        _, res = self.app_run("daemon", scale="quick")
        fails = by_check(res, "fail")
        self.assertIn("left-running", fails)
        self.assertIn("left-behind-processes", fails)

    def test_an_app_killed_mid_run_fails(self):
        _, res = self.app_run("", "--only", "journeys", journeys=[CRASH])
        self.assertIn("journeys-failed", by_check(res, "pass"))
        self.assertIn("no longer healthy", by_check(res, "fail")["app-died"][0]["message"])

    def test_a_death_hidden_by_the_restart_still_fails(self):
        _, res = self.app_run("", "--only", "journeys,restart", journeys=[CRASH])
        self.assertIn("restart-failed", by_check(res, "pass"))
        self.assertIn("already down before the restart", by_check(res, "fail")["app-died"][0]["message"])

    def test_after_restart_without_journeys_is_not_judged(self):
        _, res = self.app_run("", "--only", "restart", **JOURNEY)
        self.assertNotIn("after-restart-failed", by_check(res))
        self.assertIn("data after a restart", {f["location"] for f in by_check(res, "skip")["phase-not-run"]})

    def test_zero_tests_is_a_warning_not_a_pass(self):
        _, res = self.run_box("--scale", "quick", "--only", "test",
                              plan={"test": ["mkdir -p empty && (python3 -m unittest discover -s empty || true)"]})
        self.assertIn("tests-none-found", by_check(res, "warn"))
        self.assertNotIn("tests-failed", by_check(res))

    def test_a_burst_of_error_pages_is_not_a_pass(self):
        _, res = self.app_run("", "--only", "load", ready="/nope")
        self.assertIn("4xx", by_check(res, "warn")["load-errors"][0]["message"])

    def test_a_port_someone_else_holds_is_not_tested_by_mistake(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            _, res = self.app_run("", scale="quick", port=s.getsockname()[1])
        self.assertIn("already in use", by_check(res, "fail")["start-failed"][0]["message"])

    def test_checks_are_merged_and_an_api_gets_no_page_checks(self):
        (self.project / "config.py").write_text('TOKEN = "ghp_' + "aB3dE5gH7jK9mN1pQ3sT5vW7yZ9bC1dF3hJ5" + '"\n')
        (self.project / "notes.md").write_text("# Notes\n\nAll fine.\n")
        _, res = self.app_run("api", "--only", "checks", scale="standard",
                              checks={"doc_audit": {"args": ["{PROJECT}/notes.md"]}})
        self.assertTrue(any(c.startswith("secret_scan:") for c in by_check(res, "fail")), res["findings"])
        self.assertTrue(any(c.startswith("doc_audit:") for c in by_check(res)))
        self.assertFalse(any(c.startswith("click_audit:") for c in by_check(res)))
        self.assertIn("page checks", {f["location"] for f in by_check(res, "skip")["phase-not-run"]})


class TestTheCopy(SandboxCase):
    def test_secrets_ignored_files_and_outside_links_stay_behind(self):
        (self.dir / "outside.txt").write_text("private")
        for name in (".env", ".env.example", "server.pem", "junk.log", "notes.txt"):
            (self.project / name).write_text(name)
        (self.project / "link.txt").symlink_to("../outside.txt")
        (self.project / "good.txt").symlink_to("notes.txt")
        (self.project / ".gitignore").write_text("*.log\n")
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        _, res = self.run_box("--scale", "quick", plan={"test": ["ls -A; cat good.txt"], "include": ["server.pem"]})
        seen = (self.out / "logs" / "01-test.log").read_text().split()
        for name in (".env.example", "server.pem", "notes.txt", "good.txt", "app.py"):
            self.assertIn(name, seen)
        for name in (".env", "junk.log", "link.txt", ".git"):
            self.assertNotIn(name, seen)
        left = by_check(res, "warn")["files-left-out"][0]["evidence"]
        self.assertIn(".env", left)
        self.assertIn("link.txt", left)

    def test_extra_tests_are_filtered_too(self):
        extra = self.dir / "extra"
        extra.mkdir()
        (extra / "probe.py").write_text("print('hi')")
        (extra / ".env").write_text("KEY=1")
        (extra / "link.py").symlink_to(self.dir / "outside.txt")
        _, res = self.run_box("--scale", "quick", "--tests", str(extra), plan={"test": ["ls -A .sandbox-tests"]})
        seen = (self.out / "logs" / "01-test.log").read_text()
        self.assertIn("probe.py", seen)
        self.assertNotIn(".env", seen)
        self.assertNotIn("link.py", seen)
        self.assertIn("--tests .env", by_check(res, "warn")["files-left-out"][0]["evidence"])

    def test_an_out_directory_with_someone_elses_files_is_refused(self):
        self.out.mkdir()
        (self.out / "precious.txt").write_text("keep")
        proc, _ = self.run_box("--scale", "quick", plan={"test": ["true"]})
        self.assertEqual(proc.returncode, 2)
        self.assertIn("nothing is overwritten", proc.stderr)
        self.assertEqual((self.out / "precious.txt").read_text(), "keep")

    def test_environment_is_clean(self):
        with mock.patch.dict(os.environ, {"MY_API_KEY": "hunter2"}):
            self.run_box("--scale", "quick", plan={"test": ["env"], "env": {"GIVEN": "yes"}})
        seen = (self.out / "logs" / "01-test.log").read_text()
        self.assertNotIn("hunter2", seen)
        self.assertIn("GIVEN=yes", seen)
        self.assertNotIn(f"HOME={Path.home()}\n", seen)

    def test_keep(self):
        proc, _ = self.run_box("--scale", "quick", "--keep", plan={"test": ["true"]})
        kept = Path(proc.stdout.split("sandbox kept: ")[1].splitlines()[0])
        self.assertTrue((kept / "box" / "app" / "app.py").exists())

    def test_an_outside_process_that_names_the_sandbox_is_left_alone(self):
        proc = subprocess.Popen(self.command("--scale", "quick", plan={"test": ["sleep 3"]}),
                                env=dict(os.environ, TMPDIR=str(self.tmp)),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        apps, end = [], time.time() + 60
        while not apps and time.time() < end:
            time.sleep(0.05)
            apps = list(self.tmp.glob("swarm-sandbox-*/box/app/app.py"))
        tail = subprocess.Popen(["tail", "-f", str(apps[0])],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.assertEqual(proc.wait(90), 0)
            self.assertIsNone(tail.poll(), "an outside reader of a sandbox file was killed")
        finally:
            tail.terminate()
        res = json.loads((self.out / "results.json").read_text())
        self.assertIn("left alone", by_check(res, "warn")["left-behind-processes"][0]["evidence"])

    def test_interrupted_run_cleans_up(self):
        for sig in (signal.SIGTERM, signal.SIGINT):
            proc = subprocess.Popen(self.command("--scale", "quick", plan={"test": ["echo $$ > pid; sleep 60"]}),
                                    env=dict(os.environ, TMPDIR=str(self.tmp)),
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            pids, end = [], time.time() + 120  # generous: the suite may share the machine
            while not (pids and pids[0].read_text().strip()) and time.time() < end:
                time.sleep(0.05)
                pids = list(self.tmp.glob("swarm-sandbox-*/box/app/pid"))
            child = int(pids[0].read_text())
            proc.send_signal(sig)
            proc.wait(60)
            self.assertEqual(list(self.tmp.glob("swarm-sandbox-*")), [])
            with self.assertRaises(ProcessLookupError):
                os.kill(child, 0)


@unittest.skipUnless(MAC, "OS isolation is macOS only")
class TestWalls(SandboxCase):
    def attempt(self, *commands, **plan):
        """Run each command as a test; return {command: passed}."""
        _, res = self.run_box("--scale", "quick", "--only", "test", plan={"test": list(commands), **plan})
        found = [f for f in res["findings"] if f["check"] == "tests-failed"]
        return [f["status"] == "pass" for f in found]

    def test_reads_and_writes_outside_are_refused(self):
        self.assertEqual(self.attempt(
            "echo ok > here && cat here",
            f"echo x > '{self.dir}/escaped'",
            f"echo x > '{self.project}/escaped'",
            f"cat '{self.project}/app.py'",
            f"ls '{Path.home()}'",
            "echo x > /tmp/swarm-sandbox-escaped",
        ), [True] + [False] * 5)
        self.assertFalse((self.dir / "escaped").exists())

    def test_other_processes_environments_are_hidden(self):
        peek = f"ps -E -ww -ax 2>/dev/null | grep -q 'HOME={Path.home()}'"
        self.assertEqual(self.attempt(peek), [False])

    def test_a_pty_still_works_inside(self):
        command = """python3 -c 'import pty; pty.spawn(["/bin/echo", "ok"])'"""
        self.assertEqual(self.attempt(command), [True])

    def test_processes_outside_cannot_be_signalled(self):
        self.assertEqual(self.attempt(f"kill -0 {os.getpid()}", "sleep 5 & kill $!"), [False, True])

    def test_network(self):
        connect = "python3 -c \"import socket; socket.create_connection(('192.0.2.1', 9), 2)\" 2>&1 | grep -q 'not permitted'"
        self.assertEqual(self.attempt(connect), [True])

    def test_local_database_ports_need_permission(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            port = s.getsockname()[1]
            with mock.patch.object(sandbox, "LOCAL_SERVICE_PORTS", (port,)):
                blocked = sandbox.seatbelt(self.dir / "box", self.project, False, {})
                allowed = sandbox.seatbelt(self.dir / "box", self.project, False, {"allow_local_ports": [port]})
            dial = [sys.executable, "-c", f"import socket; socket.create_connection(('127.0.0.1', {port}), 2)"]
            codes = [subprocess.run(["/usr/bin/sandbox-exec", "-p", p, *dial], capture_output=True, cwd="/").returncode
                     for p in (blocked, allowed)]
        self.assertEqual([c == 0 for c in codes], [False, True])

    def test_a_leaking_sandbox_runs_nothing(self):
        with mock.patch.object(sandbox, "seatbelt", return_value="(version 1)(allow default)"), \
                mock.patch.object(sandbox.Run, "go") as go, self.assertRaises(SystemExit) as stop:
            (self.dir / "plan.json").write_text('{"test": ["true"]}')
            sandbox.main(["--project", str(self.project), "--scale", "quick", "--plan", str(self.dir / "plan.json"),
                          "-o", str(self.out)])
        self.assertEqual(stop.exception.code, 2)
        go.assert_not_called()


class TestPlan(SandboxCase):
    def test_profile_denies_app_launch_preferences_and_process_snooping(self):
        profile = sandbox.seatbelt(self.dir / "box", self.project, False, {})
        for rule in ("(deny lsopen)", "(deny user-preference-read)", "(deny process-info*)",
                     "kern.procargs2", "cfprefsd", "com.apple.sandbox.pty"):
            self.assertIn(rule, profile)

    def test_no_isolation_elsewhere_unless_asked(self):
        (self.dir / "plan.json").write_text('{"test": ["true"]}')
        with mock.patch.object(sandbox.sys, "platform", "linux"), self.assertRaises(SystemExit) as stop:
            sandbox.main(["--project", str(self.project), "--scale", "quick", "--plan", str(self.dir / "plan.json")])
        self.assertEqual(stop.exception.code, 2)
        _, res = self.run_box("--scale", "quick", plan={"test": ["true"]}, isolation="copy")
        self.assertIn("isolation", by_check(res, "warn"))

    def test_no_process_listing_is_a_skip_not_a_pass(self):
        (self.dir / "plan.json").write_text('{"test": ["true"]}')
        with mock.patch.object(sandbox.Box, "_cwds", return_value=None):
            code = sandbox.main(["--project", str(self.project), "--scale", "quick", "--plan",
                                 str(self.dir / "plan.json"), "-o", str(self.out),
                                 "--isolation", "copy", "--quiet"])
        self.assertEqual(code, 0)
        res = json.loads((self.out / "results.json").read_text())
        self.assertIn("left-behind-processes", by_check(res, "skip"))

    def test_detection(self):
        def plan(**files):
            with tempfile.TemporaryDirectory() as d:
                for name, text in files.items():
                    path = Path(d) / name.replace("__", "/").replace("_", ".", 1)
                    path.parent.mkdir(exist_ok=True)
                    path.write_text(text)
                return sandbox.detect(Path(d))
        scripts = '{"scripts": {"build": "vite build", "test": "vitest", "start": "node s.js"}}'
        self.assertEqual(plan(package_json=scripts), {"install": ["npm install"], "build": ["npm run build"],
                                                      "test": ["npm test"], "start": "npm start"})
        placeholder = '{"scripts": {"test": "echo \\"Error: no test specified\\" && exit 1"}}'
        self.assertNotIn("test", plan(package_json=placeholder))
        self.assertIn("pytest", plan(requirements_txt="pytest\n", **{"tests__test-a_py": ""})["test"][0])
        self.assertIn("http.server", plan(index_html="<h1>x</h1>")["start"])
        self.assertEqual(plan(notes_txt="x"), {})

    def test_bad_plans_and_paths_cannot_run(self):
        for bad in ({"tests": ["x"]}, {"test": "npm test"}, {"port": "80"}, {"network": ["tset"]}, {"ready": "health"},
                    {"checks": {"cli_audit": {}}}):
            self.assertEqual(self.run_box("--scale", "quick", plan=bad)[0].returncode, 2, bad)
        self.assertEqual(self.run_box("--scale", "quick")[0].returncode, 2)  # nothing detected, nothing to run
        self.assertEqual(self.run_box("--scale", "quick", "-o", str(self.dir), plan={"test": ["true"]})[0].returncode, 2)

    def test_show_plan_runs_nothing_and_needs_no_scale(self):
        proc, res = self.run_box("--show-plan", plan={"test": ["touch ran"]})
        self.assertEqual(json.loads(proc.stdout), {"test": ["touch ran"]})
        self.assertIsNone(res)


if __name__ == "__main__":
    unittest.main()
