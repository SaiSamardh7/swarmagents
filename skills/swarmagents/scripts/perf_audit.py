#!/usr/bin/env python3
"""Check a page's weight budgets and how it loads on a slow device.

Part 1, budgets (backlog idea 71): loads each page once in Chromium and adds up
the bytes the network really transferred, per kind of file. Checks page weight,
JavaScript, CSS, image and font weight, request count, large text files sent
without compression, static assets sent without any cache header, synchronous
scripts in <head>, and <link rel=preload> resources the page never uses (Chrome's
own "preloaded but not used" console warning).

Part 2, slow devices (idea 72): reloads each page --runs times (default 3) in a
fresh browser context with the CPU slowed by Chrome DevTools Protocol
(`Emulation.setCPUThrottlingRate`, default 4x) and optionally a slow network
(`Network.emulateNetworkConditions`). Measures first contentful paint, largest
contentful paint, total blocking time and cumulative layout shift, and reports
the MEDIAN of the runs, plus any single main-thread task over 250 ms.

Honest limits: the timing numbers are LAB measurements taken on this machine
under a simulated slowdown. They change from run to run and are not field data
from real users. Because of that, a time-based rule is only a `fail` when the
median is over the limit by more than the spread (max minus min) of the runs;
otherwise it is a `warn`. Total blocking time is approximated from long tasks
(each task's time beyond 50 ms, counted after first contentful paint). Layout
shift is the plain sum of all shifts without recent user input (not Chrome's
session-window maximum), so it can read higher than Lighthouse. KB means 1024
bytes. Long-task script URLs come from Chrome's long-animation-frame entries and
are missing when the browser does not report them. Not covered: field data, a
cold server or CDN, HTTP/2 effects, or anything behind a login. Chromium only
(it needs the DevTools Protocol); other engines exit with "cannot run".

Rules: page-weight-over-budget, js-over-budget, css-over-budget,
image-weight-over-budget, font-weight-over-budget, too-many-requests,
uncompressed-text, no-cache-headers, render-blocking-script, unused-preload,
slow-fcp, slow-lcp, high-blocking-time, layout-shift, long-task.

Usage:
    python3 scripts/perf_audit.py <url | dir | file.html> [options]
    python3 scripts/perf_audit.py dist/ --max-pages 3
    python3 scripts/perf_audit.py http://localhost:8000 --max-js-kb 300 --runs 5
    python3 scripts/perf_audit.py dist/ --cpu-slowdown 6 --network slow4g --strict
"""
import argparse
import html
import re
import statistics
import sys
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

KB = 1024
LAB = ("Lab measurement on this machine under simulated slowdown; it varies between runs "
       "and is not field data.")
SLOW4G = {"latency": 150, "downloadThroughput": 1.6e6 / 8, "uploadThroughput": 0.75e6 / 8}
TEXT_TYPES = ("html", "css", "javascript", "ecmascript", "json", "svg")
CDP_KIND = {"Document": "html", "Script": "js", "Stylesheet": "css", "Image": "image", "Font": "font"}
STATIC_KINDS = ("js", "css", "image", "font")
# metric -> (default warn, default fail, label, unit)
TIMING = {"fcp": (1800, 3000, "First contentful paint", "ms"),
          "lcp": (2500, 4000, "Largest contentful paint", "ms"),
          "tbt": (200, 600, "Total blocking time", "ms"),
          "cls": (0.1, 0.25, "Layout shift", "")}
TIMING_CHECK = {"fcp": "slow-fcp", "lcp": "slow-lcp", "tbt": "high-blocking-time", "cls": "layout-shift"}
BUDGETS = {  # kind -> (check id, label, default KB limit)
    "page": ("page-weight-over-budget", "Page weight", 2000),
    "js": ("js-over-budget", "JavaScript", 500),
    "css": ("css-over-budget", "CSS", 150),
    "image": ("image-weight-over-budget", "Images", 1000),
    "font": ("font-weight-over-budget", "Fonts", 300),
}

# Rules that always report a result (pass included); the rest only appear when they find something.
_ALWAYS = {"page-weight-over-budget", "js-over-budget", "css-over-budget", "image-weight-over-budget",
           "font-weight-over-budget", "too-many-requests"}

INIT_JS = """(() => {
  const p = {fcp: null, lcp: null, cls: 0, tasks: [], loafs: []};
  window.__perf = p;
  const watch = (type, fn) => { try { new PerformanceObserver(l => l.getEntries().forEach(fn))
    .observe({type, buffered: true}); } catch (e) {} };
  watch('paint', e => { if (e.name === 'first-contentful-paint') p.fcp = e.startTime; });
  watch('largest-contentful-paint', e => { p.lcp = e.startTime; });
  watch('layout-shift', e => { if (!e.hadRecentInput) p.cls += e.value; });
  watch('longtask', e => p.tasks.push({start: e.startTime, duration: e.duration}));
  watch('long-animation-frame', e => p.loafs.push({start: e.startTime, duration: e.duration,
    scripts: (e.scripts || []).map(s => ({url: s.sourceURL, duration: s.duration}))}));
})()"""

PAGE_JS = """() => ({
  blocking: [...document.head.querySelectorAll('script[src]')]
    .filter(s => !s.hasAttribute('async') && !s.hasAttribute('defer') && !s.async && s.type !== 'module')
    .map(s => s.src),
  preloads: [...document.querySelectorAll('link[rel~=preload][href]')].map(l => l.href),
  links: [...document.querySelectorAll('a[href]')].map(a => a.href)
})"""


# ---------- pure classification: numbers in, findings out ----------

def kb(n_bytes):
    return n_bytes / KB


def _level(value, limit):
    return "fail" if value > limit else "warn" if value > limit / 2 else "pass"


def _short(url):
    path = urlparse(url).path or "/"
    return path if len(path) <= 60 else "..." + path[-57:]


def _largest(resources, n=3):
    top = sorted(resources, key=lambda r: -r["bytes"])[:n]
    return "; ".join(f"{_short(r['url'])} {kb(r['bytes']):.1f} KB" for r in top) or "no resources"


def resource_kind(res):
    return CDP_KIND.get(res.get("type"), "other")


def classify_budgets(resources, blocking, unused_preloads, limits):
    """resources: [{url, type, mime, bytes, headers}], limits: {page, js, css, image, font, requests}.
    Returns [(check, status, message, evidence, location)]."""
    out = []
    kinds = {k: [r for r in resources if resource_kind(r) == k] for k in ("js", "css", "image", "font")}
    kinds["page"] = resources
    for kind, (check, label, _default) in BUDGETS.items():
        group = kinds[kind]
        size, limit = kb(sum(r["bytes"] for r in group)), limits[kind]
        status = _level(size, limit)
        what = "The page transfers" if kind == "page" else f"{label} transfer"
        tail = ("which is over the budget" if status == "fail" else
                "which is over half the budget" if status == "warn" else "within the budget")
        out.append((check, status,
                    f"{what} {size:.1f} KB in {len(group)} request(s) (measured from the network responses), "
                    f"{tail} of {limit} KB.", _largest(group), ""))
    n = len(resources)
    out.append(("too-many-requests", "warn" if n > limits["requests"] else "pass",
                f"The page makes {n} requests (limit {limits['requests']}); each one costs time on a slow network.",
                _largest(resources), ""))
    for r in resources:
        mime = (r.get("mime") or "").lower()
        enc = r["headers"].get("content-encoding", "")
        if r["bytes"] > 10 * KB and any(t in mime for t in TEXT_TYPES) and not enc:
            out.append(("uncompressed-text", "warn",
                        f"This {kb(r['bytes']):.1f} KB text file was sent without compression; gzip or brotli "
                        f"usually cuts it by 70% or more.", f"{mime}, no content-encoding", r["url"]))
        h = r["headers"]
        if resource_kind(r) in STATIC_KINDS and not any(k in h for k in ("cache-control", "etag", "last-modified")):
            out.append(("no-cache-headers", "warn",
                        "This static file was sent with no Cache-Control, ETag or Last-Modified header, so "
                        "browsers re-download it on every visit.", _short(r["url"]), r["url"]))
    for url in blocking:
        out.append(("render-blocking-script", "warn",
                    "A synchronous script in <head> stops the page from showing until it has downloaded and "
                    "run; add defer or async.", _short(url), url))
    for url in unused_preloads:
        out.append(("unused-preload", "warn",
                    "This resource is preloaded but the page never uses it, which wastes bandwidth; remove the "
                    "preload or check its `as` value.", _short(url), url))
    return [o for o in out if o[1] != "pass" or o[0] in _ALWAYS]


def _median(runs, key):
    vals = [r[key] for r in runs if r.get(key) is not None]
    return (statistics.median(vals), max(vals) - min(vals), len(vals)) if vals else (None, 0, 0)


def classify_timing(runs, thresholds, cpu, network, long_task_ms=250):
    """runs: [{fcp, lcp, tbt, cls, longest: {duration, url} or None}], thresholds: {metric: (warn, fail)}.
    A time-based `fail` needs the median to beat the limit by more than the spread of the runs.
    Returns [(check, status, message, evidence, location)]."""
    out = []
    ctx = (f"median of {len(runs)} load(s) under {cpu}x CPU slowdown"
           + (f", {network} network" if network != "none" else ""))
    for key, (warn_at, fail_at) in thresholds.items():
        _w, _f, label, unit = TIMING[key]
        check = TIMING_CHECK[key]
        med, spread, n = _median(runs, key)
        if med is None:
            out.append((check, "skip", f"{label} could not be measured in any run (the page painted nothing "
                                       f"or the browser did not report it).", "", ""))
            continue
        fmt = (lambda v: f"{v:.3f}") if key == "cls" else (lambda v: f"{v:.0f} ms")
        text = f"{label} is {fmt(med)} ({ctx}; spread {fmt(spread)})"
        if med > fail_at and med - fail_at > spread:
            status, note = "fail", f", above the {fmt(fail_at)} limit."
        elif med > fail_at:
            status, note = "warn", (f", above the {fmt(fail_at)} limit by less than the spread between runs, "
                                    f"so this is a warning, not a failure.")
        elif med > warn_at:
            status, note = "warn", f", above the {fmt(warn_at)} warning level."
        else:
            status, note = "pass", f", within the {fmt(warn_at)} warning level."
        out.append((check, status, f"{text}{note} {LAB}", "", ""))
    longest = [r["longest"] for r in runs if r.get("longest")]
    if longest:
        durations = sorted(t["duration"] for t in longest)
        med = statistics.median(durations)
        if med > long_task_ms:
            task = min(longest, key=lambda t: abs(t["duration"] - med))
            out.append(("long-task", "warn",
                        f"A single main-thread task ran {task['duration']:.0f} ms (limit {long_task_ms} ms) "
                        f"during load ({ctx}); the page cannot react to taps or scrolling meanwhile. {LAB}",
                        task.get("url") or "script URL not reported by the browser", task.get("url") or ""))
    return out


def long_task_of(perf):
    """Longest main-thread task of one load, with a script URL when a long-animation-frame overlaps it."""
    if not perf["tasks"]:
        return None
    task = max(perf["tasks"], key=lambda t: t["duration"])
    url = ""
    for frame in perf["loafs"]:
        if frame["start"] <= task["start"] + task["duration"] and task["start"] <= frame["start"] + frame["duration"]:
            scripts = [s for s in frame["scripts"] if s.get("url")]
            if scripts:
                url = max(scripts, key=lambda s: s["duration"])["url"]
                break
    return {"duration": task["duration"], "start": task["start"], "url": url}


def summarise_run(perf):
    fcp = perf["fcp"]
    tbt = sum(max(0, t["duration"] - 50) for t in perf["tasks"] if fcp is None or t["start"] >= fcp)
    return {"fcp": fcp, "lcp": perf["lcp"], "tbt": tbt, "cls": perf["cls"], "longest": long_task_of(perf)}


# ---------- browser measurement ----------

def load_budget_page(browser, url):
    """One cold, unthrottled load: every network response, head scripts, preloads, links, unused preloads."""
    ctx = browser.new_context()
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Network.enable")
    seen, sizes, warned = {}, {}, []
    cdp.on("Network.responseReceived", lambda e: seen.__setitem__(e["requestId"], e))
    cdp.on("Network.loadingFinished", lambda e: sizes.__setitem__(e["requestId"], e["encodedDataLength"]))
    page.on("console", lambda m: warned.append(m.text) if "preloaded using link preload" in m.text else None)
    resp = page.goto(url, wait_until="load")
    info = page.evaluate(PAGE_JS)
    if info["preloads"]:
        page.wait_for_timeout(3500)  # Chrome reports unused preloads about 3 s after the load event
    resources = []
    for rid, ev in seen.items():
        r = ev["response"]
        if r["url"].startswith("data:") or rid not in sizes:
            continue
        resources.append({"url": r["url"], "type": ev.get("type"), "mime": r.get("mimeType", ""),
                          "status": r["status"], "bytes": int(sizes[rid]),
                          "headers": {k.lower(): v for k, v in r["headers"].items()}})
    unused = []
    for text in warned:
        m = re.search(r"The resource (\S+) was preloaded", text)
        if m and m.group(1) in info["preloads"] and m.group(1) not in unused:
            unused.append(m.group(1))
    ctx.close()
    return {"status": resp.status if resp else 0, "resources": resources, "blocking": info["blocking"],
            "unused": unused, "links": info["links"]}


def load_throttled(browser, url, cpu, network):
    """One cold load with CPU (and optionally network) throttling; return the raw perf object."""
    ctx = browser.new_context()
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": cpu})
    if network == "slow4g":
        cdp.send("Network.enable")
        cdp.send("Network.emulateNetworkConditions", {"offline": False, **SLOW4G})
    page.add_init_script(INIT_JS)
    page.goto(url, wait_until="load", timeout=120000)
    page.wait_for_timeout(1500)  # let late paints, shifts and tasks settle
    perf = page.evaluate("window.__perf")
    ctx.close()
    return perf


def crawl_targets(first, links, seen, limit):
    base = urlparse(first)
    out = []
    for href in links:
        u = urldefrag(urljoin(first, href))[0]
        p = urlparse(u)
        ext = Path(p.path).suffix.lower()
        if p.netloc == base.netloc and p.scheme in ("http", "https") and ext in ("", ".html", ".htm") \
                and u not in seen and u not in out and not p.query:
            out.append(u)
    return out[:max(0, limit)]


def metrics_table(metrics):
    e = html.escape
    rows = "".join(
        f"<tr><td>{e(m['url'])}</td><td>{m['transferred_kb']['page']:.0f}</td><td>{m['requests']}</td>"
        + "".join(f"<td>{'-' if m['median'][k] is None else format(m['median'][k], '.3f' if k == 'cls' else '.0f')}</td>"
                  for k in TIMING) + "</tr>" for m in metrics)
    return ("<h2>Measured numbers</h2><p>Lab measurements on this machine under simulated slowdown "
            "(median of the runs); not field data.</p><table style='margin-bottom:1rem'>"
            "<tr><th>Page</th><th>KB</th><th>Requests</th><th>FCP ms</th><th>LCP ms</th><th>TBT ms</th>"
            f"<th>CLS</th></tr>{rows}</table>")


def main():
    ap = argparse.ArgumentParser(description="Budget and slow-device performance audit (Chromium only).")
    ap.add_argument("target", help="URL, directory or .html file")
    _report.base_args(ap, "perf-audit-report")
    ap.add_argument("--browser", default="chromium", help="only chromium works (needs the DevTools Protocol)")
    ap.add_argument("--max-pages", type=int, default=5, help="pages to audit, following same-origin links (default 5)")
    for kind, (_c, label, default) in BUDGETS.items():
        ap.add_argument(f"--max-{kind}-kb", type=float, default=default, help=f"{label} budget in KB (default {default})")
    ap.add_argument("--max-requests", type=int, default=60, help="request count that triggers a warning (default 60)")
    ap.add_argument("--cpu-slowdown", type=float, default=4, help="CPU slowdown factor (default 4)")
    ap.add_argument("--network", choices=("slow4g", "none"), default="none", help="network throttling (default none)")
    ap.add_argument("--runs", type=int, default=3, help="throttled loads per page; the median is reported (default 3)")
    ap.add_argument("--long-task-ms", type=float, default=250, help="single-task warning limit (default 250)")
    for key, (warn_at, fail_at, label, _u) in TIMING.items():
        ap.add_argument(f"--{key}-warn", type=float, default=warn_at, help=f"{label} warning level (default {warn_at})")
        ap.add_argument(f"--{key}-fail", type=float, default=fail_at, help=f"{label} failure level (default {fail_at})")
    args = ap.parse_args()
    if args.browser != "chromium":
        _report.cannot_run("the performance audit needs the Chrome DevTools Protocol, so it runs in Chromium only.")
    limits = {k: getattr(args, f"max_{k}_kb") for k in BUDGETS} | {"requests": args.max_requests}
    thresholds = {k: (getattr(args, f"{k}_warn"), getattr(args, f"{k}_fail")) for k in TIMING}

    sync_api = _report.require_playwright()
    server, start = _report.serve_path(args.target)
    rep = _report.Report("perf_audit", args.target, quiet=args.quiet)
    metrics = []
    try:
        with sync_api.sync_playwright() as pw:
            browser = _report.launch(pw, "chromium")
            queue, seen = [start], set()
            while queue and len(seen) < args.max_pages:
                url = queue.pop(0)
                if url in seen:
                    continue
                seen.add(url)
                try:
                    budget = load_budget_page(browser, url)
                except sync_api.Error as err:
                    if url == start:
                        _report.cannot_run(f"could not open {url}: {str(err).splitlines()[0]}")
                    rep.add("page-load-failed", "skip", f"Could not load the page: {str(err).splitlines()[0]}",
                            url, idea=71)
                    continue
                if budget["status"] >= 400:
                    rep.add("page-load-failed", "skip", f"The page answered HTTP {budget['status']}, so it was not measured.",
                            url, idea=71)
                    continue
                queue += [u for u in crawl_targets(url, budget["links"], seen | set(queue),
                                                   args.max_pages - len(seen) - len(queue))]
                findings = classify_budgets(budget["resources"], budget["blocking"], budget["unused"], limits)
                runs = []
                for _ in range(max(1, args.runs)):
                    runs.append(summarise_run(load_throttled(browser, url, args.cpu_slowdown, args.network)))
                findings += classify_timing(runs, thresholds, args.cpu_slowdown, args.network, args.long_task_ms)
                for check, status, message, evidence, location in findings:
                    idea = 72 if check in set(TIMING_CHECK.values()) | {"long-task"} else 71
                    rep.add(check, status, message, location or url, evidence, idea=idea)
                res = budget["resources"]
                metrics.append({
                    "url": url, "requests": len(res),
                    "transferred_kb": {k: round(kb(sum(r["bytes"] for r in res if k == "page" or resource_kind(r) == k)), 1)
                                       for k in ("page", "js", "css", "image", "font")},
                    "largest": [{"url": r["url"], "kb": round(kb(r["bytes"]), 1)}
                                for r in sorted(res, key=lambda r: -r["bytes"])[:3]],
                    "cpu_slowdown": args.cpu_slowdown, "network": args.network, "runs": runs,
                    "median": {k: _median(runs, k)[0] for k in TIMING},
                    "spread": {k: _median(runs, k)[1] for k in TIMING},
                    "note": LAB})
            browser.close()
    finally:
        if server:
            server.shutdown()
    code = rep.finish(args.out, args.strict, extra_html=metrics_table(metrics))
    _add_metrics(args.out, metrics)
    sys.exit(code)


def _add_metrics(out_dir, metrics):
    """Add the measured numbers to results.json under a top-level `metrics` key."""
    import json
    path = Path(out_dir) / "results.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["metrics"] = metrics
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
