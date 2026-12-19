"""Tests for perf_audit.py.

Deterministic: the pure classification functions (synthetic numbers in, findings out), byte budgets,
request counts, compression and cache headers against an in-test http.server that serves generated
payloads of known size, the render-blocking and unused-preload rules, the long task from a 400 ms
busy loop (wall-clock loop, so it is at least 400 ms at any CPU slowdown), and the exit codes.
Tolerance-based: the layout-shift test only asserts the shift is clearly above the 0.1 warning level
(the page shifts by ~0.27), and the lean page's timing passes assume the machine is not badly
overloaded (it must paint a tiny page under 4x slowdown within 1.8 s)."""
import http.server
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))
from _helpers import FIXTURES, HAVE_BROWSER, SCRIPTS, by_check, run_check  # noqa: E402
import perf_audit as pa  # noqa: E402

SCRIPT = SCRIPTS / "perf_audit.py"
FIX = FIXTURES / "perf-audit"
KB = 1024
LIMITS = {"page": 2000, "js": 500, "css": 150, "image": 1000, "font": 300, "requests": 60}
THRESHOLDS = {k: (v[0], v[1]) for k, v in pa.TIMING.items()}


def res(url, typ, size_kb, mime="", **headers):
    h = {"cache-control": "max-age=60"}
    h.update({k.replace("_", "-"): v for k, v in headers.items()})
    return {"url": "http://x" + url, "type": typ, "mime": mime, "bytes": int(size_kb * KB), "headers": h}


def run(**kw):
    base = {"fcp": 500, "lcp": 800, "tbt": 0, "cls": 0, "longest": None}
    return {**base, **kw}


def statuses(findings):
    return {c: s for c, s, *_ in findings}


class TestClassifyBudgets(unittest.TestCase):
    def test_lean_page_is_all_pass(self):
        found = pa.classify_budgets([res("/", "Document", 3, "text/html"), res("/a.js", "Script", 20)], [], [], LIMITS)
        self.assertEqual(set(statuses(found).values()), {"pass"})

    def test_fail_above_budget_and_warn_above_half(self):
        found = statuses(pa.classify_budgets([res("/a.js", "Script", 600), res("/b.css", "Stylesheet", 100)], [], [], LIMITS))
        self.assertEqual(found["js-over-budget"], "fail")
        self.assertEqual(found["css-over-budget"], "warn")  # 100 > 75
        self.assertEqual(found["font-weight-over-budget"], "pass")

    def test_message_reports_kb_and_evidence_lists_largest_three(self):
        rs = [res(f"/f{i}.js", "Script", 100 * (i + 1)) for i in range(5)]
        page = next(f for f in pa.classify_budgets(rs, [], [], LIMITS) if f[0] == "page-weight-over-budget")
        self.assertIn("1500.0 KB", page[2])
        self.assertEqual(page[3].count(" KB"), 3)
        self.assertTrue(page[3].startswith("/f4.js 500.0 KB"))

    def test_too_many_requests(self):
        rs = [res(f"/{i}.png", "Image", 0.1) for i in range(61)]
        self.assertEqual(statuses(pa.classify_budgets(rs, [], [], LIMITS))["too-many-requests"], "warn")

    def test_uncompressed_text_only_when_big_and_unencoded(self):
        rs = [res("/big.js", "Script", 20, "application/javascript"),
              res("/gz.js", "Script", 20, "application/javascript", content_encoding="br"),
              res("/small.js", "Script", 5, "application/javascript"),
              res("/pic.png", "Image", 20, "image/png")]
        flagged = [f[4] for f in pa.classify_budgets(rs, [], [], LIMITS) if f[0] == "uncompressed-text"]
        self.assertEqual(flagged, ["http://x/big.js"])

    def test_no_cache_headers(self):
        bare = res("/a.js", "Script", 1)
        bare["headers"] = {}
        etag = res("/b.css", "Stylesheet", 1)
        etag["headers"] = {"etag": '"1"'}
        doc = res("/", "Document", 1)
        doc["headers"] = {}
        flagged = [f[4] for f in pa.classify_budgets([bare, etag, doc], [], [], LIMITS) if f[0] == "no-cache-headers"]
        self.assertEqual(flagged, ["http://x/a.js"])

    def test_blocking_and_preload_findings(self):
        found = statuses(pa.classify_budgets([], ["http://x/b.js"], ["http://x/p.css"], LIMITS))
        self.assertEqual(found["render-blocking-script"], "warn")
        self.assertEqual(found["unused-preload"], "warn")


class TestClassifyTiming(unittest.TestCase):
    def classify(self, runs):
        return {c: (s, m) for c, s, m, *_ in pa.classify_timing(runs, THRESHOLDS, 4, "none")}

    def test_median_is_reported_and_named(self):
        got = self.classify([run(fcp=1000), run(fcp=1200), run(fcp=9000)])
        status, message = got["slow-fcp"]
        self.assertEqual(status, "pass")
        self.assertIn("1200 ms", message)
        self.assertIn("median of 3", message)
        self.assertIn("not field data", message)

    def test_clear_excess_fails(self):
        got = self.classify([run(fcp=4000), run(fcp=4100), run(fcp=4050)])
        self.assertEqual(got["slow-fcp"][0], "fail")

    def test_margin_within_spread_is_only_a_warning(self):
        got = self.classify([run(lcp=3600), run(lcp=4100), run(lcp=4900)])  # median 4100, spread 1300, limit 4000
        self.assertEqual(got["slow-lcp"][0], "warn")
        self.assertIn("spread", got["slow-lcp"][1])

    def test_warn_band_and_every_metric(self):
        got = self.classify([run(fcp=2000, lcp=3000, tbt=300, cls=0.15)])
        self.assertEqual({k: v[0] for k, v in got.items() if k != "long-task"},
                         {"slow-fcp": "warn", "slow-lcp": "warn", "high-blocking-time": "warn", "layout-shift": "warn"})
        got = self.classify([run(fcp=3500, lcp=5000, tbt=900, cls=0.4)])
        self.assertEqual({k: v[0] for k, v in got.items()}, {k: "fail" for k in got})

    def test_unmeasurable_metric_is_skipped_not_passed(self):
        got = self.classify([run(fcp=None, lcp=None)])
        self.assertEqual((got["slow-fcp"][0], got["slow-lcp"][0]), ("skip", "skip"))

    def test_long_task_uses_median_of_runs(self):
        slow = {"duration": 400, "url": "http://x/app.js"}
        found = pa.classify_timing([run(longest=slow), run(longest=slow), run(longest=None)], THRESHOLDS, 4, "none")
        task = next(f for f in found if f[0] == "long-task")
        self.assertEqual((task[1], task[3]), ("warn", "http://x/app.js"))
        short = [run(longest={"duration": 120, "url": ""})]
        self.assertFalse([f for f in pa.classify_timing(short, THRESHOLDS, 4, "none") if f[0] == "long-task"])

    def test_total_blocking_time_and_task_url(self):
        perf = {"fcp": 100, "lcp": 200, "cls": 0, "loafs": [
            {"start": 90, "duration": 500, "scripts": [{"url": "http://x/a.js", "duration": 400}]}],
            "tasks": [{"start": 10, "duration": 300}, {"start": 150, "duration": 120}, {"start": 400, "duration": 400}]}
        summary = pa.summarise_run(perf)
        self.assertEqual(summary["tbt"], 70 + 350)  # the task before FCP does not count
        self.assertEqual(summary["longest"]["url"], "http://x/a.js")


class Handler(http.server.BaseHTTPRequestHandler):
    routes = {}  # path -> (content type, body, headers)

    def do_GET(self):
        route = self.routes.get(self.path)
        if not route:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        ctype, body, headers = route
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


CACHE = {"Cache-Control": "max-age=3600"}


def page(head="", body="<h1>Test page</h1>"):
    return ("text/html", f"<!DOCTYPE html><html><head><meta charset=utf-8><title>t</title>{head}</head>"
            f"<body>{body}</body></html>".encode(), CACHE)


def blob(ctype, kb, headers=CACHE):
    return (ctype, b"/*" + b"x" * (kb * KB) + b"*/", headers)


def svg(kb):
    """A valid SVG padded to the given size (Chrome stops reading an undecodable image at 1 MB)."""
    return ("image/svg+xml", b'<svg xmlns="http://www.w3.org/2000/svg"><!--' + b"x" * (kb * KB) + b"--></svg>", CACHE)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestBudgetsInBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def audit(self, routes, *flags, path="/"):
        Handler.routes = routes
        return run_check(SCRIPT, self.url + path, "--runs", "1", "--max-pages", "1", *flags)

    def test_js_budget_fails_and_reports_kb(self):
        proc, results, _ = self.audit({"/": page('<script defer src="/a.js"></script>'),
                                       "/a.js": blob("application/javascript", 30)}, "--max-js-kb", "20")
        js = by_check(results)["js-over-budget"][0]
        self.assertEqual(js["status"], "fail", proc.stdout)
        self.assertRegex(js["message"], r"30\.\d KB")
        self.assertIn("/a.js", js["evidence"])

    def test_js_under_half_budget_passes_and_between_warns(self):
        routes = {"/": page('<script defer src="/a.js"></script>'), "/a.js": blob("application/javascript", 30)}
        self.assertEqual(by_check(self.audit(routes, "--max-js-kb", "100")[1])["js-over-budget"][0]["status"], "pass")
        self.assertEqual(by_check(self.audit(routes, "--max-js-kb", "50")[1])["js-over-budget"][0]["status"], "warn")

    def test_page_weight_with_default_budget(self):
        routes = {"/": page('<img src="/big.png" width=10 height=10>'), "/big.png": svg(2100)}
        proc, results, _ = self.audit(routes)
        self.assertEqual(by_check(results)["page-weight-over-budget"][0]["status"], "fail", proc.stdout)
        self.assertEqual(by_check(results)["image-weight-over-budget"][0]["status"], "fail")

    def test_css_and_font_budgets(self):
        routes = {"/": page('<link rel="stylesheet" href="/s.css">'), "/s.css": blob("text/css", 12)}
        res = by_check(self.audit(routes, "--max-css-kb", "10")[1])
        self.assertEqual(res["css-over-budget"][0]["status"], "fail")
        self.assertEqual(res["font-weight-over-budget"][0]["status"], "pass")

    def test_too_many_requests(self):
        imgs = "".join(f'<img src="/i{i}.gif" width=1 height=1>' for i in range(8))
        routes = {"/": page(body=imgs)} | {f"/i{i}.gif": ("image/gif", b"GIF89a", CACHE) for i in range(8)}
        res = by_check(self.audit(routes, "--max-requests", "5")[1])
        self.assertEqual(res["too-many-requests"][0]["status"], "warn")
        self.assertEqual(by_check(self.audit(routes)[1])["too-many-requests"][0]["status"], "pass")

    def test_uncompressed_text_and_no_cache_headers(self):
        routes = {"/": page('<script defer src="/big.js"></script><script defer src="/ok.js"></script>'),
                  "/big.js": blob("application/javascript", 15, {}),
                  "/ok.js": ("application/javascript", b"var a=1;", {"ETag": '"1"'})}
        _, results, _ = self.audit(routes)
        res = by_check(results, "warn")
        self.assertEqual([f["location"][-7:] for f in res["uncompressed-text"]], ["/big.js"])
        self.assertEqual([f["location"][-7:] for f in res["no-cache-headers"]], ["/big.js"])

    def test_render_blocking_script_and_lookalikes(self):
        head = ('<script src="/block.js"></script><script defer src="/d.js"></script>'
                '<script async src="/a.js"></script><script type="module" src="/m.js"></script>')
        js = ("application/javascript", b"var a=1;", CACHE)
        routes = {"/": page(head), "/block.js": js, "/d.js": js, "/a.js": js, "/m.js": js}
        _, results, _ = self.audit(routes)
        flagged = by_check(results, "warn")["render-blocking-script"]
        self.assertEqual([f["location"][-9:] for f in flagged], ["/block.js"])

    def test_unused_preload_and_lookalike(self):
        css = ("text/css", b"h1{color:#222}", CACHE)
        head = ('<link rel="preload" href="/used.css" as="style"><link rel="preload" href="/unused.css" as="style">'
                '<link rel="stylesheet" href="/used.css">')
        routes = {"/": page(head), "/used.css": css, "/unused.css": css}
        _, results, _ = self.audit(routes)
        flagged = by_check(results, "warn")["unused-preload"]
        self.assertEqual([f["location"][-11:] for f in flagged], ["/unused.css"])

    def test_dir_fixture_blocking_and_preload(self):
        _, results, _ = run_check(SCRIPT, FIX / "blocking", "--runs", "1")
        self.assertEqual(len(by_check(results, "warn")["render-blocking-script"]), 1)
        _, results, _ = run_check(SCRIPT, FIX / "preload", "--runs", "1")
        self.assertEqual([f["location"][-11:] for f in by_check(results, "warn")["unused-preload"]], ["/unused.css"])

    def test_lean_page_has_no_fail_or_warn(self):
        proc, results, _ = run_check(SCRIPT, FIX / "lean", "--runs", "2")
        self.assertEqual(results["summary"]["fail"] + results["summary"]["warn"], 0, proc.stdout)
        self.assertEqual(proc.returncode, 0)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestSlowDevice(unittest.TestCase):
    def test_busy_loop_produces_long_task(self):
        proc, results, _ = run_check(SCRIPT, FIX / "busy", "--runs", "1", "--cpu-slowdown", "4")
        task = by_check(results, "warn")["long-task"][0]
        self.assertRegex(task["message"], r"ran (\d{3,4}) ms")
        self.assertGreaterEqual(int(task["message"].split("ran ")[1].split(" ms")[0]), 400)
        self.assertIn("not field data", task["message"])
        self.assertGreater(results["metrics"][0]["runs"][0]["longest"]["duration"], 399)

    def test_late_inserted_content_shifts_layout(self):
        proc, results, _ = run_check(SCRIPT, FIX / "shift", "--runs", "1")
        self.assertGreater(results["metrics"][0]["median"]["cls"], 0.1, proc.stdout)
        self.assertIn(by_check(results)["layout-shift"][0]["status"], ("warn", "fail"))

    def test_metrics_key_and_html_table(self):
        proc, results, out = run_check(SCRIPT, FIX / "lean", "--runs", "2", "--strict")
        m = results["metrics"][0]
        self.assertEqual(len(m["runs"]), 2)
        self.assertEqual(set(m["median"]), {"fcp", "lcp", "tbt", "cls"})
        self.assertEqual(m["cpu_slowdown"], 4)
        self.assertIn("Measured numbers", (out / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(proc.returncode, 0)

    def test_other_engines_cannot_run(self):
        proc, results, _ = run_check(SCRIPT, FIX / "lean", "--browser", "firefox")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Chromium", proc.stderr)

    def test_help_works(self):
        proc, _, _ = run_check(SCRIPT, "--help")
        self.assertEqual(proc.returncode, 0)


@unittest.skipUnless(HAVE_BROWSER, "playwright + chromium not installed")
class TestDeadStartPage(unittest.TestCase):
    """R14: a start page that cannot be opened is exit 2 through cannot_run, naming the URL."""

    def test_connection_refused_on_the_start_page_cannot_run(self):
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{s.getsockname()[1]}/"  # nothing listens here once it is closed
        proc, _, _ = run_check(SCRIPT, url)
        self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
        self.assertIn("cannot run:", proc.stderr)
        self.assertIn(url, proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
