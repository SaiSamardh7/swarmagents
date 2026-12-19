"""Shared result format for every swarmagents check script (contract: check-results v1).

Every check writes <out>/results.json in this shape, so `check.py` can run any
of them and merge the verdicts:

    {
      "schema": "swarmagents-check/1",
      "tool": "doc_audit",            # script name without .py
      "target": "report.md",
      "seconds": 1.2,
      "summary": {"pass": 3, "warn": 1, "fail": 2, "skip": 0},
      "findings": [
        {"check": "toc-mismatch",      # stable kebab-case id of the rule
         "status": "fail",             # pass | warn | fail | skip
         "message": "TOC lists 'Pricing' but no heading has that title",
         "location": "report.md:12",   # file:line, URL, or CSS selector
         "evidence": "- [Pricing](#pricing)",
         "idea": 36,                   # docs/ideas-backlog.md number, when one applies
         "shot": null}                 # screenshot path relative to <out>, if any
      ]
    }

Exit codes, the same for every check: 0 = finished (or no failures under
--strict); 1 = --strict and at least one "fail"; 2 = could not run (bad
target, missing Playwright or browser). "warn" never fails a run.

Standard library only. Browser helpers import Playwright lazily.
"""
import functools
import html
import http.server
import json
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import unquote, unquote_plus, urljoin, urlparse

SCHEMA = "swarmagents-check/1"
STATUSES = ("fail", "warn", "pass", "skip")
EXIT_OK, EXIT_FAIL, EXIT_CANNOT_RUN = 0, 1, 2
_COLORS = {"fail": "31", "warn": "33", "pass": "32", "skip": "90"}
_MARKS = {"fail": "✗", "warn": "!", "pass": "✓", "skip": "-"}


class Report:
    """Collect findings, print them live, and write results.json + index.html."""

    def __init__(self, tool, target, quiet=False):
        self.tool, self.target, self.quiet = tool, str(target), quiet
        self.findings = []
        self.t0 = time.time()

    def add(self, check, status, message, location="", evidence="", idea=None, shot=None):
        if status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}, got {status!r}")
        f = {"check": check, "status": status, "message": message,
             "location": str(location or ""), "evidence": str(evidence or "")[:300],
             "idea": idea, "shot": shot}
        self.findings.append(f)
        if not self.quiet and status != "pass":
            self._print(f)
        return f

    def _print(self, f):
        mark, color = _MARKS[f["status"]], _COLORS[f["status"]]
        tag = f"{mark} {f['status']:<4}"
        if sys.stdout.isatty():
            tag = f"\033[{color}m{tag}\033[0m"
        where = f"  ({f['location']})" if f["location"] else ""
        print(f"   {tag} {f['check']}: {f['message'][:110]}{where[:80]}", flush=True)

    def summary(self):
        return {s: sum(f["status"] == s for f in self.findings) for s in ("pass", "warn", "fail", "skip")}

    def data(self):
        return {"schema": SCHEMA, "tool": self.tool, "target": self.target,
                "seconds": round(time.time() - self.t0, 1), "summary": self.summary(),
                "findings": self.findings}

    def finish(self, out_dir, strict=False, extra_html=""):
        """Write the report files, print a summary line, return the exit code."""
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        data = self.data()
        (out / "results.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        (out / "index.html").write_text(render_html(data, extra_html), encoding="utf-8")
        s = data["summary"]
        # --quiet hides the per-finding lines, never the verdict.
        print(f"{'' if self.quiet else chr(10)}{self.tool}: {s['fail']} fail, {s['warn']} warn, "
              f"{s['pass']} pass, {s['skip']} skip in {data['seconds']}s")
        if not self.quiet:
            print(f"report: {(out / 'index.html').resolve()}")
        return EXIT_FAIL if strict and s["fail"] else EXIT_OK


def cannot_run(message):
    """Exit 2 with a message on stderr: the check could not run at all."""
    print(f"cannot run: {message}", file=sys.stderr)
    sys.exit(EXIT_CANNOT_RUN)


def render_html(data, extra_html=""):
    e = html.escape
    colors = {"fail": "#c0262d", "warn": "#b26a00", "pass": "#1f8a4c", "skip": "#6b6b7b"}
    order = {s: i for i, s in enumerate(STATUSES)}
    rows = []
    for f in sorted(data["findings"], key=lambda f: order[f["status"]]):
        shot = (f'<a href="{e(f["shot"])}"><img src="{e(f["shot"])}" alt="" loading="lazy"></a>'
                if f.get("shot") else "")
        idea = f' <span class="idea">idea #{f["idea"]}</span>' if f.get("idea") else ""
        rows.append(
            f'<tr class="s-{f["status"]}"><td><span class="chip" style="background:{colors[f["status"]]}">'
            f'{f["status"]}</span></td><td><b>{e(f["check"])}</b>{idea}<div>{e(f["message"])}</div>'
            + (f'<code>{e(f["evidence"])}</code>' if f["evidence"] else "")
            + f'</td><td class="loc">{e(f["location"])}</td><td>{shot}</td></tr>')
    s = data["summary"]
    chips = "".join(f'<span class="chip" style="background:{colors[k]}">{s[k]} {k}</span>'
                    for k in STATUSES if s.get(k))
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(data['tool'])} report</title><style>
body{{margin:2rem auto;max-width:72rem;padding:0 1rem;color:#1c1c28;font:15px/1.5 system-ui,sans-serif}}
table{{border-collapse:collapse;width:100%}} td{{border-top:1px solid #e2e2ea;padding:.5rem;vertical-align:top}}
.chip{{color:#fff;border-radius:999px;padding:.1rem .6rem;margin-right:.4rem;font-size:.8rem;font-weight:600}}
.s-fail{{background:#fff6f6}} .s-warn{{background:#fffaf0}} code{{display:block;font-size:.8rem;color:#555;
white-space:pre-wrap;word-break:break-all}} .loc{{font-size:.8rem;color:#6b6b7b;word-break:break-all}}
.idea{{font-size:.75rem;color:#6b6b7b}} img{{width:220px;border:1px solid #ddd;border-radius:4px}}
</style></head><body><h1>{e(data['tool'])}</h1><p>{e(data['target'])} · {data['seconds']}s</p>
<p>{chips or 'No findings.'}</p>{extra_html}<table>{''.join(rows)}</table></body></html>"""


def base_args(parser, default_out):
    """Add the flags every check shares: -o/--out, --strict, --quiet."""
    parser.add_argument("-o", "--out", default=default_out, help=f"report directory (default: {default_out})")
    parser.add_argument("--strict", action="store_true", help="exit 1 if any check fails")
    parser.add_argument("--quiet", action="store_true", help="print only the summary line")
    return parser


# ---------- browser helpers (Playwright is imported only when called) ----------

def require_playwright():
    """Return playwright.sync_api, or exit 2 with install instructions."""
    try:
        from playwright import sync_api
    except ImportError:
        cannot_run("this check needs Playwright:\n"
                   "  pip install playwright && python3 -m playwright install chromium")
    return sync_api


def launch(pw, browser="chromium", headed=False, slow_mo=0):
    """Launch a browser; fall back to an installed Chrome when bundled Chromium is missing."""
    from playwright.sync_api import Error
    kind = getattr(pw, browser)
    try:
        return kind.launch(headless=not headed, slow_mo=slow_mo)
    except Error as err:
        if browser != "chromium":
            cannot_run(f"{browser} is not installed: python3 -m playwright install {browser}\n{err}")
        try:
            return kind.launch(headless=not headed, slow_mo=slow_mo, channel="chrome")
        except Error as err2:
            cannot_run("no browser could be started: python3 -m playwright install chromium\n"
                       f"{err}\nInstalled Chrome also failed: {err2}")


# ---------- origin guard shared by the two checks that submit and click ----------

SAFE_METHODS = ("GET", "HEAD")
MIN_TYPED = 6  # shorter test values ("1", "test") would match ordinary URLs, so they are not matched
REDIRECTS = (301, 302, 303, 307, 308)
MAX_HOPS = 10


def origin_of(url):
    """(scheme, host:port) of a URL; ws and wss count as http and https."""
    p = urlparse(url)
    return ({"ws": "http", "wss": "https"}.get(p.scheme, p.scheme), p.netloc)


class Guard:
    """Keep the data a browser check types and submits on the site being audited.

    Installed on a browser context (so on every page, popup and new tab in it) by `guard()`:
      - a request to another origin is aborted when it is not GET or HEAD, when its URL or body contains
        a value the audit typed (`typed`), or when it is a main-frame document load after the context's
        first one (ordinary cross-origin GETs for images, fonts, scripts and styles still load);
      - a non-GET/HEAD request to this origin (and a GET carrying a typed value) is fetched here without
        following redirects, and is aborted when any answer in a redirect chain points to another origin,
        so a 307/308 cannot re-send the body there. Redirects that re-send the body are followed here, so
        the browser sees only the final answer and its address stays the original one; a redirect that
        becomes a GET (301/302 of a POST, 303) is handed to the browser as it is;
      - a WebSocket to another origin is refused before the handshake.
    Each block appends the other host (only the host, never a URL or a value) to `blocked`.
    Set `.offline = True` after the context goes offline: same-origin requests then pass straight
    through so that the browser's own offline error applies.
    """

    def __init__(self, ctx, url, blocked, typed=()):
        self.home, self.blocked, self.typed = origin_of(url), blocked, set()
        self.offline, self.first_load_done = False, False
        self.webkit = ctx.browser is not None and ctx.browser.browser_type.name == "webkit"
        self.add_typed(typed)
        if not hasattr(ctx, "route_web_socket"):
            cannot_run("this check needs Playwright 1.48 or later to keep WebSockets on the audited site; "
                       "run: python3 -m pip install -U playwright")
        ctx.route("**/*", self._route)
        ctx.route_web_socket(re.compile(".*"), self._socket)

    def add_typed(self, values):
        self.typed.update(v.lower() for v in values if isinstance(v, str) and len(v) >= MIN_TYPED)

    def _carries(self, req):
        """True when the URL or the body of `req` holds a typed value (raw, percent-decoded, or + for
        space; letter case ignored). A value the page splits, hashes or encodes is not recognised."""
        if not self.typed:
            return False
        texts = [req.url, unquote(req.url), unquote_plus(req.url)]
        try:
            body = req.post_data_buffer
        except Exception:
            body = None
        if body:
            raw = body.decode("utf-8", "replace")
            texts += [raw, unquote(raw), unquote_plus(raw)]
        return any(v in t.lower() for v in self.typed for t in texts)

    def _refuse(self, route, url):
        from playwright.sync_api import Error
        self.blocked.append(urlparse(url).netloc)
        try:
            route.abort()
        except Error:  # the page closed first
            pass

    def _route(self, route):
        from playwright.sync_api import Error
        req = route.request
        url = req.url
        try:
            if urlparse(url).scheme not in ("http", "https"):
                return route.fallback()
            try:
                top_document = req.is_navigation_request() and req.frame.parent_frame is None
            except Error:
                top_document = False
            carries = self._carries(req)
            if origin_of(url) != self.home:
                if req.method not in SAFE_METHODS or carries or (top_document and self.first_load_done):
                    return self._refuse(route, url)
                self.first_load_done = self.first_load_done or top_document
                return route.fallback()
            self.first_load_done = self.first_load_done or top_document
            if self.offline or (req.method in SAFE_METHODS and not carries):
                return route.fallback()
            try:
                resp, cur, method = route.fetch(max_redirects=0), url, req.method
                for _ in range(MAX_HOPS):
                    where = resp.headers.get("location")
                    if resp.status not in REDIRECTS or not where:
                        break
                    target = urljoin(cur, where)
                    if origin_of(target) != self.home:
                        return self._refuse(route, target)
                    # The browser does not route what follows a redirect it follows itself, so a hop that
                    # would re-send the body (307, 308, or 301/302 of a method other than POST) is followed
                    # here. A redirect that becomes a GET without a body is left to the browser, except in
                    # WebKit, which stalls on a redirect answered from a route: there every hop is followed
                    # here and the page keeps the address it submitted to.
                    to_get = method not in SAFE_METHODS and (
                        resp.status == 303 or (resp.status in (301, 302) and method == "POST"))
                    keeps_body = resp.status in (307, 308) or (
                        resp.status in (301, 302) and method not in ("POST",) + SAFE_METHODS)
                    if not (keeps_body or self.webkit):
                        break
                    cur = target
                    if to_get:
                        method = "GET"
                        resp = route.fetch(url=cur, method="GET", post_data=b"", max_redirects=0)
                    else:
                        resp = route.fetch(url=cur, max_redirects=0)
                else:
                    return route.abort()
            except Error:
                return route.abort()
            route.fulfill(response=resp)
        except Error:  # the page closed while the request was being handled
            pass

    def _socket(self, ws):
        if origin_of(ws.url) != self.home:
            self.blocked.append(urlparse(ws.url).netloc)
            ws.close()
        else:
            ws.connect_to_server()


def guard(ctx, url, blocked, typed=()):
    """Install a `Guard` for the audited `url` on a browser context; return it."""
    return Guard(ctx, url, blocked, typed)


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def serve_path(target):
    """Serve a local directory or file on 127.0.0.1; return (server, url).
    Call server.shutdown() when done. URLs pass through unchanged as (None, url)."""
    if str(target).startswith(("http://", "https://")):
        return None, str(target)
    path = Path(target).resolve()
    if not path.exists():
        cannot_run(f"not a URL or an existing path: {target}")
    root, page = (path, "") if path.is_dir() else (path.parent, path.name)
    handler = functools.partial(_QuietHandler, directory=str(root))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/{page}"


def screenshot(page, out_dir, name, selector=None):
    """Save a screenshot under <out>/shots/, cropped to `selector` when given; return its relative path."""
    shots = Path(out_dir) / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    path = shots / f"{name}.png"
    try:
        if selector and page.locator(selector).count():
            page.locator(selector).first.screenshot(path=str(path))
        else:
            page.screenshot(path=str(path))
    except Exception:  # a failed screenshot never fails the check
        return None
    return f"shots/{path.name}"
