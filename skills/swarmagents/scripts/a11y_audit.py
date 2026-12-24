#!/usr/bin/env python3
"""Audit a built website for keyboard, naming and contrast problems.

Opens each page in Chromium (crawling same-origin links up to --max-pages) and
checks three groups of rules. Everything is computed in the page itself; no
axe-core or other third-party code is used.

Keyboard (backlog idea 7), found by really pressing Tab from the top of the page:
  keyboard-unreachable   fail  a visible control never receives focus
  not-keyboard-operable  fail  a clickable <div>/<span> with no tabindex or role
  keyboard-trap          fail  Tab cycles in a small subset and never leaves it
  focus-not-visible      warn  a control looks the same focused and unfocused
  positive-tabindex      warn  tabindex above 0 forces a fragile tab order
Names and structure (idea 8):
  image-no-alt, control-no-name, input-no-label, missing-lang   fail
  heading-skip, no-h1, multiple-h1, no-main-landmark, duplicate-id   warn
Contrast (idea 9):
  low-contrast           fail  text below WCAG AA (4.5:1, or 3:1 for large text);
                         skip  when the background is an image, a gradient, or
                               cannot be resolved (never a guess)

Frames: Tab moving into an <iframe> counts as progress, not a trap. Each page with frames gets one
`frames-not-audited` skip. Scrollable regions (such as long <pre> blocks) that Chromium makes
focusable count as ordinary Tab stops.

Not covered: shadow DOM and the contents of iframes, text drawn over an unrelated positioned
element, opacity/filter/blend effects (reported as skip), SVG or canvas text,
input values and placeholders, focus order that is merely illogical, ARIA
validity, screen-reader behaviour. A clean run is not a full WCAG audit.

Output: a live line per finding, <out>/index.html with cropped screenshots of
failures, and <out>/results.json (check-results v1).

Requires Playwright:
    pip install playwright && python3 -m playwright install chromium

Usage:
    python3 scripts/a11y_audit.py <url | dir | file.html> [--max-pages N]
    python3 scripts/a11y_audit.py http://localhost:8000 --max-pages 10
    python3 scripts/a11y_audit.py dist/ --strict          # QA gate: exit 1 on failures
"""
import argparse
import sys
from pathlib import Path
from urllib.parse import urldefrag, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

IDEAS = {"keyboard-unreachable": 7, "not-keyboard-operable": 7, "keyboard-trap": 7,
         "focus-not-visible": 7, "positive-tabindex": 7,
         "image-no-alt": 8, "control-no-name": 8, "input-no-label": 8, "missing-lang": 8,
         "heading-skip": 8, "no-h1": 8, "multiple-h1": 8, "no-main-landmark": 8, "duplicate-id": 8,
         "low-contrast": 9, "frames-not-audited": 7}
SKIP_EXTENSIONS = {".pdf", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
                   ".css", ".js", ".json", ".xml", ".txt", ".mp4", ".mp3", ".woff", ".woff2"}
MAX_SHOTS = 40

# Shared by the page scripts: a stable selector, visibility, accessible-name text.
JS_HELPERS = r"""
  const uniqueId = el => el.id && document.querySelectorAll('#' + CSS.escape(el.id)).length === 1;
  function cssPath(el) {
    if (el === document.documentElement) return 'html';
    const parts = [];
    while (el && el.nodeType === 1 && el !== document.documentElement) {
      if (uniqueId(el)) { parts.unshift('#' + CSS.escape(el.id)); break; }
      let part = el.tagName.toLowerCase();
      const parent = el.parentElement;
      if (parent) {
        const same = [...parent.children].filter(c => c.tagName === el.tagName);
        if (same.length > 1) part += ':nth-of-type(' + (same.indexOf(el) + 1) + ')';
      }
      parts.unshift(part);
      el = parent;
    }
    return parts.join(' > ');
  }
  function shown(el) {
    const r = el.getBoundingClientRect();
    if (r.width <= 0 || r.height <= 0) return false;
    return el.checkVisibility
      ? el.checkVisibility({opacityProperty: true, visibilityProperty: true,
                            checkOpacity: true, checkVisibilityCSS: true})
      : getComputedStyle(el).visibility !== 'hidden';
  }
  const CONTROL = 'a[href], button, input:not([type=hidden]), select, textarea, [role=button], ' +
    '[role=link], [role=tab], [role=menuitem], [role=checkbox], [role=switch], [onclick]';
  const WORDS = s => (s || '').replace(/\s+/g, ' ').trim();
  function textOf(node) {
    if (node.nodeType === 3) return node.nodeValue;
    if (node.nodeType !== 1) return '';
    const tag = node.tagName.toLowerCase();
    if (['script', 'style', 'template'].includes(tag) || node.getAttribute('aria-hidden') === 'true'
        || getComputedStyle(node).display === 'none') return '';
    if (WORDS(node.getAttribute('aria-label'))) return node.getAttribute('aria-label');
    if (tag === 'img') return node.getAttribute('alt') || '';
    if (tag === 'svg') { const t = node.querySelector(':scope > title'); return t ? t.textContent : ''; }
    if (tag === 'input' && ['button', 'submit', 'reset'].includes(node.type)) return node.value || '';
    return [...node.childNodes].map(textOf).join(' ');
  }
  function accessibleName(el) {
    const by = (el.getAttribute('aria-labelledby') || '').split(/\s+/)
      .map(id => document.getElementById(id)).filter(Boolean).map(textOf).join(' ');
    if (WORDS(by)) return WORDS(by);
    if (WORDS(el.getAttribute('aria-label'))) return WORDS(el.getAttribute('aria-label'));
    const tag = el.tagName.toLowerCase(), type = (el.getAttribute('type') || '').toLowerCase();
    let own = '';
    if (tag === 'input' && ['button', 'submit', 'reset'].includes(type))
      own = el.value || (type === 'submit' ? 'Submit' : type === 'reset' ? 'Reset' : '');
    else if (tag === 'input' && type === 'image') own = el.getAttribute('alt') || el.value || '';
    else own = [...el.childNodes].map(textOf).join(' ');
    return WORDS(own) || WORDS(el.getAttribute('title'));
  }
"""

# Static rules: names, structure, contrast. Returns {findings, skips}.
STATIC_JS = "() => {" + JS_HELPERS + r"""
  const findings = [], skips = [];
  const add = (check, status, message, el, evidence) => findings.push({
    check, status, message, selector: el ? cssPath(el) : 'html', evidence: evidence || ''});

  for (const img of document.querySelectorAll('img:not([alt])')) {
    if (!shown(img) || ['presentation', 'none'].includes(img.getAttribute('role'))) continue;
    if (WORDS(img.getAttribute('aria-label')) || img.getAttribute('aria-labelledby')) continue;
    add('image-no-alt', 'fail', 'This image has no alt attribute, so a screen reader reads out its file name. ' +
      'Describe it with alt="...", or use alt="" if it is purely decorative.', img, img.getAttribute('src'));
  }
  const NAMED = 'a[href], button, [role=button], [role=link], input[type=button], input[type=submit], ' +
    'input[type=reset], input[type=image]';
  for (const el of document.querySelectorAll(NAMED)) {
    if (!shown(el) || accessibleName(el)) continue;
    add('control-no-name', 'fail', 'This ' + (el.tagName.toLowerCase() === 'a' ? 'link' : 'button') +
      ' has no accessible name, so a screen reader announces only "button" or "link". ' +
      'Add visible text, an aria-label, or alt text on its icon.', el, el.outerHTML);
  }
  const FIELDS = 'input:not([type=hidden]):not([type=button]):not([type=submit]):not([type=reset]):' +
    'not([type=image]), select, textarea';
  for (const el of document.querySelectorAll(FIELDS)) {
    if (!shown(el)) continue;
    const fromLabel = [...(el.labels || [])].some(l => WORDS(l.textContent));
    if (fromLabel || accessibleName(el)) continue;
    add('input-no-label', 'fail', 'This form field has no label. A placeholder disappears as soon as ' +
      'someone types, so add a <label>, aria-label or aria-labelledby.', el, el.outerHTML);
  }
  const lang = (document.documentElement.getAttribute('lang') || '').trim();
  if (!lang) add('missing-lang', 'fail', 'The <html> tag has no lang attribute, so screen readers ' +
    'cannot pick the right pronunciation. Add lang="en" (or your language).', document.documentElement, '');

  const heads = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6')].filter(shown);
  const h1s = heads.filter(h => h.tagName === 'H1');
  if (!h1s.length) add('no-h1', 'warn', 'The page has no <h1> heading naming what it is about.', null, '');
  if (h1s.length > 1) add('multiple-h1', 'warn', 'The page has ' + h1s.length +
    ' <h1> headings; most pages should have exactly one.', h1s[1], h1s.map(h => WORDS(h.textContent)).join(' | '));
  let prev = 0;
  for (const h of heads) {
    const level = +h.tagName[1];
    if (prev && level > prev + 1) add('heading-skip', 'warn', 'This <h' + level + '> follows an <h' + prev +
      '>, skipping a level. Headings should step down one level at a time.', h, WORDS(h.textContent).slice(0, 60));
    prev = level;
  }
  if (!document.querySelector('main, [role=main]')) add('no-main-landmark', 'warn',
    'The page has no <main> landmark, so keyboard and screen-reader users cannot jump to the content.', null, '');
  const ids = {};
  for (const el of document.querySelectorAll('[id]')) if (el.id) (ids[el.id] = ids[el.id] || []).push(el);
  for (const [id, els] of Object.entries(ids)) if (els.length > 1)
    add('duplicate-id', 'warn', 'The id "' + id + '" is used ' + els.length +
      ' times; ids must be unique or labels and links point at the wrong element.', els[1], 'id="' + id + '"');

  // ---- contrast ----
  const parseColor = s => {
    const m = /^rgba?\(([^)]+)\)$/.exec(s || '');
    if (!m) return null;
    const p = m[1].split(/[\s,\/]+/).filter(Boolean).map(Number);
    if (p.length < 3 || p.some(isNaN)) return null;
    return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
  };
  const over = (f, b) => [0, 1, 2].map(i => f[i] * f[3] + b[i] * (1 - f[3])).concat([1]);
  const lum = c => { const [r, g, b] = c.slice(0, 3).map(v => {
    v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  function background(el) {   // returns {color} or {why}
    const layers = []; let opaque = false;
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n);
      if (parseFloat(cs.opacity) < 1) return {why: 'an element or ancestor has opacity below 1'};
      if (cs.filter !== 'none' || cs.mixBlendMode !== 'normal' || cs.backdropFilter !== 'none')
        return {why: 'a filter or blend mode changes the colors'};
      if (opaque) continue;
      if (cs.backgroundImage !== 'none') return {why: 'the background is an image or gradient'};
      const c = parseColor(cs.backgroundColor);
      if (!c) return {why: 'the background color format is not supported'};
      if (c[3] > 0) layers.push(c);
      if (c[3] >= 1) opaque = true;
    }
    let base = [255, 255, 255, 1];   // the browser's default canvas
    for (const c of layers.reverse()) base = over(c, base);
    return {color: base};
  }
  const parents = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n && parents.size < 4000; n = walker.nextNode())
    if (n.nodeValue.trim() && n.parentElement) parents.add(n.parentElement);
  const reported = new Set();
  for (const el of parents) {
    if (el.closest('script,style,noscript,template,:disabled') || !shown(el)) continue;
    const cs = getComputedStyle(el), size = parseFloat(cs.fontSize);
    if (!(size > 0)) continue;
    const sel = cssPath(el);
    const skip = why => skips.push({selector: sel, why});
    const fg = parseColor(cs.webkitTextFillColor) || parseColor(cs.color);
    if (!fg) { skip('the text color format is not supported'); continue; }
    if (fg[3] === 0) { skip('the text is transparent'); continue; }
    const bg = background(el);
    if (bg.why) { skip(bg.why); continue; }
    const text = over(fg, bg.color);
    const [a, b] = [lum(text), lum(bg.color)];
    const ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    const large = size >= 24 || (size >= 18.66 && parseInt(cs.fontWeight, 10) >= 700);
    const need = large ? 3 : 4.5;
    if (ratio >= need || reported.has(sel)) continue;
    reported.add(sel);
    const hex = c => '#' + c.slice(0, 3).map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
    add('low-contrast', 'fail', 'This ' + (large ? 'large ' : '') + 'text has a contrast ratio of ' +
      ratio.toFixed(2) + ':1; it needs at least ' + need + ':1. Darken the text or lighten the background.',
      el, hex(text) + ' on ' + hex(bg.color) + ' - "' + WORDS(el.textContent).slice(0, 50) + '"');
  }
  return {findings, skips};
}
"""

# Prepares the keyboard test: lists every focusable or clickable element with its unfocused look.
INIT_JS = "() => {" + JS_HELPERS + r"""
  const LOOK = el => { const s = getComputedStyle(el);
    return [s.outlineStyle, s.outlineWidth, s.outlineColor, s.boxShadow, s.backgroundColor,
      s.borderTopColor, s.borderRightColor, s.borderBottomColor, s.borderLeftColor,
      s.borderTopWidth, s.borderRightWidth, s.borderBottomWidth, s.borderLeftWidth,
      s.borderTopStyle, s.borderBottomStyle].join('|'); };
  const NATIVE = /^(a|button|input|select|textarea|summary|label|option|area)$/;
  const ROLES = /^(button|link|tab|menuitem|checkbox|switch|option|radio|menuitemcheckbox|menuitemradio|combobox|textbox|slider|spinbutton|searchbox)$/;
  const INNER = 'a[href], button, input:not([type=hidden]), select, textarea, [tabindex]';
  const notOperable = new Map();
  const body = document.body ? [...document.body.getElementsByTagName('*')].slice(0, 6000) : [];
  for (const el of body) {
    const tag = el.tagName.toLowerCase();
    if (NATIVE.test(tag) || ROLES.test(el.getAttribute('role') || '') || el.hasAttribute('tabindex')) continue;
    const pointer = getComputedStyle(el).cursor === 'pointer' && el.parentElement &&
      getComputedStyle(el.parentElement).cursor !== 'pointer';
    if (!(el.hasAttribute('onclick') || pointer) || !shown(el)) continue;
    if (el.closest('a[href], button, label, [role=button], [role=link], [tabindex]') || el.querySelector(INNER)) continue;
    notOperable.set(el, el.hasAttribute('onclick') ? 'has an onclick handler' : 'shows a pointer cursor');
  }
  const els = [...document.querySelectorAll(CONTROL + ', [tabindex], summary, [contenteditable]')];
  window.__a11y = {els, look: LOOK};
  const meta = els.map(el => {
    const tag = el.tagName.toLowerCase();
    const bare = el.hasAttribute('onclick') && !NATIVE.test(tag) && !el.getAttribute('role') &&
      !el.hasAttribute('tabindex');   // clickable wrapper around a real control: that control is the path
    const control = el.matches(CONTROL) && !(bare && !notOperable.has(el));
    const disabled = !!(el.disabled || el.matches(':disabled') || el.getAttribute('aria-disabled') === 'true');
    const ti = el.getAttribute('tabindex');
    const radio = el.type === 'radio' && el.name;
    return {selector: cssPath(el), control, disabled, shown: shown(el),
      tabbable: shown(el) && !disabled && el.tabIndex >= 0 && !notOperable.has(el),
      notOperable: notOperable.has(el), tabindex: ti,
      positive: ti !== null && parseInt(ti, 10) > 0,
      group: radio ? 'radio:' + (el.form ? cssPath(el.form) : '') + ':' + el.name : null,
      look: LOOK(el)};
  });
  return {meta, notOperable: [...notOperable].map(([el, why]) => ({selector: cssPath(el), why}))};
}
"""

STATE_JS = "() => {" + JS_HELPERS + r"""
  const el = document.activeElement, a = window.__a11y;
  if (!el || el === document.body || el === document.documentElement) return {body: true};
  const idx = a.els.indexOf(el);
  return {body: false, idx, selector: cssPath(el), look: a.look(el), frame: /^i?frame$/i.test(el.tagName)};
}
"""


STOPS_JS = """() => [...document.querySelectorAll('*')].filter(e => e.tabIndex >= 0 ||
  (/auto|scroll/.test(getComputedStyle(e).overflow + getComputedStyle(e).overflowX) &&
   (e.scrollHeight > e.clientHeight || e.scrollWidth > e.clientWidth))).length"""


def finding(check, status, message, selector="html", evidence=""):
    return {"check": check, "status": status, "message": message,
            "selector": selector, "evidence": evidence}


def keyboard_findings(page):
    """Press Tab through the page and derive the keyboard rules."""
    init = page.evaluate(INIT_JS)
    meta, out = init["meta"], []
    for item in init["notOperable"]:
        out.append(finding(
            "not-keyboard-operable", "fail",
            f"This element {item['why']} but is not a button or link and has no tabindex or role, "
            "so a keyboard user cannot use it. Use a <button>, or add role, tabindex=\"0\" and a key handler.",
            item["selector"]))
    for m in meta:
        if m["positive"]:
            out.append(finding(
                "positive-tabindex", "warn",
                f"tabindex=\"{m['tabindex']}\" forces a custom tab order that is easy to break. "
                "Use tabindex=\"0\" and put elements in the right order in the HTML.", m["selector"]))

    page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); window.scrollTo(0, 0); }")
    expected = [i for i, m in enumerate(meta) if m["tabbable"]]
    seen, order, looks, end, repeated = set(), [], {}, None, None
    stops = page.evaluate(STOPS_JS)  # every element Tab can land on, scrollable regions included
    presses, frame_presses, in_frame = 0, 0, None
    while presses < len(expected) + stops + 3:
        page.keyboard.press("Tab")
        state = page.evaluate(STATE_JS)
        if not state["body"] and state["frame"] and state["selector"] == in_frame and frame_presses < 200:
            frame_presses += 1  # Tab is moving inside the frame: progress, not a repeat
            continue
        presses += 1
        in_frame = state["selector"] if not state["body"] and state["frame"] else None
        if state["body"]:
            end = "wrap"
            break
        key = state["idx"] if state["idx"] >= 0 else "x:" + state["selector"]
        if key in seen:
            end, repeated = "repeat", key
            break
        seen.add(key)
        order.append(key)
        if isinstance(key, int):
            looks[key] = state["look"]
    groups = {meta[k]["group"] for k in seen if isinstance(k, int) and meta[k]["group"]}

    def reached(i):
        return i in seen or (meta[i]["group"] in groups and meta[i]["group"] is not None)

    trap = end == "repeat" and (repeated != order[0] or not all(reached(i) for i in expected))
    if trap:
        where = meta[repeated]["selector"] if isinstance(repeated, int) else repeated[2:]
        out.append(finding(
            "keyboard-trap", "fail",
            f"Pressing Tab cycles through only {len(order)} element(s) and never reaches the rest of the page. "
            "Keyboard users get stuck here; let Tab move on (and Escape close any dialog).", where))
    for i, m in enumerate(meta):
        if not (m["control"] and m["shown"]) or m["disabled"] or m["notOperable"] or reached(i):
            continue
        if trap and m["tabbable"]:
            continue  # unreached because of the trap, reported once above
        why = ("it has tabindex=\"-1\"" if m["tabindex"] is not None and int(m["tabindex"]) < 0
               else "it is not focusable")
        out.append(finding(
            "keyboard-unreachable", "fail",
            f"Pressing Tab never reaches this control because {why}. "
            "Make it a native button/link, or give it tabindex=\"0\".", m["selector"]))
    for i in sorted(k for k in looks if meta[k]["control"]):
        if looks[i] == meta[i]["look"]:
            out.append(finding(
                "focus-not-visible", "warn",
                "This control looks identical when focused, so keyboard users cannot see where they are. "
                "Add a visible :focus-visible outline or box-shadow.", meta[i]["selector"]))
    page.evaluate("() => { if (document.activeElement) document.activeElement.blur(); }")
    frames = page.evaluate("() => {" + JS_HELPERS + " return [...document.querySelectorAll('iframe,frame')].map(cssPath); }")
    if frames:
        out.append(finding(
            "frames-not-audited", "skip",
            f"This page has {len(frames)} frame(s); what is inside them was not audited. Check them by hand.",
            frames[0]))
    return out


def same_origin_links(page, origin, seen):
    hrefs = page.evaluate("() => [...document.querySelectorAll('a[href]')].map(a => a.href)")
    found = []
    for href in hrefs:
        url, _ = urldefrag(href)
        parts = urlparse(url)
        if (parts.scheme in ("http", "https") and f"{parts.scheme}://{parts.netloc}" == origin
                and Path(parts.path).suffix.lower() not in SKIP_EXTENSIONS
                and url not in seen and url not in found):
            found.append(url)
    return found


def audit_page(page, rep, out_dir, url, number):
    """Run every rule on the loaded page and add the findings to the report."""
    static = page.evaluate(STATIC_JS)
    items = static["findings"] + keyboard_findings(page)
    path = urlparse(url).path or "/"
    page.set_default_timeout(5000)
    shots = 0
    for item in items:
        shot = None
        if item["status"] == "fail" and shots < MAX_SHOTS:
            shot = _report.screenshot(page, out_dir, f"p{number}-{shots + 1}-{item['check']}", item["selector"])
            shots += 1
        evidence = f"[{path}] {item['evidence']}".strip()
        rep.add(item["check"], item["status"], item["message"], item["selector"], evidence,
                idea=IDEAS[item["check"]], shot=shot)
    reasons = {}
    for s in static["skips"]:
        reasons.setdefault(s["why"], []).append(s["selector"])
    for why, selectors in reasons.items():
        rep.add("low-contrast", "skip",
                f"Could not check contrast for {len(selectors)} text element(s) because {why}. "
                "Check them by eye.", selectors[0], f"[{path}] {len(selectors)} element(s)", idea=9)
    got = {i["check"] for i in items}
    for check, idea in IDEAS.items():
        if check not in got and check != "frames-not-audited" and not (check == "low-contrast" and reasons):
            rep.add(check, "pass", f"No problem found on {path}.", "", "", idea=idea)


def main():
    ap = argparse.ArgumentParser(description="Audit pages for keyboard, naming and contrast problems.")
    ap.add_argument("target", help="URL, directory, or .html file")
    ap.add_argument("--max-pages", type=int, default=5, help="same-origin pages to audit (default: 5)")
    _report.base_args(ap, "a11y-audit-report")
    args = ap.parse_args()
    if args.max_pages < 1:
        _report.cannot_run("--max-pages must be at least 1")

    sync_api = _report.require_playwright()
    server, start = _report.serve_path(args.target)
    rep = _report.Report("a11y_audit", args.target, quiet=args.quiet)
    try:
        with sync_api.sync_playwright() as pw:
            browser = _report.launch(pw)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            parts = urlparse(start)
            origin = f"{parts.scheme}://{parts.netloc}"
            queue, seen, number = [start], {start}, 0
            while queue and number < args.max_pages:
                url = queue.pop(0)
                number += 1
                try:
                    page.goto(url, wait_until="load", timeout=30000)
                    page.wait_for_timeout(200)
                except sync_api.Error as err:
                    if number == 1:
                        _report.cannot_run(f"could not open {url}: {str(err).splitlines()[0]}")
                    rep.add("page-load", "skip", f"Could not load {url}: {str(err).splitlines()[0]}", url)
                    continue
                audit_page(page, rep, args.out, url, number)
                for link in same_origin_links(page, origin, seen):
                    seen.add(link)
                    queue.append(link)
            browser.close()
    finally:
        if server:
            server.shutdown()
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
