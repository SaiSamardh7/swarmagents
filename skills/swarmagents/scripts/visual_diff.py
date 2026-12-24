#!/usr/bin/env python3
"""Save screenshots of a site, then later tell what changed on screen (backlog idea 10).

Two modes, both Chromium through Playwright:

  snapshot  crawls same-origin pages (up to --max-pages) and saves one full-page
            PNG per page per viewport into --baseline DIR, plus manifest.json
            (page path -> file, viewport, size, and the capture settings).
  compare   captures the same pages again and compares each with its baseline.

Rules:
  visual-change  fail  the share of changed pixels is above --threshold percent.
                       The message gives the percentage and the box around the change.
  size-change    fail  the rendered page height or width moved by more than 2%.
  page-missing   fail  a baseline page no longer loads (404, error, wrong origin).
  page-new       warn  a page was found that has no baseline.
  Unchanged pages are reported as `visual-change` with status pass. When DIR has no
  manifest, or the capture settings differ from the baseline's, the check cannot run
  (exit 2): take a new snapshot.

The pixel comparison runs inside the browser (no image library needed): both PNGs are
drawn to canvases and a pixel counts as changed when any colour channel differs by
more than 8 of 255 (absorbs anti-aliasing). Area present in only one of the two
screenshots counts as changed. The diff image (changed pixels red over a dimmed copy
of the current page) is saved under <out>/diffs/ and linked from the finding.

Captures are made deterministic: CSS animations and transitions off, text caret hidden,
reduced-motion on, fonts and network idle awaited, device scale factor 1, UTC time zone,
en-US locale. `--freeze-time` additionally pins Date and Math.random in the page; it is
opt-in because some pages break when time stands still. `--ignore SELECTOR` (repeatable)
paints matching elements a flat colour in both captures so clocks and ads do not count;
the masked box keeps its size, so a mask only helps when the element's size is stable.
Capture settings are stored in the manifest; compare inherits them, and an explicit flag
that disagrees with the baseline (or a different browser version) means cannot run.

Does NOT cover: lazy content that needs scrolling, hover or focus states, logged-in
pages, cross-browser differences, or pages that are not reachable through plain links.

Requires Playwright (pip install playwright && python3 -m playwright install chromium).

Usage:
    python3 scripts/visual_diff.py snapshot dist/ --baseline shots/main --ignore "#clock"
    python3 scripts/visual_diff.py compare dist/ --baseline shots/main --threshold 0.1 --strict
    python3 scripts/visual_diff.py snapshot http://localhost:8000 --baseline b --viewports phone,desktop

Point it at a local or staging build.
"""
import argparse
import base64
import hashlib
import json
import re
import struct
import sys
from collections import deque
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

IDEA = 10
TOOL = "visual_diff"
SCHEMA = "swarmagents-visual-diff/1"
VIEWPORTS = {"phone": (375, 812), "desktop": (1280, 800)}
DEFAULT_VIEWPORTS = "desktop,phone"
SIZE_TOLERANCE = 0.02
CHANNEL_TOLERANCE = 8
MASK_RULE = ("{background:#f0f !important;background-image:none !important;color:transparent !important;"
             "text-shadow:none !important;box-shadow:none !important;border-color:#f0f !important;"
             "outline:none !important}")
STABLE_CSS = ("*,*::before,*::after{animation:none !important;transition:none !important;"
              "caret-color:transparent !important;scroll-behavior:auto !important}")
FREEZE_JS = """(() => {
  const fixed = 1700000000000, RealDate = Date;
  class FakeDate extends RealDate {
    constructor(...a) { if (a.length === 0) super(fixed); else super(...a); }
    static now() { return fixed; }
  }
  window.Date = FakeDate;
  let s = 12345;
  Math.random = () => { s = (s * 1664525 + 1013904223) % 4294967296; return s / 4294967296; };
})();"""

DIFF_JS = """async ([a, b, tol]) => {
  const load = src => new Promise((ok, bad) => {
    const i = new Image(); i.onload = () => ok(i); i.onerror = () => bad(new Error('decode failed')); i.src = src; });
  const [ia, ib] = await Promise.all([load(a), load(b)]);
  const read = img => { const c = document.createElement('canvas'); c.width = img.width; c.height = img.height;
    const x = c.getContext('2d', {willReadFrequently: true}); x.drawImage(img, 0, 0);
    return x.getImageData(0, 0, img.width, img.height).data; };
  const da = read(ia), db = read(ib);
  const W = Math.max(ia.width, ib.width), H = Math.max(ia.height, ib.height);
  const out = document.createElement('canvas'); out.width = W; out.height = H;
  const octx = out.getContext('2d'), od = octx.createImageData(W, H), o = od.data;
  let changed = 0, x0 = W, y0 = H, x1 = -1, y1 = -1;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const inA = x < ia.width && y < ia.height, inB = x < ib.width && y < ib.height;
    const i = (y * W + x) * 4, jb = (y * ib.width + x) * 4, ja = (y * ia.width + x) * 4;
    let diff = true;
    if (inA && inB) diff = Math.max(Math.abs(da[ja] - db[jb]), Math.abs(da[ja+1] - db[jb+1]),
                                    Math.abs(da[ja+2] - db[jb+2]), Math.abs(da[ja+3] - db[jb+3])) > tol;
    if (diff) { o[i] = 255; o[i+1] = 0; o[i+2] = 0; changed++;
      if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    else if (inB) { for (let k = 0; k < 3; k++) o[i+k] = 255 - (255 - db[jb+k]) * 0.3; }
    else { o[i] = o[i+1] = o[i+2] = 255; }
    o[i+3] = 255;
  }
  octx.putImageData(od, 0, 0);
  return {changed, total: W * H, box: changed ? [x0, y0, x1 - x0 + 1, y1 - y0 + 1] : null,
          png: out.toDataURL('image/png').split(',')[1]};
}"""

LINKS_JS = "[...document.querySelectorAll('a[href]')].map(a => a.href)"


def png_size(data):
    """(width, height) from a PNG's IHDR chunk."""
    return struct.unpack(">II", data[16:24])


def page_key(url):
    p = urlparse(url)
    return (p.path or "/") + (f"?{p.query}" if p.query else "")


def file_stem(key, viewport):
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", key.strip("/")) or "index"
    return f"{slug[:60]}-{hashlib.sha1(key.encode()).hexdigest()[:6]}-{viewport}"


class Capturer:
    """Render pages with fixed settings and crawl same-origin links."""

    def __init__(self, browser, origin, viewports, ignore, freeze_time):
        self.origin, self.ignore = origin, ignore
        self.contexts = {}
        for name in viewports:
            w, h = VIEWPORTS[name]
            ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=1,
                                      locale="en-US", timezone_id="UTC", reduced_motion="reduce",
                                      color_scheme="light")
            if freeze_time:
                ctx.add_init_script(FREEZE_JS)
            self.contexts[name] = ctx

    def capture(self, key, viewport):
        """(png bytes, same-origin link keys), or None when the page does not load as HTML."""
        page = self.contexts[viewport].new_page()
        try:
            resp = page.goto(self.origin + key, wait_until="load", timeout=20000)
            final = urlparse(page.url)
            if (resp is None or resp.status >= 400 or self.origin != f"{final.scheme}://{final.netloc}"
                    or "html" not in (resp.headers.get("content-type") or "")):
                return None
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:  # a page that never goes idle is captured as it is
                pass
            css = STABLE_CSS + "".join(f"{sel}{MASK_RULE} {sel} *{{visibility:hidden !important}}"
                                       for sel in self.ignore)
            page.add_style_tag(content=css)
            page.evaluate("document.fonts.ready.then(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))))")
            png = page.screenshot(full_page=True, animations="disabled", caret="hide")
            links = set()
            for href in page.evaluate(LINKS_JS):
                url, _ = urldefrag(urljoin(page.url, href))
                if url.startswith(self.origin + "/"):
                    links.add(page_key(url))
            return png, sorted(links)
        except Exception:
            return None
        finally:
            page.close()

    def crawl(self, seeds, max_pages):
        """Yield (key, {viewport: png}) per page; (key, None) when a page fails to load."""
        queue, seen, ok = deque(seeds), set(seeds), 0
        while queue:
            key = queue.popleft()
            shots, failed = {}, False
            for i, viewport in enumerate(self.contexts):
                got = self.capture(key, viewport)
                if got is None:
                    failed = True
                    break
                shots[viewport] = got[0]
                if i == 0:
                    for link in got[1]:
                        if link not in seen and ok + len(queue) < max_pages:
                            seen.add(link)
                            queue.append(link)
            ok += not failed
            yield key, (None if failed else shots)


def parse_args():
    p = argparse.ArgumentParser(description="Before/after screenshot comparison.",
                                epilog="Run `snapshot` once, then `compare` after each change.")
    p.add_argument("mode", choices=["snapshot", "compare"])
    p.add_argument("target", help="URL, directory or .html file to capture")
    p.add_argument("--baseline", required=True, metavar="DIR", help="where baseline PNGs and manifest.json live")
    p.add_argument("--max-pages", type=int, default=10, help="pages to crawl (default: 10)")
    p.add_argument("--viewports", help=f"comma list of {', '.join(VIEWPORTS)} (default: {DEFAULT_VIEWPORTS}; compare: the baseline's)")
    p.add_argument("--threshold", type=float, default=0.1, help="percent of changed pixels that fails a page (default: 0.1)")
    p.add_argument("--ignore", action="append", metavar="SELECTOR", help="CSS selector painted flat in both captures (repeatable)")
    p.add_argument("--freeze-time", action="store_const", const=True, default=None,
                   help="pin Date.now/new Date()/Math.random in pages (opt-in; may break some pages)")
    return _report.base_args(p, "visual-diff-report").parse_args()


def resolve_settings(args, browser_version, base):
    """Capture settings for this run; inherit the baseline's, refuse conflicting explicit flags."""
    names = (args.viewports.split(",") if args.viewports
             else list(base["settings"]["viewports"]) if base else DEFAULT_VIEWPORTS.split(","))
    for n in names:
        if n not in VIEWPORTS:
            _report.cannot_run(f"unknown viewport {n!r}; choose from {', '.join(VIEWPORTS)}")
    settings = {"browser": browser_version, "device_scale_factor": 1, "animations": "disabled",
                "viewports": {n: list(VIEWPORTS[n]) for n in names},
                "ignore": args.ignore if args.ignore is not None else (base["settings"]["ignore"] if base else []),
                "freeze_time": bool(args.freeze_time if args.freeze_time is not None
                                    else base["settings"]["freeze_time"] if base else False)}
    if base:
        diffs = [k for k in settings if settings[k] != base["settings"].get(k)]
        if diffs:
            _report.cannot_run("capture settings differ from the baseline (" + ", ".join(diffs)
                               + "); take a new snapshot or match the baseline flags")
    return settings


def load_manifest(baseline):
    path = Path(baseline) / "manifest.json"
    if not path.exists():
        _report.cannot_run(f"no baseline: {path} not found; run `snapshot` first")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("schema") != SCHEMA:
            raise ValueError("unknown schema")
        return data
    except (ValueError, OSError) as err:
        _report.cannot_run(f"unreadable baseline manifest {path}: {err}")


def do_snapshot(rep, capturer, args, settings, origin, start):
    baseline = Path(args.baseline)
    baseline.mkdir(parents=True, exist_ok=True)
    pages = {}
    for key, shots in capturer.crawl([start], args.max_pages):
        if shots is None:
            rep.add("page-unreachable", "warn", f"{key} did not load as a page, so it has no snapshot.",
                    key, idea=IDEA)
            continue
        pages[key] = {}
        for viewport, png in shots.items():
            name = file_stem(key, viewport) + ".png"
            (baseline / name).write_bytes(png)
            w, h = png_size(png)
            pages[key][viewport] = {"file": name, "width": w, "height": h}
            rep.add("snapshot-saved", "pass", f"Saved {name} ({w}x{h}).", f"{key} [{viewport}]", idea=IDEA)
    if not pages:
        _report.cannot_run(f"no page could be captured from {args.target}")
    manifest = {"schema": SCHEMA, "start": start, "settings": settings, "pages": pages}
    (baseline / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def pixel_diff(cmp_page, before_png, after_png):
    enc = lambda b: "data:image/png;base64," + base64.b64encode(b).decode()
    return cmp_page.evaluate(DIFF_JS, [enc(before_png), enc(after_png), CHANNEL_TOLERANCE])


def do_compare(rep, capturer, cmp_page, args, base, out):
    baseline = Path(args.baseline)
    expected = base["pages"]
    seeds = list(dict.fromkeys([base["start"], *expected]))
    seen_ok = set()
    for key, shots in capturer.crawl(seeds, max(args.max_pages, len(seeds))):
        if shots is None:
            if key in expected:
                rep.add("page-missing", "fail", f"{key} was in the baseline but no longer loads (404, error or redirect away).",
                        key, idea=IDEA)
            continue
        seen_ok.add(key)
        if key not in expected:
            rep.add("page-new", "warn", f"{key} exists now but has no baseline. Take a new snapshot to include it.",
                    key, idea=IDEA)
            continue
        for viewport, png in shots.items():
            compare_one(rep, cmp_page, baseline, expected[key].get(viewport), key, viewport, png, args.threshold, out)


def compare_one(rep, cmp_page, baseline, entry, key, viewport, png, threshold, out):
    where = f"{key} [{viewport}]"
    if entry is None or not (baseline / entry["file"]).exists():
        rep.add("visual-change", "skip", f"The baseline has no screenshot for {where}.", where, idea=IDEA)
        return
    before = (baseline / entry["file"]).read_bytes()
    bw, bh = entry["width"], entry["height"]
    w, h = png_size(png)
    if before == png:
        rep.add("visual-change", "pass", f"{where} is identical to the baseline.", where, idea=IDEA)
        return
    diff = pixel_diff(cmp_page, before, png)
    pct = 100 * diff["changed"] / diff["total"]
    shot = None
    if diff["changed"]:
        diffs = Path(out) / "diffs"
        diffs.mkdir(parents=True, exist_ok=True)
        name = file_stem(key, viewport) + "-diff.png"
        (diffs / name).write_bytes(base64.b64decode(diff["png"]))
        shot = f"diffs/{name}"
    box = (f"changed region x={diff['box'][0]} y={diff['box'][1]} size {diff['box'][2]}x{diff['box'][3]} px"
           if diff["box"] else "no pixel changed")
    if abs(h - bh) / bh > SIZE_TOLERANCE or abs(w - bw) / bw > SIZE_TOLERANCE:
        rep.add("size-change", "fail",
                f"{where} rendered {bw}x{bh} before and {w}x{h} now; the page grew or shrank by more than 2%. "
                f"The diff covers the overlap ({pct:.3g}% of pixels differ; {box}).",
                where, evidence=f"baseline {bw}x{bh}, now {w}x{h}", idea=IDEA, shot=shot)
    elif pct > threshold:
        rep.add("visual-change", "fail",
                f"{where} changed: {pct:.3g}% of pixels differ (limit {threshold:g}%); {box}.",
                where, evidence=f"{diff['changed']} of {diff['total']} pixels", idea=IDEA, shot=shot)
    else:
        rep.add("visual-change", "pass",
                f"{where} differs by only {pct:.3g}% of pixels, within the {threshold:g}% limit.",
                where, idea=IDEA)


def main():
    args = parse_args()
    base = load_manifest(args.baseline) if args.mode == "compare" else None
    sync_api = _report.require_playwright()
    server, url = _report.serve_path(args.target)
    rep = _report.Report(TOOL, args.target, quiet=args.quiet)
    try:
        with sync_api.sync_playwright() as pw:
            browser = _report.launch(pw)
            settings = resolve_settings(args, browser.version, base)
            parsed = urlparse(url)
            origin, start = f"{parsed.scheme}://{parsed.netloc}", page_key(url)
            probe = browser.new_page()
            try:
                probe.goto(origin + start, wait_until="commit", timeout=20000)
            except sync_api.Error as err:  # a start page that cannot be opened has been judged by nobody
                _report.cannot_run(f"could not open {origin + start}: {str(err).splitlines()[0]}")
            finally:
                probe.close()
            capturer = Capturer(browser, origin, settings["viewports"], settings["ignore"], settings["freeze_time"])
            if base is None:
                do_snapshot(rep, capturer, args, settings, origin, start)
            else:
                cmp_page = browser.new_page()
                cmp_page.set_content("<!DOCTYPE html><html><body></body></html>")
                do_compare(rep, capturer, cmp_page, args, base, args.out)
            browser.close()
    finally:
        if server:
            server.shutdown()
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
