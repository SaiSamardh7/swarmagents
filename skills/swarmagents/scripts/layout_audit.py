#!/usr/bin/env python3
"""Check that pages lay out, load fonts and serve images properly on phone, tablet and desktop.

Opens each page (same-origin links are crawled up to --max-pages) at phone 375x812,
tablet 768x1024 and desktop 1280x800 in Chromium, saves one screenshot per page per
viewport, and reports:

  Layout, per viewport (idea 1)
    horizontal-overflow  fail  the page scrolls sideways; names the widest elements
    content-offscreen    fail  text sits wholly outside the screen with no way to scroll to it
    text-clipped         warn  hidden-overflow box cuts its text off (no ellipsis)
    elements-overlap     warn  two blocks of text sit on top of each other
    tap-target-small     warn  phone only: a control smaller than 44x44 px
  Fonts (idea 12)
    font-failed          fail  a declared @font-face file did not load (error, 4xx/5xx)
    font-fallback        warn  text asks for a web font first, but it is not loaded
  Images (idea 73)
    image-oversized      warn  file is more than 2x the pixels the screen can show
    image-heavy          warn  over 300 KB (fail over 1 MB), see --heavy-warn-kb / --heavy-fail-kb
    image-legacy-format  warn  PNG/JPEG over 200 KB with no WebP/AVIF alternative
    image-no-dimensions  warn  <img> without width/height or aspect-ratio: the page jumps as it loads

Font and image findings that do not depend on the screen size are reported once per page.

Not covered: text contrast, CSS background images in the oversize/format rules, fonts
that are neither declared with @font-face nor installed (system stacks are never
flagged), carousels and off-canvas menus beyond the exemptions below, and anything
that only appears after a click or a scroll (see click_audit.py).

Exemptions that keep the layout rules quiet: text-overflow ellipsis, visually-hidden
(screen-reader) text, content clipped by a scroll/carousel container, off-canvas drawers
(aria-hidden or a transform), skip links parked 900+ px off screen, badges of up to 3
characters, and links inside a sentence.

Requires Playwright (pip install playwright && python3 -m playwright install chromium).

Usage:
    python3 scripts/layout_audit.py <url | dir | file.html> [options]
    python3 scripts/layout_audit.py dist/ --max-pages 8 --viewports phone,desktop
    python3 scripts/layout_audit.py http://localhost:3000 --strict
"""
import argparse
import math
import re
import sys
from pathlib import Path
from urllib.parse import urldefrag, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

VIEWPORTS = {"phone": (375, 812, 2), "tablet": (768, 1024, 2), "desktop": (1280, 800, 1)}
LEGACY_BYTES = 200 * 1024
ASSET_EXT = re.compile(r"\.(png|jpe?g|gif|webp|avif|svg|ico|pdf|zip|css|js|json|xml|woff2?|ttf|mp4|mp3)$", re.I)

# Runs inside the page. Returns every measurement; Python decides what to report.
ANALYZE_JS = r"""(opts) => {
  const vw = window.innerWidth, root = document.documentElement;
  const SKIP = new Set(['SCRIPT','STYLE','NOSCRIPT','TEMPLATE','HEAD','META','LINK','TITLE']);
  const cs = el => getComputedStyle(el);
  const uniqueId = el => el.id && document.querySelectorAll('#' + CSS.escape(el.id)).length === 1;
  function cssPath(el) {
    const parts = [];
    while (el && el.nodeType === 1 && el !== root) {
      if (uniqueId(el)) { parts.unshift('#' + CSS.escape(el.id)); break; }
      let part = el.tagName.toLowerCase();
      const p = el.parentElement;
      if (p) {
        const same = [...p.children].filter(c => c.tagName === el.tagName);
        if (same.length > 1) part += ':nth-of-type(' + (same.indexOf(el) + 1) + ')';
      }
      parts.unshift(part); el = p;
    }
    return parts.join(' > ');
  }
  const shown = el => el.checkVisibility
    ? el.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})
    : (r => r.width > 0 && r.height > 0)(el.getBoundingClientRect());
  const CLIP_RE = /rect\(\s*[01](px)?[ ,]+[01](px)?[ ,]+[01](px)?[ ,]+[01](px)?\s*\)/;
  function hiddenTechnique(el) {
    const s = cs(el), r = el.getBoundingClientRect();
    return CLIP_RE.test(s.clip || '') || /inset\((50|100)%/.test(s.clipPath || '')
      || parseFloat(s.textIndent) <= -999
      || ((r.width <= 2 || r.height <= 2) && (s.overflowX !== 'visible' || s.overflowY !== 'visible'));
  }
  function srOnly(el) {
    for (let a = el; a && a !== document.body; a = a.parentElement) if (hiddenTechnique(a)) return true;
    return false;
  }
  function drawer(el) {  // off-canvas menus: aria-hidden, or moved by a transform
    for (let a = el; a && a !== document.body; a = a.parentElement) {
      if (a.getAttribute('aria-hidden') === 'true') return true;
      const s = cs(a);
      if ((s.position === 'fixed' || s.position === 'absolute') && s.transform !== 'none') return true;
    }
    return false;
  }
  const clips = s => s.overflowX !== 'visible' || s.overflowY !== 'visible';
  function clipChain(el) {  // ancestors whose overflow actually clips this element
    const list = []; let pos = cs(el).position;
    for (let a = el.parentElement; a && a !== document.body && a !== root; a = a.parentElement) {
      if (pos === 'fixed') break;
      const s = cs(a);
      if (pos === 'absolute' && s.position === 'static' && s.transform === 'none') continue;
      if (clips(s)) list.push(a);
      pos = s.position;
    }
    return list;
  }
  function clipRect(r, chain) {
    let l = r.left, t = r.top, rt = r.right, b = r.bottom;
    for (const a of chain) {
      const ar = a.getBoundingClientRect(), s = cs(a);
      if (s.overflowX !== 'visible') { l = Math.max(l, ar.left); rt = Math.min(rt, ar.right); }
      if (s.overflowY !== 'visible') { t = Math.max(t, ar.top); b = Math.min(b, ar.bottom); }
    }
    return rt - l > 1 && b - t > 1 ? {l, t, r: rt, b} : null;
  }
  const snippet = (s, n) => String(s).replace(/\s+/g, ' ').trim().slice(0, n || 60);
  const all = [...document.body.querySelectorAll('*')].filter(e => !SKIP.has(e.tagName)).slice(0, 4000);

  // --- sideways scrolling ---
  const ox = cs(root).overflowX !== 'visible' ? cs(root).overflowX : cs(document.body).overflowX;
  const scrollW = root.scrollWidth;
  const canScroll = !['hidden', 'clip'].includes(ox) && scrollW > vw + 1;
  const over = [];
  if (canScroll) {
    for (const el of all) {
      if (cs(el).position === 'fixed' || !shown(el)) continue;
      const c = clipRect(el.getBoundingClientRect(), clipChain(el));
      if (c && c.r > vw + 1) over.push({el, right: c.r});
    }
  }
  const overSet = new Set(over.map(o => o.el));
  const overflow = over.filter(o => { for (let a = o.el.parentElement; a; a = a.parentElement) if (overSet.has(a)) return false; return true; })
    .sort((a, b) => b.right - a.right).slice(0, 3)
    .map(o => ({selector: cssPath(o.el), right: Math.round(o.right)}));

  // --- text owners: elements with their own text, with the box of each text run ---
  const owners = [];
  for (const el of all) {
    const rects = []; let chars = 0;
    for (const n of el.childNodes) {
      if (n.nodeType !== 3 || !n.nodeValue.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(n);
      for (const r of rg.getClientRects()) if (r.width > 1 && r.height > 1) rects.push(r);
      chars += n.nodeValue.trim().length;
    }
    if (!chars || !rects.length || !shown(el) || srOnly(el)) continue;
    const chain = clipChain(el);
    const clipped = rects.map(r => clipRect(r, chain)).filter(Boolean);
    owners.push({el, chars, rects: clipped, text: snippet(el.textContent)});
  }

  // --- text wholly outside the screen ---
  const offscreen = [];
  for (const o of owners) {
    if (!o.rects.length || drawer(o.el)) continue;
    const L = Math.min(...o.rects.map(r => r.l)), R = Math.max(...o.rects.map(r => r.r));
    let side = '';
    if (R <= 0 && L > -900) side = 'left';
    else if (L >= vw && L < vw + 900 && !(canScroll && L < scrollW)) side = 'right';
    if (side) offscreen.push({selector: cssPath(o.el), side, text: o.text});
  }

  // --- text cut off by hidden overflow ---
  const clipped = [];
  for (const el of all) {
    if (['INPUT', 'TEXTAREA', 'SELECT', 'IMG', 'svg'].includes(el.tagName)) continue;
    const s = cs(el);
    if (!['hidden', 'clip'].includes(s.overflowX) || s.display === 'inline' || s.textOverflow === 'ellipsis') continue;
    if (el.scrollWidth <= el.clientWidth + 1 || !shown(el) || srOnly(el)) continue;
    const er = el.getBoundingClientRect(); let cut = '';
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n && !cut; n = walker.nextNode()) {
      if (!n.nodeValue.trim()) continue;
      const rg = document.createRange(); rg.selectNodeContents(n);
      for (const r of rg.getClientRects()) if (r.right > er.right + 1 || r.left < er.left - 1) cut = n.nodeValue;
    }
    if (cut) clipped.push({selector: cssPath(el), text: snippet(cut), scroll: el.scrollWidth, client: el.clientWidth});
  }

  // --- text on top of text ---
  const layered = o => o.chars <= 3 && (a => { for (; a && a !== document.body; a = a.parentElement)
    if (['absolute', 'fixed'].includes(cs(a).position)) return true; return false; })(o.el);
  const cand = owners.map(o => {
    const rects = o.rects.filter(r => r.r > 0 && r.l < vw);
    return rects.length ? Object.assign({}, o, {rects, top: Math.min(...rects.map(r => r.t)), bottom: Math.max(...rects.map(r => r.b))}) : null;
  }).filter(Boolean).slice(0, 2500).sort((a, b) => a.top - b.top);
  const overlaps = [];
  for (let i = 0; i < cand.length && overlaps.length < 8; i++) {
    for (let j = i + 1; j < cand.length && cand[j].top < cand[i].bottom; j++) {
      const a = cand[i], b = cand[j];
      if (a.el.contains(b.el) || b.el.contains(a.el) || layered(a) || layered(b)) continue;
      let hit = false;
      for (const ra of a.rects) for (const rb of b.rects) {
        const w = Math.min(ra.r, rb.r) - Math.max(ra.l, rb.l), h = Math.min(ra.b, rb.b) - Math.max(ra.t, rb.t);
        if (w <= 0 || h <= 0) continue;
        const small = Math.min((ra.r - ra.l) * (ra.b - ra.t), (rb.r - rb.l) * (rb.b - rb.t));
        if (w * h >= 100 && w * h / small >= 0.3) hit = true;
      }
      if (hit) overlaps.push({selector: cssPath(a.el), other: cssPath(b.el), text: a.text, otherText: b.text});
    }
  }

  // --- controls too small to tap ---
  const taps = [];
  if (opts.phone) {
    const TAP = 'a[href],button,input:not([type=hidden]),select,textarea,summary,[role=button],[role=link],'
      + '[role=tab],[role=menuitem],[role=checkbox],[role=switch],[onclick]';
    const set = new Set(document.body.querySelectorAll(TAP));
    for (const el of set) {
      if (el.disabled || (el.parentElement && el.parentElement.closest(TAP)) || !shown(el) || srOnly(el)) continue;
      const r = el.getBoundingClientRect();
      if (r.right <= 0 || r.left >= vw) continue;
      let w = r.width, h = r.height;
      for (const lab of (el.labels || [])) { const lr = lab.getBoundingClientRect(); w = Math.max(w, lr.width); h = Math.max(h, lr.height); }
      if (w >= 43.5 && h >= 43.5) continue;
      if (el.tagName === 'A' && cs(el).display === 'inline') {  // link inside a sentence
        const own = el.textContent.trim().length, whole = el.parentElement.textContent.trim().length;
        if (whole - own >= 8) continue;
      }
      taps.push({selector: cssPath(el), width: Math.round(w), height: Math.round(h),
                 text: snippet(el.textContent || el.getAttribute('aria-label') || el.value || el.tagName)});
    }
  }

  // --- fonts ---
  const faces = []; document.fonts.forEach(f => faces.push({family: f.family.replace(/^["']|["']$/g, ''), status: f.status}));
  const declared = new Set(faces.map(f => f.family.toLowerCase())), usedMap = {};
  for (const o of owners) {
    const fam = cs(o.el).fontFamily.split(',')[0].trim().replace(/^["']|["']$/g, '');
    if (!declared.has(fam.toLowerCase())) continue;
    (usedMap[fam] = usedMap[fam] || {family: fam, selector: cssPath(o.el), count: 0}).count++;
  }

  // --- images ---
  const MODERN = /\.(webp|avif)(\?|#|\s|,|$)|image\/(webp|avif)/i;
  const images = [];
  for (const img of document.images) {
    const r = img.getBoundingClientRect();
    if (!r.width || !r.height || !img.currentSrc || !shown(img)) continue;
    const pic = img.closest('picture');
    let modern = MODERN.test(img.srcset || '');
    if (pic) for (const s of pic.querySelectorAll('source')) if (MODERN.test((s.srcset || '') + ' ' + (s.type || ''))) modern = true;
    images.push({selector: cssPath(img), src: img.currentSrc, natural: img.naturalWidth, width: r.width,
                 dpr: window.devicePixelRatio, modern,
                 sized: (img.hasAttribute('width') && img.hasAttribute('height')) || cs(img).aspectRatio !== 'auto'});
  }

  const links = [...new Set([...document.querySelectorAll('a[href]')].map(a => a.href))];
  return {vw, scrollW, canScroll, overflow, offscreen: offscreen.slice(0, 8), clipped: clipped.slice(0, 8),
          overlaps, taps: taps.slice(0, 12), faces, used: Object.values(usedMap), images, links};
}"""


def parse_viewports(text):
    names = [n.strip() for n in text.split(",") if n.strip()]
    bad = [n for n in names if n not in VIEWPORTS]
    if bad or not names:
        _report.cannot_run(f"--viewports takes {', '.join(VIEWPORTS)}; got {text!r}")
    return names


def normalize(url):
    """Drop the #fragment and a trailing index.html so a page is crawled once."""
    return re.sub(r"/index\.html?$", "/", urldefrag(url)[0])


def crawlable(link, origin):
    p = urlparse(link)
    return p.scheme in ("http", "https") and f"{p.scheme}://{p.netloc}" == origin and not ASSET_EXT.search(p.path)


def load_page(browser, url, vp, out_dir, name):
    """Open `url` at viewport `vp`. Returns (data, net, shot) or (None, error, None)."""
    w, h, dpr = VIEWPORTS[vp]
    ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=dpr, has_touch=vp == "phone")
    try:
        page = ctx.new_page()
        responses, failed = [], []
        page.on("response", responses.append)
        page.on("requestfailed", failed.append)
        try:
            main = page.goto(url, wait_until="load", timeout=20000)
        except Exception as err:  # navigation error or timeout
            return None, str(err).splitlines()[0], None
        if main is not None and main.status >= 400:
            return None, f"the page answered HTTP {main.status}", None
        try:
            page.wait_for_load_state("networkidle", timeout=4000)
        except Exception:
            pass  # a page that never goes quiet is still worth auditing
        page.evaluate("Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 3000))])")
        page.evaluate("window.scrollTo(0, 0)")
        data = page.evaluate(ANALYZE_JS, {"phone": vp == "phone"})
        net = {"images": {}, "font_failures": []}
        for r in responses:
            kind = r.request.resource_type
            if kind == "image" and r.status < 400:
                try:
                    net["images"][r.url] = r.request.sizes()["responseBodySize"]
                except Exception:
                    net["images"][r.url] = len(r.body())
            elif kind == "font" and r.status >= 400:
                net["font_failures"].append((r.url, f"HTTP {r.status}"))
        net["font_failures"] += [(r.url, "request failed") for r in failed if r.resource_type == "font"]
        return data, net, _report.screenshot(page, out_dir, name)
    finally:
        ctx.close()


def report_layout(rep, data, vp, path, shot):
    def add(check, status, message, selector, evidence=""):
        rep.add(check, status, message, f"{path} @ {vp}: {selector}", evidence, idea=1, shot=shot)

    if data["overflow"]:
        names = ", ".join(f"{o['selector']} (reaches {o['right']}px)" for o in data["overflow"])
        add("horizontal-overflow", "fail",
            f"The page scrolls sideways: it is {data['scrollW']}px wide on a {data['vw']}px screen. "
            f"Widest elements: {names}. Let them wrap or shrink, or put them in a scrolling wrapper.",
            data["overflow"][0]["selector"], names)
    elif data["canScroll"]:
        add("horizontal-overflow", "fail",
            f"The page scrolls sideways: it is {data['scrollW']}px wide on a {data['vw']}px screen.", "html")
    for o in data["offscreen"]:
        add("content-offscreen", "fail",
            f"Text is {o['side']} of the screen and cannot be scrolled to: \"{o['text']}\". Move it into view or remove it.",
            o["selector"], o["text"])
    for c in data["clipped"]:
        add("text-clipped", "warn",
            f"Text is cut off by its box ({c['scroll']}px of text in {c['client']}px): \"{c['text']}\". "
            "Let the box grow or wrap, or truncate with an ellipsis on purpose.", c["selector"], c["text"])
    for o in data["overlaps"]:
        add("elements-overlap", "warn",
            f"Two pieces of text sit on top of each other: \"{o['text']}\" and \"{o['otherText']}\". "
            f"Check margins, line-height and positioning around {o['other']}.", o["selector"], o["otherText"])
    for t in data["taps"]:
        add("tap-target-small", "warn",
            f"Control \"{t['text']}\" is {t['width']}x{t['height']}px; fingers need at least 44x44px. Add padding or a min size.",
            t["selector"], t["text"])


def report_fonts(rep, data, net, vp, path, once, shot):
    statuses = {}
    for f in data["faces"]:
        statuses.setdefault(f["family"], set()).add(f["status"])
    failing = "; ".join(f"{u.rsplit('/', 1)[-1]} ({why})" for u, why in net["font_failures"])
    errored = [fam for fam, st in statuses.items() if "error" in st]
    for fam in errored:
        if (path, "font-failed", fam) not in once:
            once.add((path, "font-failed", fam))
            rep.add("font-failed", "fail", f"The font file for \"{fam}\" did not load, so text falls back to another font. "
                    "Fix the file path or upload the missing file.", f"{path} @ {vp}: @font-face {fam}", failing, idea=12, shot=shot)
    for url, why in ([] if errored else net["font_failures"]):
        if (path, "font-failed", url) not in once:
            once.add((path, "font-failed", url))
            rep.add("font-failed", "fail", f"A font file failed to load ({why}). Fix its URL.",
                    f"{path} @ {vp}: {url}", url, idea=12, shot=shot)
    for u in data["used"]:
        if "loaded" not in statuses.get(u["family"], statuses.get(u["family"].lower(), set())) \
                and (path, "font-fallback", u["family"]) not in once:
            once.add((path, "font-fallback", u["family"]))
            rep.add("font-fallback", "warn",
                    f"{u['count']} text block(s) ask for \"{u['family']}\" first, but it is not loaded, so they show in a fallback font.",
                    f"{path} @ {vp}: {u['selector']}", u["family"], idea=12, shot=shot)


def report_images(rep, data, net, vp, path, once, args, shot):
    names = {i["src"]: i["selector"] for i in data["images"]}

    def add(check, status, message, src, selector, key):
        if (path, check, key) in once:
            return
        once.add((path, check, key))
        rep.add(check, status, message, f"{path} @ {vp}: {selector}", src, idea=73, shot=shot)

    for i in data["images"]:
        sel, name = i["selector"], urlparse(i["src"]).path.rsplit("/", 1)[-1]
        if i["natural"] > 2 * i["width"] * i["dpr"] and not name.lower().endswith(".svg"):
            rep.add("image-oversized", "warn",
                    f"{name} is {i['natural']}px wide but shows at {round(i['width'])}px "
                    f"(about {math.ceil(i['width'] * i['dpr'])}px is enough on this screen). Serve a smaller file.",
                    f"{path} @ {vp}: {sel}", i["src"], idea=73, shot=shot)
        size = net["images"].get(i["src"], 0)
        if name.lower().endswith((".png", ".jpg", ".jpeg")) and size > LEGACY_BYTES and not i["modern"]:
            add("image-legacy-format", "warn", f"{name} is {size // 1024} KB as PNG/JPEG with no WebP or AVIF alternative. "
                "Offer one through <picture> or srcset.", i["src"], sel, i["src"])
        if not i["sized"]:
            add("image-no-dimensions", "warn", f"{name} has no width/height attributes or aspect-ratio, "
                "so the page jumps when it loads. Add width and height.", i["src"], sel, sel)
    for src, size in net["images"].items():
        name = urlparse(src).path.rsplit("/", 1)[-1] or src
        if size > args.heavy_warn_kb * 1024:
            fail = size > args.heavy_fail_kb * 1024
            add("image-heavy", "fail" if fail else "warn",
                f"{name} transfers {size // 1024} KB (limit {args.heavy_fail_kb if fail else args.heavy_warn_kb} KB). "
                "Compress it or serve a smaller size.", src, names.get(src, urlparse(src).path), src)


def audit(browser, start, rep, args, views):
    origin = "{0.scheme}://{0.netloc}".format(urlparse(start))
    queue, seen, count, once = [start], {normalize(start)}, 0, set()
    while queue and count < args.max_pages:
        url = queue.pop(0)
        path = urlparse(url).path or "/"
        slug = re.sub(r"[^a-z0-9]+", "-", path.lower()).strip("-") or "home"
        for vp in views:
            data, net, shot = load_page(browser, url, vp, args.out, f"{count + 1:02d}-{slug}-{vp}")
            if data is None:
                if count == 0 and vp == views[0]:
                    _report.cannot_run(f"could not open {url}: {net}")
                rep.add("page-loaded", "skip", f"Could not audit {path} at {vp}: {net}.", f"{path} @ {vp}", idea=1)
                continue
            before = len(rep.findings)
            report_layout(rep, data, vp, path, shot)
            report_fonts(rep, data, net, vp, path, once, shot)
            report_images(rep, data, net, vp, path, once, args, shot)
            if len(rep.findings) == before:
                rep.add("page-audited", "pass", f"{path} at {vp}: nothing to report.", f"{path} @ {vp}", idea=1, shot=shot)
            if vp == views[0]:
                for link in data["links"]:
                    link = normalize(link)
                    if link not in seen and crawlable(link, origin):
                        seen.add(link)
                        queue.append(link)
        count += 1
    return count


def main():
    ap = argparse.ArgumentParser(description="Audit layout, fonts and images at phone, tablet and desktop sizes.")
    ap.add_argument("target", help="URL, directory or .html file")
    ap.add_argument("--max-pages", type=int, default=5, help="same-origin pages to audit (default 5)")
    ap.add_argument("--viewports", default="phone,tablet,desktop", help="comma list of phone,tablet,desktop")
    ap.add_argument("--heavy-warn-kb", type=int, default=300, help="warn on images above this many KB (default 300)")
    ap.add_argument("--heavy-fail-kb", type=int, default=1024, help="fail on images above this many KB (default 1024)")
    _report.base_args(ap, "layout-audit-report")
    args = ap.parse_args()
    views = parse_viewports(args.viewports)
    sync_api = _report.require_playwright()
    server, url = _report.serve_path(args.target)
    rep = _report.Report("layout_audit", args.target, quiet=args.quiet)
    try:
        with sync_api.sync_playwright() as pw:
            browser = _report.launch(pw)
            audit(browser, url, rep, args, views)
            browser.close()
    finally:
        if server:
            server.shutdown()
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
