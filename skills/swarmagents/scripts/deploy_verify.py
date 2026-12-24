#!/usr/bin/env python3
"""Verify a deployment after it goes out: smoke test, health, and deployed version.

Smoke test (idea 76), for every path given:
  fail  smoke-path-failed     the path answers 4xx/5xx, times out or cannot connect, returns an empty body,
                              or returns a recognisable error page (framework error overlay, "Application
                              error", default gateway/proxy page, a stack trace)
  fail  expected-text-missing --expect-text does not appear in the page
  fail  redirect-loop         redirects go in a circle (or more than 10 hops)
  warn  slow-response         slower than --slow-ms (default 2000)
Health (idea 77):
  fail  health-failed         the health endpoint does not answer 200, or its JSON says anything but
                              ok/healthy/up/pass (keys status, health, state; nested checks/components
                              entries that report down also count)
  warn  health-missing        --health not given and none of /healthz, /health, /api/health answers 200
Version (idea 78), read from --version-path (body: plain text, or JSON keys version/commit/sha/git_sha/build),
--version-meta NAME (an HTML meta tag on the first path) or --version-header NAME (a response header of
the first path), compared with --expect-commit (a SHA, or `auto` = `git rev-parse HEAD` here):
  fail  version-mismatch      different, unless one is a prefix of the other with at least 7 characters
  warn  version-unavailable   no version could be read: never treated as a pass

Only GET requests are sent. Does NOT cover: pages that need a login, JavaScript-rendered content (the raw
HTML is read, not a browser), load or soak testing, or checking that the right *code* runs. An error page
whose wording is not in the built-in list is not recognised, and --expect-text matches exactly (case-sensitive).

Usage:
    python3 scripts/deploy_verify.py --url https://staging.example.com
    python3 scripts/deploy_verify.py --url https://example.com --paths / /about --health /healthz \\
        --version-path /version --expect-commit auto --expect-text "Sign in" --strict
"""
import argparse
import http.client
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

MAX_BODY = 1_000_000
MAX_HOPS = 10
OK_WORDS = {"ok", "healthy", "up", "pass", "passing"}
DOWN_WORDS = {"down", "fail", "failed", "failing", "unhealthy", "error", "critical", "fatal", "unavailable", "outage"}
STATUS_KEYS = ("status", "health", "state")
GROUP_KEYS = ("checks", "components")
VERSION_KEYS = ("version", "commit", "sha", "git_sha", "build")
DISCOVER_HEALTH = ("/healthz", "/health", "/api/health")
ERROR_PAGES = [
    (re.compile(r"application error: a (server|client)-side exception", re.I), "Next.js application error page"),
    (re.compile(r"id=[\"']__next_error__|nextjs-portal|vite-error-overlay|react-error-overlay", re.I), "framework error overlay"),
    (re.compile(r"<(title|h1)[^>]*>\s*(application error|internal server error|5\d\d\b[^<]{0,40}"
                r"|bad gateway|service (temporarily )?unavailable|gateway time-?out|whitelabel error page)", re.I),
     "default server error page"),
    (re.compile(r"an error occurred in the application and your page could not be served", re.I), "Heroku error page"),
    (re.compile(r"cf-error-details|error code:? 5\d\d\b", re.I), "Cloudflare error page"),
    (re.compile(r"Traceback \(most recent call last\)|^\s+at [\w.$<>]+ \(.+:\d+:\d+\)|Stack trace:|"
                r"Exception in thread|java\.lang\.\w+Exception", re.M), "stack trace"),
    (re.compile(r"you're seeing this error because you have <code>DEBUG = True", re.I), "Django debug page"),
]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _http_opener():
    """An opener that speaks only http and https (no file: or ftp: handlers) and never redirects."""
    opener = urllib.request.OpenerDirector()
    for handler in (urllib.request.ProxyHandler(), urllib.request.HTTPHandler(), urllib.request.HTTPSHandler(),
                    urllib.request.HTTPDefaultErrorHandler(), urllib.request.HTTPErrorProcessor(), _NoRedirect(),
                    urllib.request.UnknownHandler()):
        opener.add_handler(handler)
    return opener


_OPENER = _http_opener()


def fetch(url, timeout):
    """GET url, following redirects by hand. Returns status, headers, body, ms, error, loop."""
    seen, started = set(), time.time()
    result = {"status": None, "headers": {}, "body": "", "error": None, "loop": False, "url": url}
    for _ in range(MAX_HOPS + 1):
        if url in seen:
            result["loop"] = True
            break
        seen.add(url)
        req = urllib.request.Request(url, headers={"User-Agent": "swarmagents-deploy-verify"})
        try:
            resp = _OPENER.open(req, timeout=timeout)
        except urllib.error.HTTPError as err:
            resp = err
        except (urllib.error.URLError, OSError, http.client.HTTPException) as err:
            result["error"] = str(getattr(err, "reason", err))
            break
        try:
            raw = resp.read(MAX_BODY)
        except (OSError, http.client.HTTPException) as err:
            result["error"] = f"connection broke while reading: {err}"
            break
        result.update(status=resp.status if hasattr(resp, "status") else resp.code, headers=dict(resp.headers.items()),
                      body=raw.decode("utf-8", "replace"), url=url)
        location = resp.headers.get("Location")
        if 300 <= result["status"] < 400 and location:
            url = urllib.parse.urljoin(url, location)
            scheme = urllib.parse.urlsplit(url).scheme.lower()
            if scheme not in ("http", "https"):
                result["error"] = f"it redirects to a {scheme or 'non-web'}: address, which is never followed"
                break
            continue
        break
    else:
        result["loop"] = True
    result["ms"] = round((time.time() - started) * 1000)
    return result


def error_page(body):
    """Name of the error page `body` looks like, or None."""
    return next((name for pattern, name in ERROR_PAGES if pattern.search(body)), None)


def health_problem(data, nested=False, depth=0):
    """Why parsed JSON says the service is down, or None. Top-level status must be ok-like;
    inside checks/components only an explicit down-like value counts."""
    if depth > 4:
        return None
    if isinstance(data, list):
        return next((p for p in (health_problem(i, nested, depth + 1) for i in data) if p), None)
    if not isinstance(data, dict):
        return None
    for key, value in data.items():
        word = value.strip().lower() if isinstance(value, str) else None
        down = value is False or (word is not None and word in DOWN_WORDS)
        if key.lower() in STATUS_KEYS:
            if down or (not nested and word is not None and word not in OK_WORDS):
                return f'"{key}" is {value!r}'
        elif key.lower() in GROUP_KEYS or nested:
            if isinstance(value, (dict, list)):
                inner = health_problem(value, True, depth + 1)
                if inner:
                    return f"{key}: {inner}"
            elif down:
                return f'"{key}" is {value!r}'
    return None


def check_health(rep, base, path, timeout):
    res = fetch(base + path, timeout)
    if res["error"] or res["status"] != 200:
        got = res["error"] or f"status {res['status']}"
        rep.add("health-failed", "fail", f"the health endpoint {path} did not answer 200 ({got})", base + path, idea=77)
        return
    problem = None
    try:
        problem = health_problem(json.loads(res["body"]))
    except ValueError:
        pass
    if problem:
        rep.add("health-failed", "fail", f"the health endpoint {path} answers 200 but reports a problem: {problem}",
                base + path, res["body"][:200], idea=77)
    else:
        rep.add("health-failed", "pass", f"health endpoint {path} is healthy", base + path, idea=77)


def version_from(body, headers, meta, header):
    """Candidate version strings read from one source."""
    if header:
        value = next((v for k, v in headers.items() if k.lower() == header.lower()), None)
        return [value.strip()] if value and value.strip() else []
    if meta:
        for pattern in (rf"<meta[^>]+name=[\"']{re.escape(meta)}[\"'][^>]*content=[\"']([^\"']*)",
                        rf"<meta[^>]+content=[\"']([^\"']*)[\"'][^>]*name=[\"']{re.escape(meta)}[\"']"):
            m = re.search(pattern, body, re.I)
            if m and m.group(1).strip():
                return [m.group(1).strip()]
        return []
    try:
        data = json.loads(body)
    except ValueError:
        first = body.strip().split()
        return first[:1] if first and len(body) < 500 and "<" not in body else []
    found = []
    stack = [data]
    while stack:
        node = stack.pop(0)
        if isinstance(node, dict):
            found += [str(v) for k, v in node.items() if k.lower() in VERSION_KEYS and isinstance(v, (str, int))]
            stack += [v for v in node.values() if isinstance(v, dict)][:5]
    return found[:6]


def versions_match(deployed, expected):
    a, b = deployed.lower().lstrip("v"), expected.lower().lstrip("v")
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 7 and long_.startswith(short)


def check_version(rep, base, args, first):
    expected = args.expect_commit
    source = args.version_path or args.version_meta or args.version_header
    if expected == "auto":
        done = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
        if done.returncode:
            _report.cannot_run("--expect-commit auto needs a git repository here: " + done.stderr.strip())
        expected = done.stdout.strip()
    if not source and not expected:
        rep.add("version-mismatch", "skip", "version not checked: give --expect-commit and one of "
                "--version-path, --version-meta, --version-header", base, idea=78)
        return
    if not source:
        rep.add("version-unavailable", "warn", "no place to read the deployed version from: give --version-path, "
                "--version-meta or --version-header", base, idea=78)
        return
    where = args.version_path or (f"meta {args.version_meta}" if args.version_meta else f"header {args.version_header}")
    page = fetch(base + args.version_path, args.timeout) if args.version_path else first
    candidates = []
    if page and not page["error"] and page["status"] == 200:
        candidates = version_from(page["body"], page["headers"], args.version_meta, args.version_header)
    if not candidates:
        why = "" if page and page["status"] == 200 else " (the page did not answer 200)"
        rep.add("version-unavailable", "warn", f"could not read a deployed version from {where}{why}; "
                "the deployed version is unverified", base, idea=78)
    elif not expected:
        rep.add("version-mismatch", "pass", f"deployed version is {candidates[0]} (no --expect-commit to compare)",
                base, idea=78)
    elif any(versions_match(c, expected) for c in candidates):
        rep.add("version-mismatch", "pass", f"deployed version {candidates[0]} matches {expected[:12]}", base, idea=78)
    else:
        rep.add("version-mismatch", "fail", f"deployed version is {', '.join(candidates)} but {expected[:12]} was "
                "approved; the wrong build may be live", base, idea=78)


def main():
    ap = argparse.ArgumentParser(description="Smoke-test a deployment, check its health endpoint and its version.")
    ap.add_argument("--url", required=True, help="base URL, e.g. https://staging.example.com")
    ap.add_argument("--paths", nargs="+", default=["/"], help="paths to smoke test (default: /)")
    ap.add_argument("--health", help="health endpoint path, e.g. /healthz")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--version-path", help="path whose body holds the deployed version")
    src.add_argument("--version-meta", metavar="NAME", help="HTML meta tag name on the first path")
    src.add_argument("--version-header", metavar="NAME", help="response header on the first path")
    ap.add_argument("--expect-commit", help="approved SHA, or `auto` for git rev-parse HEAD")
    ap.add_argument("--expect-text", help="text every smoke-tested page must contain")
    ap.add_argument("--slow-ms", type=int, default=2000, help="warn above this response time (default 2000)")
    ap.add_argument("--timeout", type=float, default=10, help="seconds per request (default 10)")
    _report.base_args(ap, "deploy-verify-report")
    args = ap.parse_args()
    if not args.url.startswith(("http://", "https://")):
        _report.cannot_run("--url must start with http:// or https://")
    base = args.url.rstrip("/")
    rep = _report.Report("deploy_verify", base, quiet=args.quiet)

    first = None
    for path in args.paths:
        res = fetch(base + path, args.timeout)
        first = first or res
        loc = base + path
        if res["loop"]:
            rep.add("redirect-loop", "fail", f"{path} redirects in a circle and never reaches a page", loc, idea=76)
            continue
        problem = None
        if res["error"]:
            problem = f"could not be fetched ({res['error']})"
        elif res["status"] >= 400:
            problem = f"answers HTTP {res['status']}"
        elif not res["body"].strip():
            problem = "returns an empty page"
        elif error_page(res["body"]):
            problem = f"returns what looks like an error page ({error_page(res['body'])})"
        if problem:
            rep.add("smoke-path-failed", "fail", f"{path} {problem}", loc, res["body"].strip()[:200], idea=76)
            continue
        rep.add("smoke-path-failed", "pass", f"{path} answers {res['status']} in {res['ms']} ms", loc, idea=76)
        if args.expect_text is not None and args.expect_text not in res["body"]:
            rep.add("expected-text-missing", "fail", f"{path} does not contain the expected text {args.expect_text!r}",
                    loc, idea=76)
        if res["ms"] > args.slow_ms:
            rep.add("slow-response", "warn", f"{path} took {res['ms']} ms (limit {args.slow_ms} ms)", loc, idea=76)

    if args.health:
        check_health(rep, base, args.health, args.timeout)
    else:
        found = next((p for p in DISCOVER_HEALTH if fetch(base + p, args.timeout)["status"] == 200), None)
        if found:
            check_health(rep, base, found, args.timeout)
        else:
            rep.add("health-missing", "warn", "no health endpoint found (tried " + ", ".join(DISCOVER_HEALTH) +
                    "); add one so deploys can be verified", base, idea=77)

    check_version(rep, base, args, first)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
