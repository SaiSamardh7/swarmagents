"""secret_scan: every planted secret is caught and redacted, every look-alike stays clean.
Fake secrets are assembled at run time from pieces so no secret-shaped literal is committed."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests._helpers import FIXTURES, SCRIPTS, by_check, run_check

SCAN = SCRIPTS / "secret_scan.py"
CLEAN = FIXTURES / "secret-scan" / "clean"

AWS = "AKIA" + "QWERTYUIOP" + "ASDFGH"
PEM = "-----BEGIN RSA " + "PRIVATE KEY-----"
GH = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" + "k1L2m3N4o5P6q7R8s9T0"
SLACK = "xoxb-" + "1234567890-" + "abcdefghijkl"
STRIPE = "sk_live_" + "4eC39HqLyjWDarjtT1zdp7dc"
STRIPE_TEST = "sk_test_" + "4eC39HqLyjWDarjtT1zdp7dc"
GOOGLE = "AIza" + "SyA1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q"
JWT = "eyJ" + "hbGciOiJIUzI1NiJ9." + "eyJ" + "zdWIiOiIxMjM0NTY3ODkwIn0." + "abcDEF123456ghiJKL"
DBPASS = "hunter2" + "hunter2"
DBURL = "postgres://app:" + DBPASS + "@db.internal.io:5432/app"
GENERIC = "k8Jd93LmQ0" + "zX7vB2nA5wE"
BEARER = "Bearer " + "q9Zr8Xy7Wv6Ut5Ts4Rq3"
EMAIL = "jane.doe" + "@acme-corp.io"
SECRETS = [AWS, GH, SLACK, STRIPE, STRIPE_TEST, GOOGLE, JWT, DBPASS, GENERIC, BEARER.split()[1], EMAIL]


def scan(*args, cwd=None):
    out = tempfile.mkdtemp()
    proc = subprocess.run([sys.executable, str(SCAN), *map(str, args), "-o", out],
                          capture_output=True, text=True, cwd=cwd)
    import json
    results = json.loads((Path(out) / "results.json").read_text()) if (Path(out) / "results.json").exists() else None
    return proc, results, Path(out)


def write(root, name, text):
    p = Path(root) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class TestSecretScan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def assertNoLeak(self, proc, out):
        blob = proc.stdout + proc.stderr + (out / "results.json").read_text() + (out / "index.html").read_text()
        for s in SECRETS:
            self.assertNotIn(s, blob)

    def test_planted_specific_patterns_fail(self):
        write(self.root, "src/keys.txt", "\n".join([
            f"aws = {AWS}", PEM, f"gh: {GH}", f"slack {SLACK}", f"stripe {STRIPE}",
            f"g = {GOOGLE}", f"jwt {JWT}", f"DATABASE_URL={DBURL}"]))
        proc, res, out = scan(self.root / "src")
        fails = by_check(res, "fail")
        for check in ("aws-access-key", "private-key-block", "github-token", "slack-token",
                      "stripe-live-key", "google-api-key", "jwt-token", "db-url-with-password"):
            self.assertIn(check, fails, check)
            self.assertTrue(fails[check][0]["location"].endswith(":" + str(
                ["aws-access-key", "private-key-block", "github-token", "slack-token", "stripe-live-key",
                 "google-api-key", "jwt-token", "db-url-with-password"].index(check) + 1)))
        self.assertNoLeak(proc, out)
        self.assertEqual(self.run_strict(self.root / "src"), 1)

    def run_strict(self, *paths):
        return scan(*paths, "--strict")[0].returncode

    def test_generic_and_test_key_warn_not_fail(self):
        write(self.root, "a.py", f'api_key = "{GENERIC}"\nstripe = "{STRIPE_TEST}"\n')
        proc, res, out = scan(self.root)
        self.assertIn("generic-secret", by_check(res, "warn"))
        self.assertIn("test-key", by_check(res, "warn"))
        self.assertEqual(res["summary"]["fail"], 0)
        self.assertNoLeak(proc, out)
        self.assertEqual(proc.returncode, 0)

    def test_redaction_shows_four_chars_and_length(self):
        write(self.root, "a.txt", f"x {AWS}\n")
        _, res, _ = scan(self.root)
        ev = by_check(res, "fail")["aws-access-key"][0]["evidence"]
        self.assertIn(AWS[:4], ev)
        self.assertIn("20 chars", ev)
        self.assertNotIn(AWS[:8], ev)

    def test_short_values_are_never_echoed(self):
        short, mid = "hu" + "nt", "pa" + "ssw0rdX"   # 4 and 9 characters
        url = lambda pw: "postgres://app" + ":" + pw + "@db.internal/app"   # built here so no secret-shaped literal is committed
        write(self.root, "a.txt", url(short) + "\n" + url(mid) + "\n")
        proc, res, out = scan(self.root)
        evs = [f["evidence"] for f in by_check(res, "fail")["db-url-with-password"]]
        self.assertEqual(len(evs), 2)
        self.assertEqual(evs[0], "(4 chars)")
        self.assertTrue(evs[1].startswith("pa... ") and "9 chars" in evs[1], evs[1])  # at most a quarter: 2 of 9
        blob = proc.stdout + proc.stderr + (out / "results.json").read_text() + (out / "index.html").read_text()
        self.assertNotIn(short, blob.replace(mid, ""))
        self.assertNotIn(mid, blob)
        self.assertNotIn("ssw0rd", blob)

    def test_lookalikes_stay_clean(self):
        write(self.root, "ok.txt", "\n".join([
            "aws = " + "AKIA" + "IOSFODNN7" + "EXAMPLE",
            "key = " + "sk_live_" + "x" * 24,
            'password = "changeme-changeme-1234"',
            'token = "<TOKEN>"',
            'secret = "${SECRET_VALUE_FROM_VAULT}"',
            "DATABASE_URL=postgres://u:${DB_PASS}@host/db",
            "const t = process.env.API_TOKEN",
            "t = os.environ['API_TOKEN']",
            f'api_key = "{GENERIC}"  # pragma: allowlist secret',
        ]))
        proc, res, _ = scan(self.root)
        self.assertEqual(res["summary"]["fail"] + res["summary"]["warn"], 0, proc.stdout)
        self.assertIn("secrets-in-source", by_check(res, "pass"))

    def test_committed_clean_fixture_is_clean(self):
        proc, res, _ = scan(CLEAN, "--strict")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(res["summary"]["fail"] + res["summary"]["warn"], 0, proc.stdout)

    def test_lock_file_integrity_hash_ignored(self):
        write(self.root, "package-lock.json", '{"integrity": "sha512-' + "Ab1" * 30 + '=="}\n'
              + f'{{"token": "{GENERIC}"}}\n')
        _, res, _ = scan(self.root)
        self.assertEqual(res["summary"]["warn"] + res["summary"]["fail"], 0)

    def test_tracked_env_file_fails_but_example_does_not(self):
        git = lambda *a: subprocess.run(["git", *a], cwd=self.root, check=True, capture_output=True)
        git("init", "-q")
        write(self.root, ".env", "MODE=dev\n")
        write(self.root, ".env.example", "MODE=dev\n")
        write(self.root, "README.md", "hi\n")
        git("add", "-A", "-f")
        proc, res, out = scan(cwd=self.root)
        fails = by_check(res, "fail")
        self.assertEqual([f["location"] for f in fails["env-file-tracked"]], [".env"])

    def test_untracked_env_file_is_not_flagged(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        write(self.root, ".env", "MODE=dev\n")
        write(self.root, "a.txt", "x\n")
        subprocess.run(["git", "add", "a.txt"], cwd=self.root, check=True)
        _, res, _ = scan(cwd=self.root)
        self.assertNotIn("env-file-tracked", by_check(res))

    def test_default_scan_uses_git_tracked_files(self):
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        write(self.root, "tracked.txt", f"{AWS}\n")
        write(self.root, "untracked.txt", f"{GH}\n")
        subprocess.run(["git", "add", "tracked.txt"], cwd=self.root, check=True)
        _, res, _ = scan(cwd=self.root)
        fails = by_check(res, "fail")
        self.assertIn("aws-access-key", fails)
        self.assertNotIn("github-token", fails)

    def test_walk_skips_node_modules_venv_and_binary(self):
        write(self.root, "node_modules/x/a.js", f"{AWS}\n")
        write(self.root, "myenv/pyvenv.cfg", "home = /usr\n")
        write(self.root, "myenv/lib/a.py", f"{AWS}\n")
        (self.root / "blob.bin").write_bytes(b"\0\1\2" + AWS.encode())
        _, res, _ = scan(self.root)
        self.assertEqual(res["summary"]["fail"], 0)

    def test_built_files_report_secret_in_build(self):
        write(self.root, "dist/app.js", f'var k="{STRIPE}";var db="{DBURL}";\n')
        write(self.root, "empty/a.txt", "nothing here\n")
        proc, res, out = scan(CLEAN, "--built", self.root / "dist")
        fails = by_check(res, "fail")
        self.assertEqual(len(fails["secret-in-build"]), 2)
        self.assertNotIn("stripe-live-key", fails)
        self.assertNoLeak(proc, out)
        _, res2, _ = scan(CLEAN, "--built", self.root / "empty")
        self.assertIn("secrets-in-build", by_check(res2, "pass"))

    def test_logs_find_secrets_bearer_and_emails(self):
        write(self.root, "logs/run.log", "\n".join([
            f"fetched with key {AWS}",
            f"-> Authorization: {BEARER}",
            f"user {EMAIL} signed in",
            "contact noreply@acme-corp.io, bob@example.com, ci@users.noreply.github.com",
            "Authorization: Bearer <TOKEN>",
            "db postgres://user:${PW}@db.internal.io/x not an email",
        ]))
        proc, res, out = scan(CLEAN, "--logs", self.root / "logs", cwd=self.root)
        fails, warns = by_check(res, "fail"), by_check(res, "warn")
        self.assertEqual(len(fails["secret-in-log"]), 1)
        self.assertEqual(len(fails["bearer-in-log"]), 1)
        self.assertEqual(len(warns["email-in-log"]), 1)
        self.assertEqual(warns["email-in-log"][0]["location"].rsplit(":", 1)[1], "3")
        self.assertNoLeak(proc, out)

    def test_clean_logs_pass(self):
        write(self.root, "logs/ok.log", "build ok\nmail ops@example.org\n")
        _, res, _ = scan(CLEAN, "--logs", self.root / "logs", cwd=self.root)
        self.assertIn("secrets-in-logs", by_check(res, "pass"))

    def test_logs_also_cover_swarmagents_runs(self):
        write(self.root, ".swarmagents/runs/run-01/notes.md", f"leaked {AWS}\n")
        write(self.root, "logs/ok.log", "fine\n")
        _, res, _ = scan(CLEAN, "--logs", self.root / "logs", cwd=self.root)
        self.assertIn("secret-in-log", by_check(res, "fail"))

    def test_missing_path_cannot_run(self):
        proc = subprocess.run([sys.executable, str(SCAN), str(self.root / "nope")], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)

    def test_help(self):
        proc, _, _ = run_check(SCAN, "--help")
        self.assertEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
