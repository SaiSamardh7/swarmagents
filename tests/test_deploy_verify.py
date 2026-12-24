"""deploy_verify: a broken deployment is caught, a healthy one (and its look-alikes) stays clean.
A stdlib http.server on 127.0.0.1 plays the deployment; nothing touches the network."""
import http.server
import json
import threading
import time
import unittest

from tests._helpers import SCRIPTS, by_check, run_check

VERIFY = SCRIPTS / "deploy_verify.py"
SHA = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
OTHER = "ffffffff" + SHA[8:]

HTML = "<html><head><title>Acme</title>{meta}</head><body><h1>Welcome</h1>{body}</body></html>"
# Copy that legitimately says "error" and mentions stack traces: must stay clean.
COPY = "<p>Read our error handling guide. If you see an error in your form, fix it and retry. Welcome to Acme.</p>"
HEALTHY = {
    "/": (200, {"X-Commit": SHA[:10]}, HTML.format(meta=f'<meta name="build-sha" content="{SHA[:9]}">', body=COPY)),
    "/about": (200, {}, HTML.format(meta="", body="<p>About us</p>")),
    "/healthz": (200, {"Content-Type": "application/json"}, json.dumps(
        {"status": "ok", "uptime": 3600, "version": "1.4.2", "checks": {"db": "up", "cache": {"status": "UP", "ms": 3}}})),
    "/version": (200, {}, json.dumps({"version": "1.4.2", "commit": SHA})),
    "/version.txt": (200, {}, SHA[:12] + "\n"),
    "/old-version": (200, {}, json.dumps({"commit": OTHER})),
    "/no-version": (200, {}, json.dumps({"hello": "world"})),
}
BROKEN = {
    "/": (500, {}, "boom"),
    "/empty": (200, {}, "   \n"),
    "/next": (200, {}, HTML.format(meta="", body="Application error: a server-side exception has occurred (see logs)")),
    "/gateway": (200, {}, "<html><head><title>502 Bad Gateway</title></head><body><center><h1>502 Bad Gateway</h1></center><hr>nginx</body></html>"),
    "/trace": (200, {}, "<pre>Traceback (most recent call last):\n  File \"app.py\", line 3, in view\nKeyError: 'x'</pre>"),
    "/slow": (200, {}, "<p>slow but fine</p>"),
    "/loop": (302, {"Location": "/loop2"}, ""),
    "/loop2": (302, {"Location": "/loop"}, ""),
    "/to-file": (302, {"Location": "file:///etc/hosts"}, ""),
    "/to-ftp": (302, {"Location": "ftp://example.invalid/x"}, ""),
    "/redirect": (301, {"Location": "/about"}, ""),
    "/about": (200, {}, HTML.format(meta="", body="<p>About</p>")),
    "/healthz": (503, {}, "down"),
    "/health": (200, {"Content-Type": "application/json"}, json.dumps({"status": "degraded"})),
    "/api/health": (200, {}, json.dumps({"status": "ok", "components": {"db": {"status": "DOWN"}}})),
    "/bool-health": (200, {}, json.dumps({"healthy": True, "status": False})),
}
SLOW_PATHS = {"/slow": 0.6}


METHODS = []


def serve(routes):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            METHODS.append(self.command)
            time.sleep(SLOW_PATHS.get(self.path, 0))
            status, headers, body = routes.get(self.path, (404, {}, "not found"))
            data = body.encode()
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


class TestDeployVerify(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.good, cls.good_url = serve(HEALTHY)
        cls.bad, cls.bad_url = serve(BROKEN)

    @classmethod
    def tearDownClass(cls):
        for server in (cls.good, cls.bad):
            server.shutdown()
            server.server_close()

    def verify(self, url, *args):
        return run_check(VERIFY, "--url", url, "--timeout", "5", *args)

    def test_healthy_deployment_is_clean(self):
        proc, res, _ = self.verify(self.good_url, "--paths", "/", "/about", "--health", "/healthz",
                                   "--version-path", "/version", "--expect-commit", SHA, "--expect-text", "Welcome", "--strict")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual(by_check(res, "fail"), {})
        self.assertEqual(by_check(res, "warn"), {})
        self.assertTrue(all(f["idea"] in (76, 77, 78) for f in res["findings"]))

    def test_health_discovered_when_not_given(self):
        _, res, _ = self.verify(self.good_url)
        self.assertNotIn("health-missing", by_check(res, "warn"))
        self.assertIn("health-failed", by_check(res, "pass"))

    def test_page_that_says_error_in_its_copy_is_clean(self):
        _, res, _ = self.verify(self.good_url, "--paths", "/")
        self.assertEqual(by_check(res, "fail"), {})

    def test_broken_paths_fail(self):
        proc, res, _ = self.verify(self.bad_url, "--paths", "/", "/empty", "/next", "/gateway", "/trace", "/nope", "--strict")
        self.assertEqual(proc.returncode, 1)
        locs = {f["location"].rsplit("/", 1)[-1]: f["message"] for f in by_check(res, "fail")["smoke-path-failed"]}
        self.assertEqual(set(locs), {"", "empty", "next", "gateway", "trace", "nope"})
        self.assertIn("500", locs[""])
        self.assertIn("empty", locs["empty"])
        self.assertIn("Next.js", locs["next"])
        self.assertIn("error page", locs["gateway"])
        self.assertIn("stack trace", locs["trace"])

    def test_connection_failure(self):
        dead, url = serve({})
        dead.shutdown()
        dead.server_close()
        _, res, _ = self.verify(url, "--paths", "/")
        self.assertIn("smoke-path-failed", by_check(res, "fail"))

    def test_redirect_loop_and_normal_redirect(self):
        _, res, _ = self.verify(self.bad_url, "--paths", "/loop", "/redirect")
        fails = by_check(res, "fail")
        self.assertEqual([f["location"].endswith("/loop") for f in fails["redirect-loop"]], [True])
        self.assertNotIn("smoke-path-failed", fails)

    def test_redirect_to_another_scheme_is_a_failure_not_followed(self):
        proc, res, _ = self.verify(self.bad_url, "--paths", "/to-file", "/to-ftp")
        self.assertNotIn("Traceback", proc.stderr)
        msgs = {f["location"].rsplit("/", 1)[-1]: f["message"] for f in by_check(res, "fail")["smoke-path-failed"]}
        self.assertEqual(set(msgs), {"to-file", "to-ftp"})
        self.assertIn("file", msgs["to-file"])
        self.assertIn("ftp", msgs["to-ftp"])
        self.assertNotIn("localhost", " ".join(f["evidence"] for f in res["findings"]))

    def test_expected_text(self):
        _, res, _ = self.verify(self.good_url, "--paths", "/about", "--expect-text", "Pricing")
        self.assertIn("expected-text-missing", by_check(res, "fail"))
        _, res, _ = self.verify(self.good_url, "--paths", "/about", "--expect-text", "About us")
        self.assertNotIn("expected-text-missing", by_check(res, "fail"))

    def test_slow_response_warns_not_fails(self):
        proc, res, _ = self.verify(self.bad_url, "--paths", "/slow", "--slow-ms", "200", "--strict")
        self.assertIn("slow-response", by_check(res, "warn"))
        self.assertNotIn("smoke-path-failed", by_check(res, "fail"))
        _, res, _ = self.verify(self.bad_url, "--paths", "/slow", "--slow-ms", "5000")
        self.assertNotIn("slow-response", by_check(res))

    def test_health_failures(self):
        for path, word in (("/healthz", "503"), ("/health", "degraded"), ("/api/health", "DOWN")):
            _, res, _ = self.verify(self.bad_url, "--paths", "/about", "--health", path)
            fails = by_check(res, "fail")
            self.assertIn("health-failed", fails, path)
            self.assertIn(word, fails["health-failed"][0]["message"])

    def test_discovered_health_is_evaluated(self):
        # /healthz answers 503 (skipped), /health answers 200 with a degraded status
        _, res, _ = self.verify(self.bad_url, "--paths", "/about")
        self.assertIn("health-failed", by_check(res, "fail"))

    def test_health_missing(self):
        bare, url = serve({"/": HEALTHY["/"]})
        self.addCleanup(bare.server_close)
        self.addCleanup(bare.shutdown)
        _, res, _ = self.verify(url)
        self.assertIn("health-missing", by_check(res, "warn"))
        self.assertEqual(by_check(res, "fail"), {})

    def test_version_match_and_short_sha(self):
        for source in (("--version-path", "/version"), ("--version-path", "/version.txt"),
                       ("--version-meta", "build-sha"), ("--version-header", "X-Commit")):
            _, res, _ = self.verify(self.good_url, "--paths", "/", *source, "--expect-commit", SHA)
            self.assertEqual(by_check(res, "fail"), {}, source)
            self.assertNotIn("version-unavailable", by_check(res, "warn"), source)
            self.assertIn("version-mismatch", by_check(res, "pass"), source)

    def test_version_mismatch(self):
        _, res, _ = self.verify(self.good_url, "--version-path", "/old-version", "--expect-commit", SHA)
        self.assertIn("version-mismatch", by_check(res, "fail"))
        _, res, _ = self.verify(self.good_url, "--version-header", "X-Commit", "--expect-commit", OTHER)
        self.assertIn("version-mismatch", by_check(res, "fail"))

    def test_prefix_shorter_than_seven_is_a_mismatch(self):
        _, res, _ = self.verify(self.good_url, "--version-path", "/version", "--expect-commit", SHA[:6])
        self.assertIn("version-mismatch", by_check(res, "fail"))

    def test_version_unavailable_is_never_a_pass(self):
        for args in (("--version-path", "/no-version"), ("--version-path", "/missing"), ("--version-meta", "nothing"),
                     ("--version-header", "X-Nope")):
            _, res, _ = self.verify(self.good_url, *args, "--expect-commit", SHA)
            self.assertIn("version-unavailable", by_check(res, "warn"), args)
            self.assertNotIn("version-mismatch", by_check(res, "pass"), args)
        _, res, _ = self.verify(self.good_url, "--expect-commit", SHA)  # no place to read it from
        self.assertIn("version-unavailable", by_check(res, "warn"))

    def test_expect_commit_auto_uses_git_head(self):
        import subprocess
        head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        routes = {"/": (200, {}, "<p>hi</p>"), "/v": (200, {}, head[:12])}
        server, url = serve(routes)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        _, res, _ = self.verify(url, "--version-path", "/v", "--expect-commit", "auto")
        self.assertIn("version-mismatch", by_check(res, "pass"))

    def test_only_get_requests(self):
        self.verify(self.good_url, "--paths", "/", "/about", "--health", "/healthz", "--version-path", "/version")
        self.assertTrue(METHODS)
        self.assertEqual(set(METHODS), {"GET"})

    def test_bad_url_cannot_run(self):
        proc, res, _ = run_check(VERIFY, "--url", "ftp://nope")
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
