#!/usr/bin/env python3
"""Click every control on a built website and report the ones that do not work.

Opens the site in a real browser, finds every button, link, tab, menu item,
checkbox, select and clickable element, clicks each one from a fresh page, and
records what happened: navigation, DOM change, network request, dialog, new
tab, download, scroll, or storage change. A control that produces none of
these is reported DEAD. A click that throws a JavaScript error, gets an HTTP
4xx/5xx or a failed request is reported ERROR. Links that land on a 404 are
BROKEN. Controls another element covers are BLOCKED.

Each page is also scanned for leftover JUNK: placeholder copy (Lorem ipsum,
TODO), values that failed to render (undefined, NaN, [object Object]), raw
template syntax ({{ name }}), starter-kit boilerplate, default titles such as
"React App", broken or placeholder images, example.com links, and empty
headings or sections. A click that puts junk on screen ("Hello, undefined")
is reported JUNK too.

It also follows what a click reveals (menus, modals, rows that an "Add" button
creates) and tests those controls too, and crawls same-origin pages.

Output: a live line per control in the terminal, plus <out>/index.html (a
visual report with a highlighted screenshot of every control) and
<out>/results.json for agents and CI.

Requires Playwright (the one non-stdlib dependency in this repo; ships inside the skill so
the QA owner has it in any project):
    pip install playwright && python3 -m playwright install chromium

Usage:
    python3 scripts/click_audit.py <url | dir | file.html> [options]
    python3 scripts/click_audit.py http://localhost:8000 --headed      # watch it click
    python3 scripts/click_audit.py dist/ --strict                      # QA gate: exit 1 on failures

Extra checks, all off by default:
    --browser chromium,webkit,firefox   run the whole audit in each engine (default chromium)
    --check-reload                      reload after a save-like click; a change that is gone is UNSAVED
    --network offline                   click with the network off; a failed request that shows nothing is SILENT
    --network slow                      delay every non-page request 2s; a click that gives no feedback within
                                        500 ms gets a warning (the verdict is unchanged)
Not covered: layout, keyboard use, or what a save did on the server (reload only proves the page remembers it).

What is blocked. Every browser context this check opens (so every page, popup and new tab, in every
engine and network mode) refuses, and records by host only:
  - a request to another origin that is not GET or HEAD;
  - a request to another origin whose URL or body contains a value the check typed (values of 6
    or more characters, matched raw, percent-decoded and with + for a space);
  - a document load in the main frame of another origin after the context's first load;
  - a WebSocket to another origin (refused before the handshake);
  - a request to this origin that carries a body (or a typed value) when any answer in its redirect chain
    points to another origin. The check makes such requests itself and follows redirects that would
    re-send the body, so the browser never re-sends it elsewhere; the page may then keep the address it
    submitted to (always in WebKit, which stalls on redirects answered from a route).
Ordinary cross-origin GETs that carry none of the typed values (images, fonts, scripts, styles) still load.
A submit control (a button or input of type submit or image, or a button with no type, inside a form)
whose form posts to another origin (its `formaction` first, else the form's `action`) is not clicked: it
is reported once as `click-offsite-form` (skip), naming only that site's host. A click that made the
guard refuse a request is reported as `click-request-blocked` (skip), not as dead, broken or error,
because our own block would otherwise look like a defect. Links to other sites are never clicked or
followed: an external link is only requested from the audit's own process with a plain GET (or left
alone with --no-external).
What is not guaranteed. This is a browser-side guard. Data sent to the audited site's own server and
forwarded by that server cannot be seen from here. A service worker's own requests, requests made after
the check has closed a page, and an engine's own traffic (updates, safe-browsing) are not routed. A
redirect that turns into a GET without a body, or a GET redirect on a request carrying no typed value,
is left to the browser, and so is a typed value that the page encodes or hashes before putting it in a
GET to another origin. Typed values shorter than 6 characters are not matched. So the guarantee is
"the audit does not itself send what it typed to another origin by the routes above", not "nothing can
reach another origin".

Point it at a local or staging build, never production: it really clicks
everything (delete buttons included) and fills empty inputs with test values.
"""
import argparse
import functools
import html
import http.server
import json
import re
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urldefrag, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402  (shared check-results v1 constants)

try:
    from playwright.sync_api import Error as PWError
    from playwright.sync_api import TimeoutError as PWTimeout
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover - exercised only without playwright
    # Keep --help working without Playwright; main() refuses to run instead.
    PWError = PWTimeout = Exception
    sync_playwright = None

QUIET = False


def detail(*args, **kwargs):
    """Per-page and per-control progress lines; --quiet keeps only the summary."""
    if not QUIET:
        print(*args, **kwargs)


FAILING = ("dead", "error", "broken", "blocked", "junk", "unsaved", "silent")
BROWSERS = ("chromium", "webkit", "firefox")
SAVE_RE = re.compile(r"\b(add|save|create|submit|update|delete|remove|apply|post|send)\b", re.I)
NOT_SAVE_ROLES = ("tab", "menuitem", "checkbox", "switch", "option", "radio")
NETWORK_ERR = re.compile(r"Failed to fetch|NetworkError|Load failed|ERR_INTERNET_DISCONNECTED|offline", re.I)
SLOW_DELAY_MS, FEEDBACK_MS = 2000, 500
DEFAULT_SKIP = (r"\b(log ?out|sign ?out|unsubscribe|delete (my )?account|"
                r"pay now|place order|buy now|purchase)\b")
OVERLAY_ATTR = "data-click-audit"

# Shared by the page scripts below: a stable selector for an element, and visibility.
JS_HELPERS = r"""
  const uniqueId = el => el.id && document.querySelectorAll('#' + CSS.escape(el.id)).length === 1;
  function cssPath(el) {
    if (uniqueId(el)) return '#' + CSS.escape(el.id);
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
  function visible(el) {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'
      && parseFloat(s.opacity || '1') > 0;
  }
"""

# Finds candidate controls. Returns one record per outermost clickable element.
DISCOVER_JS = "(attr) => {" + JS_HELPERS + r"""
  const SEL = ['a[href]', 'button', 'input[type=button]', 'input[type=submit]',
    'input[type=reset]', 'input[type=image]', 'input[type=checkbox]', 'input[type=radio]',
    'select', 'summary', '[role=button]', '[role=link]', '[role=tab]', '[role=menuitem]',
    '[role=checkbox]', '[role=switch]', '[role=option]', '[onclick]'].join(',');
  const isOverlay = el => el.closest && el.closest('[' + attr + ']');
  function label(el) {
    const lab = el.labels && el.labels[0] ? el.labels[0].innerText.trim() : '';
    const t = el.getAttribute('aria-label') || (el.innerText || '').trim() || lab || el.value
      || el.title || (el.querySelector('img') || {}).alt || el.getAttribute('name')
      || el.getAttribute('href') || el.tagName.toLowerCase();
    return String(t).replace(/\s+/g, ' ').slice(0, 70);
  }
  function actionOf(el) {
    try {
      return new URL(el.getAttribute('formaction') || el.form.getAttribute('action') || '', document.baseURI).href;
    } catch (e) { return ''; }
  }
  const found = new Set(document.querySelectorAll(SEL));
  // Elements wired up with addEventListener are invisible to selectors; a
  // pointer cursor is the best public signal that something is meant to be clicked.
  const all = document.body ? document.body.getElementsByTagName('*') : [];
  for (let i = 0; i < all.length && i < 6000; i++) {
    const el = all[i];
    if (found.has(el) || getComputedStyle(el).cursor !== 'pointer') continue;
    const p = el.parentElement;
    if (p && getComputedStyle(p).cursor === 'pointer') continue;
    found.add(el);
  }
  const out = [];
  for (const el of found) {
    if (isOverlay(el)) continue;
    // keep the outermost control: an icon inside a button is the button
    let a = el.parentElement, nested = false;
    while (a) { if (found.has(a)) { nested = true; break; } a = a.parentElement; }
    if (nested) continue;
    const tag = el.tagName.toLowerCase();
    out.push({
      selector: cssPath(el), label: label(el), tag,
      type: (el.getAttribute('type') || '').toLowerCase(),
      role: el.getAttribute('role') || '',
      href: tag === 'a' ? el.getAttribute('href') : null,
      abs_href: tag === 'a' ? el.href : null,
      target: el.getAttribute('target') || '',
      visible: visible(el),
      disabled: !!(el.disabled || el.getAttribute('aria-disabled') === 'true'),
      // where a click would submit a form: the control's formaction first, else its form's action
      submit_action: el.form && ((tag === 'button' && !['button', 'reset'].includes(el.type)) ||
        (tag === 'input' && ['submit', 'image'].includes(el.type)))
        ? actionOf(el) : '',
    });
  }
  return out;
}
"""

# Finds what builders leave behind: placeholder copy, values that failed to
# render (undefined, NaN, [object Object]), raw template syntax, starter-kit
# boilerplate, default titles, broken or placeholder images, and empty blocks.
# Code samples (<code>, <pre>) and hidden elements are ignored.
JUNK_JS = "(attr) => {" + JS_HELPERS + r"""
  const out = [], seen = new Set();
  const add = (kind, el, snippet) => {
    const key = kind + '|' + snippet;
    if (seen.has(key) || out.length >= 60) return;
    seen.add(key);
    out.push({kind, selector: el ? cssPath(el) : '', snippet: String(snippet).replace(/\s+/g, ' ').slice(0, 90)});
  };
  const shown = el => el.checkVisibility
    ? el.checkVisibility({opacityProperty: true, visibilityProperty: true,
                         checkOpacity: true, checkVisibilityCSS: true})
    : visible(el);
  const ignored = el => el.closest('script,style,noscript,template,code,pre,kbd,samp,textarea,' +
                                   '[aria-hidden=true],[' + attr + ']');
  const around = (text, m) => text.slice(Math.max(0, m.index - 30), m.index + m[0].length + 30).trim();
  const TEXT_RULES = [
    ['placeholder text', /lorem ipsum|dolor sit amet|consectetur adipiscing|placeholder text|sample text|your (text|title|content|tagline|headline|description|company name|name) (goes )?here|insert [\w ]{1,30} here/i],
    ['placeholder text', /\b(TODO|FIXME|TBD)\b/],
    ['broken value', /\[object Object\]|\bNaN\b|Invalid Date/],
    ['broken value', /(^|[$€£¥₹:=,]\s*)(undefined|null)(?=$|[\s.,;:!?)%])/],
    ['template leftover', /\{\{[^}]{1,60}\}\}|\$\{[^}]{1,60}\}|\{%[^%]{1,60}%\}|<%=?[^%]{1,60}%>/],
    ['garbled text', /\uFFFD/],
  ];
  if (!document.body) return out;
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    const el = node.parentElement, text = node.nodeValue;
    if (!el || !text.trim() || ignored(el) || !shown(el)) continue;
    for (const [kind, rx] of TEXT_RULES) {
      const m = rx.exec(text);
      if (m) add(kind, el, around(text, m));
    }
  }
  const body = document.body.innerText || '';
  const boiler = /Edit src\/App\.\w+|Get started by editing|Learn React|Click on the Vite and \w+ logos|Welcome to nginx|Congratulations! Your app is running/.exec(body);
  if (boiler) add('starter boilerplate', null, boiler[0]);
  const title = document.title.trim();
  if (!title || /^(Document|React App|Vite App|Vite \+ [\w ]+( \+ TS)?|Create Next App|Untitled( Document)?|Index|My App|App)$/i.test(title))
    add('default page title', null, title ? `<title>${title}</title>` : 'page has no <title>');
  for (const img of document.images) {
    if (ignored(img) || !shown(img)) continue;
    const src = img.currentSrc || img.getAttribute('src') || '';
    if (!src) add('broken image', img, 'image has no src');
    else if (img.complete && img.naturalWidth === 0) add('broken image', img, src);
    else if (/placeholder|placehold\.(co|it)|dummyimage\.com|picsum\.photos|lorempixel|fakeimg/i.test(src))
      add('placeholder image', img, src);
  }
  for (const a of document.querySelectorAll('a[href*="example.com"], a[href*="example.org"]'))
    if (!ignored(a) && shown(a)) add('placeholder link', a, a.getAttribute('href'));
  const MEDIA = 'img,svg,canvas,video,iframe,picture,object,embed,input,select,textarea,button';
  for (const el of document.querySelectorAll('h1,h2,h3,h4,h5,h6'))
    if (!ignored(el) && getComputedStyle(el).display !== 'none' && !el.innerText.trim() && !el.querySelector(MEDIA))
      add('empty heading', el, '<' + el.tagName.toLowerCase() + '> with no text');
  for (const el of document.querySelectorAll('section,article,main,aside,figure,table,ul,ol,dl,li')) {
    if (ignored(el) || !visible(el) || el.innerText.trim() || el.querySelector(MEDIA)) continue;
    const r = el.getBoundingClientRect();
    if (r.height >= 24 && r.width >= 24)
      add('empty section', el, '<' + el.tagName.toLowerCase() + '> shows as blank space');
  }
  return out;
}
"""

ARM_JS = r"""
(attr) => {
  const st = {mut: 0, added: 0, removed: 0, attrs: 0, text: 0,
              scroll: [scrollX, scrollY], ls: JSON.stringify(Object.entries(localStorage || {})),
              ss: JSON.stringify(Object.entries(sessionStorage || {}))};
  const ours = n => n && n.nodeType === 1 && n.closest && n.closest('[' + attr + ']');
  st.clickAt = null; st.firstAt = null;
  const stamp = () => { if (st.clickAt === null) st.clickAt = performance.now(); };
  document.addEventListener('click', stamp, true);
  document.addEventListener('change', stamp, true);
  st.obs = new MutationObserver(recs => {
    const before = st.mut;
    for (const r of recs) {
      if (ours(r.target)) continue;
      if (r.type === 'childList') {
        const add = [...r.addedNodes].filter(n => !ours(n)).length;
        const rem = [...r.removedNodes].filter(n => !ours(n)).length;
        if (!add && !rem) continue;
        st.added += add; st.removed += rem;
      } else if (r.type === 'attributes') st.attrs++;
      else st.text++;
      st.mut++;
    }
    if (st.mut > before && st.firstAt === null && st.clickAt !== null) st.firstAt = performance.now();
  });
  st.obs.observe(document, {subtree: true, childList: true, attributes: true, characterData: true});
  window.__clickAudit = st;
}
"""

READ_JS = r"""
() => {
  const st = window.__clickAudit;
  if (!st) return null;
  st.obs.disconnect();
  let ls = '', ss = '';
  try { ls = JSON.stringify(Object.entries(localStorage || {})); } catch (e) {}
  try { ss = JSON.stringify(Object.entries(sessionStorage || {})); } catch (e) {}
  return {mut: st.mut, added: st.added, removed: st.removed, attrs: st.attrs, text: st.text,
          scrolled: st.scroll[0] !== scrollX || st.scroll[1] !== scrollY,
          storage: ls !== st.ls || ss !== st.ss,
          firstMs: st.firstAt !== null ? st.firstAt - st.clickAt : null};
}
"""

HIGHLIGHT_JS = r"""
([sel, text, attr]) => {
  document.querySelectorAll('[' + attr + ']').forEach(n => n.remove());
  const el = document.querySelector(sel);
  if (!el) return false;
  el.scrollIntoView({block: 'center', inline: 'center'});
  const r = el.getBoundingClientRect();
  const box = document.createElement('div');
  box.setAttribute(attr, '');
  box.style.cssText = `position:fixed;left:${r.left - 4}px;top:${r.top - 4}px;width:${r.width + 8}px;` +
    `height:${r.height + 8}px;border:3px solid #ff2d6f;border-radius:6px;z-index:2147483647;` +
    `pointer-events:none;box-shadow:0 0 0 4px rgba(255,45,111,.25)`;
  const tag = document.createElement('div');
  tag.setAttribute(attr, '');
  tag.textContent = text;
  tag.style.cssText = `position:fixed;left:${Math.max(4, r.left - 4)}px;` +
    `top:${r.top > 30 ? r.top - 30 : r.bottom + 8}px;background:#ff2d6f;color:#fff;` +
    `font:600 12px/1 system-ui,sans-serif;padding:6px 8px;border-radius:4px;` +
    `z-index:2147483647;pointer-events:none;white-space:nowrap`;
  document.documentElement.append(box, tag);
  return [r.left, r.top, r.width, r.height, innerWidth, innerHeight];
}
"""

PAGE_TEXT_JS = "() => document.body ? document.body.innerText : ''"
CLEAR_JS = "(attr) => document.querySelectorAll('[' + attr + ']').forEach(n => n.remove())"

FILL_VALUES = {"email": "qa@example.com", "number": "1", "url": "https://example.com",
               "tel": "5551234567", "date": "2026-01-15", "time": "10:30",
               "datetime-local": "2026-01-15T10:30", "month": "2026-01", "week": "2026-W03",
               "password": "Test-pass-123", "search": "test", "color": "#3366ff"}
FILL_DEFAULT = "Test input"
FILLABLE = ("input:not([type]), input[type=text], input[type=email], input[type=number], "
            "input[type=url], input[type=tel], input[type=search], input[type=password], "
            "input[type=date], input[type=time], input[type=datetime-local], textarea")


def serve_path(target):
    """Serve a local directory or file over HTTP so pages behave like a real site."""
    path = Path(target).resolve()
    root, page = (path, "") if path.is_dir() else (path.parent, path.name)
    handler = functools.partial(QuietHandler, directory=str(root))
    server = QuietServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/{page}"


class QuietServer(http.server.ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        pass  # WebKit resets idle connections; that is not worth a traceback


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def is_save_action(ctl):
    """Save-like by label; toggles, menus, tabs, links and selects are never save actions."""
    kind = ctl["role"] or ctl["type"]
    return bool(SAVE_RE.search(ctl["label"])) and ctl["tag"] not in ("a", "select") \
        and kind not in NOT_SAVE_ROLES


def browser_list(text):
    names = [n.strip().lower() for n in text.split(",") if n.strip()]
    bad = [n for n in names if n not in BROWSERS]
    if bad or not names:
        raise argparse.ArgumentTypeError(f"choose from {', '.join(BROWSERS)} (comma list allowed), got {text!r}")
    return list(dict.fromkeys(names))


def same_origin(a, b):
    pa, pb = urlparse(a), urlparse(b)
    return (pa.scheme, pa.netloc) == (pb.scheme, pb.netloc)


def page_key(url):
    """/, /index.html and /#x are the same page."""
    base = re.sub(r"/index\.html?$", "/", urldefrag(url)[0])
    return base.rstrip("/") or url


class Auditor:
    def __init__(self, args):
        self.args = args
        self.skip_re = re.compile(args.skip, re.I) if args.skip else None
        self.results = []
        self.pages = []           # [{url, load_errors, status}]
        self.seen_controls = {}   # (selector, label, href) -> page url, for cross-page dedup
        self.shot_dir = Path(args.out) / "shots"
        self.seen_junk = set()
        self.shot_n = 0
        self.browser_name = None
        self.ran = []             # browsers that actually ran
        self.missing = []         # [{browser, reason}] for engines that could not launch
        self.blocked = []         # hosts the origin guard refused in the current context
        self.guard = None

    # ---------- browser plumbing ----------
    def launch(self, pw, name):
        """Launch one engine, or return None and record why it could not start."""
        opts = {"headless": not self.args.headed,
                "slow_mo": self.args.slow_mo if self.args.slow_mo is not None
                else (250 if self.args.headed else 0)}
        kind = getattr(pw, name)
        try:
            return kind.launch(**opts)
        except PWError as first:
            err = first
        if name == "chromium":
            # Playwright's bundled Chromium is missing; fall back to an installed Chrome.
            try:
                return kind.launch(channel="chrome", **opts)
            except PWError:
                pass
        reason = (f"{name} could not be launched ({str(err).splitlines()[0][:100]}); "
                  f"install it with: python3 -m playwright install {name}")
        self.missing.append({"browser": name, "reason": reason})
        detail(f"\n!! skipping {name}: {reason}", flush=True)
        return None

    def new_context(self):
        kw = {"viewport": {"width": self.args.width, "height": self.args.height},
              "ignore_https_errors": True}
        if self.args.storage_state:
            kw["storage_state"] = self.args.storage_state
        ctx = self.browser.new_context(**kw)
        ctx.set_default_timeout(self.args.timeout)
        self.blocked = []
        self.guard = _report.guard(ctx, self.start, self.blocked, typed=[*FILL_VALUES.values(), FILL_DEFAULT])
        return ctx

    def apply_network(self, ctx):
        """Degrade the network just before a click (never while the page loads)."""
        if self.args.network == "offline":
            ctx.set_offline(True)
            self.guard.offline = True
        elif self.args.network == "slow":
            ctx.route("**/*", self.delay_route)

    @staticmethod
    def delay_route(route):
        try:
            if route.request.resource_type != "document":
                route.request.frame.page.wait_for_timeout(SLOW_DELAY_MS)
            route.fallback()  # on to the origin guard
        except PWError:  # the page closed while the request waited
            pass

    def watch(self, ctx, page):
        """Attach listeners; return the event log they write into."""
        log = {"errors": [], "requests": [], "bad_responses": [], "failed": [],
               "dialogs": [], "popups": [], "downloads": [], "popup_status": [],
               "nav_status": None}

        def on_response(resp):
            try:
                req = resp.request
                if req.is_navigation_request() and req.frame == page.main_frame:
                    log["nav_status"] = resp.status
                elif req.is_navigation_request() and req.frame.parent_frame is None:
                    log["popup_status"].append((resp.url, resp.status))
                if resp.status >= 400 and not urlparse(resp.url).path.endswith("/favicon.ico"):
                    log["bad_responses"].append(f"{resp.status} {req.method} {resp.url}")
            except PWError:
                pass

        def on_failed(req):
            failure = req.failure or ""
            # Chromium says ERR_ABORTED, Firefox NS_BINDING_ABORTED, WebKit "cancelled".
            if not re.search(r"ERR_ABORTED|NS_BINDING_ABORTED|cancelled", failure, re.I):
                log["failed"].append(f"{req.method} {req.url} ({failure})")

        def on_dialog(d):
            log["dialogs"].append(f"{d.type}: {d.message[:80]}")
            try:
                d.accept()
            except PWError:
                pass

        page.on("pageerror", lambda e: log["errors"].append(f"JS error: {str(e)[:200]}"))
        # "Failed to load resource" repeats a response the listener above already logs with its URL.
        page.on("console", lambda m: m.type == "error" and "Failed to load resource" not in m.text
                and log["errors"].append(f"console.error: {m.text[:200]}"))
        page.on("request", lambda r: r.resource_type not in ("image", "font", "stylesheet", "media")
                and log["requests"].append(f"{r.method} {r.url}"))
        page.on("dialog", on_dialog)
        page.on("download", lambda d: log["downloads"].append(d.suggested_filename))
        ctx.on("response", on_response)
        ctx.on("requestfailed", on_failed)
        ctx.on("page", lambda p: p != page and log["popups"].append(p))
        return log

    def open(self, url):
        ctx = self.new_context()
        page = ctx.new_page()
        log = self.watch(ctx, page)
        try:
            page.goto(url, wait_until="load")
        except PWError as e:
            return ctx, page, log, str(e).splitlines()[0]
        self.settle(page, 0)
        return ctx, page, log, None

    def settle(self, page, ms=None):
        page.wait_for_timeout(ms if ms is not None else self.args.wait)
        try:
            page.wait_for_load_state("networkidle", timeout=2500)
        except (PWTimeout, PWError):
            pass

    def fill_inputs(self, page):
        if self.args.no_fill:
            return
        for loc in page.locator(FILLABLE).all():
            try:
                if not loc.is_visible() or not loc.is_editable() or loc.input_value():
                    continue
                kind = (loc.get_attribute("type") or "text").lower()
                value = FILL_VALUES.get(kind, FILL_DEFAULT)
                if kind == "number":
                    value = loc.get_attribute("min") or value
                loc.fill(value, timeout=1500)
            except PWError:
                continue

    def discover(self, page):
        try:
            return page.evaluate(DISCOVER_JS, OVERLAY_ATTR)
        except PWError:
            return []

    def scan_junk(self, page):
        if self.args.no_junk:
            return []
        try:
            return page.evaluate(JUNK_JS, OVERLAY_ATTR)
        except PWError:
            return []

    # ---------- one control ----------
    def replay(self, page, path):
        """Click the controls that reveal a nested control, from a fresh page."""
        for sel in path:
            self.fill_inputs(page)
            page.locator(sel).first.click(timeout=4000)
            self.settle(page, 300)

    def test_control(self, url, ctl, path, n, total):
        res = {"page": url, "label": ctl["label"], "selector": ctl["selector"],
               "kind": ctl["role"] or (ctl["type"] and f"{ctl['tag']}[{ctl['type']}]") or ctl["tag"],
               "href": ctl["href"], "revealed_by": list(path), "status": None,
               "browser": self.browser_name, "effects": [], "problems": [], "warnings": [],
               "shot": None}
        href = (ctl["href"] or "").strip()

        if self.skip_re and self.skip_re.search(ctl["label"]):
            return self.finish(res, "skipped", note="matches --skip pattern (not clicked)")
        if ctl["disabled"]:
            return self.finish(res, "skipped", note="disabled")
        if href.startswith(("mailto:", "tel:", "sms:")):
            return self.finish(res, "skipped", note=f"{href.split(':')[0]} link (not clicked)")
        if ctl["abs_href"] and ctl["abs_href"].startswith("http") and not same_origin(ctl["abs_href"], url):
            return self.check_external(res, ctl["abs_href"])
        if ctl["submit_action"] and ctl["submit_action"].startswith("http") \
                and not same_origin(ctl["submit_action"], url):
            return self.finish(res, "skipped", check="click-offsite-form", note=(
                f"not clicked: it submits a form to another site ({urlparse(ctl['submit_action']).netloc})"))
        if self.args.network == "offline" and href and not href.startswith(("#", "javascript:")):
            return self.finish(res, "skipped", note="link to another page (not followed offline)")

        ctx, page, log, err = self.open(url)
        try:
            if err:
                return self.finish(res, "error", problems=[f"page failed to load: {err}"])
            try:
                self.replay(page, path)
            except PWError as e:
                return self.finish(res, "blocked", problems=[
                    "could not reopen the state that reveals it: " + str(e).splitlines()[0]])
            self.fill_inputs(page)
            loc = page.locator(ctl["selector"]).first
            try:
                if loc.count() == 0:
                    return self.finish(res, "blocked", problems=["control not found on a fresh load"])
            except PWError:
                pass

            badge = f"testing {n}/{total}: {ctl['label'][:40]}"
            try:
                rect = page.evaluate(HIGHLIGHT_JS, [ctl["selector"], badge, OVERLAY_ATTR])
                if self.args.headed:
                    page.wait_for_timeout(self.args.pause)
                if not self.args.no_screens:
                    res["shot"] = self.screenshot(page, rect)
                page.evaluate(CLEAR_JS, OVERLAY_ATTR)
            except PWError:
                pass

            # Reset the log so only what the click causes counts.
            for k in ("errors", "requests", "bad_responses", "failed", "dialogs", "popups",
                      "downloads", "popup_status"):
                log[k].clear()
            self.blocked.clear()
            log["nav_status"] = None
            before_url = page.url
            before_checked = None
            before_junk = {(j["kind"], j["snippet"]) for j in self.scan_junk(page)}
            try:
                if ctl["tag"] == "input" and ctl["type"] in ("checkbox", "radio"):
                    before_checked = loc.is_checked()
                page.evaluate(ARM_JS, OVERLAY_ATTR)
            except PWError:
                pass

            before_text = None
            if self.args.check_reload and is_save_action(ctl):
                try:
                    before_text = page.evaluate(PAGE_TEXT_JS)
                except PWError:
                    pass
            self.apply_network(ctx)
            try:
                if ctl["tag"] == "select":
                    opts = loc.locator("option").all()
                    cur = loc.input_value()
                    pick = next((o.get_attribute("value") or o.inner_text() for o in opts
                                 if (o.get_attribute("value") or o.inner_text()) != cur), None)
                    if pick is None:
                        return self.finish(res, "skipped", note="select has a single option")
                    loc.select_option(pick)
                else:
                    try:
                        loc.click(timeout=self.args.click_timeout)
                    except PWError as first:
                        if "intercepts pointer" in str(first):
                            raise
                        # Skip links and similar controls only appear once they get
                        # keyboard focus, which is how a real user reaches them.
                        loc.focus(timeout=1000)
                        loc.click(timeout=self.args.click_timeout)
            except PWError as e:
                msg = str(e).splitlines()[0]
                detail = next((ln.strip() for ln in str(e).splitlines() if "intercepts pointer" in ln), "")
                if detail:
                    msg = "covered by another element: " + detail.split(" from ")[0][:160]
                elif "not visible" in str(e) or "outside of the viewport" in str(e):
                    msg = "not visible / off-screen, cannot be clicked"
                return self.finish(res, "blocked", problems=[msg])

            self.settle(page, SLOW_DELAY_MS + 600 if self.args.network == "slow" else None)
            if self.blocked:  # our own guard refused a request: the control was not judged
                return self.finish(res, "skipped", check="click-request-blocked", note=(
                    f"a submission or request to another site ({self.blocked[0]}) was blocked, "
                    "so this control was not judged"))
            self.collect_effects(page, ctl, res, log, before_url, before_checked, url, path,
                                 before_junk, before_text)
        finally:
            for p in log["popups"]:
                try:
                    p.close()
                except PWError:
                    pass
            ctx.close()
        return res

    def collect_effects(self, page, ctl, res, log, before_url, before_checked, url, path,
                        before_junk=frozenset(), before_text=None):
        eff, probs = res["effects"], res["problems"]
        dom = None
        try:
            dom = page.evaluate(READ_JS)
        except PWError:
            pass
        after_url = page.url
        navigated = after_url != before_url

        if navigated:
            if urldefrag(after_url)[0] == urldefrag(before_url)[0]:
                frag = urldefrag(after_url)[1]
                eff.append(f"jumped to #{frag}" if frag else "changed the URL hash")
            else:
                eff.append(f"navigated to {after_url}")
                # Errors raised while the destination loads belong to that page, which is
                # audited on its own; they do not make the link that led there an error.
                for k in ("errors", "bad_responses", "failed"):
                    log[k].clear()
                if log["nav_status"] and log["nav_status"] >= 400:
                    probs.append(f"destination returned HTTP {log['nav_status']}")
                    res["status"] = "broken"
                elif same_origin(after_url, url):
                    self.enqueue_page(after_url)
        if dom:
            if dom["added"] or dom["removed"]:
                eff.append(f"page content changed (+{dom['added']}/-{dom['removed']} elements)")
            elif dom["attrs"] or dom["text"]:
                eff.append("page updated (text/attributes changed)")
            if dom["scrolled"]:
                eff.append("scrolled the page")
            if dom["storage"]:
                eff.append("saved to browser storage")
        elif not navigated:
            eff.append("page reloaded")
        if before_checked is not None:
            try:
                if page.locator(ctl["selector"]).first.is_checked() != before_checked:
                    eff.append("toggled")
            except PWError:
                pass
        if ctl["tag"] == "select":
            eff.append("changed selection")
        if log["requests"]:
            eff.append(f"sent {len(log['requests'])} request(s): {log['requests'][0][:90]}")
        for d in log["dialogs"]:
            eff.append(f"opened a {d}")
        for p in log["popups"]:
            try:
                p.wait_for_load_state("domcontentloaded", timeout=5000)
            except PWError:
                pass
            eff.append(f"opened a new tab: {p.url}")
            if same_origin(p.url, url):
                self.enqueue_page(p.url)
        for purl, code in log["popup_status"]:
            if code >= 400:
                probs.append(f"new tab {purl} returned HTTP {code}")
                res["status"] = "broken"
        for d in log["downloads"]:
            eff.append(f"downloaded {d}")

        # Anchor links that point at a missing id are broken even if the hash changed.
        href = (ctl["href"] or "").strip()
        if href.startswith("#") and len(href) > 1:
            try:
                exists = page.evaluate("(id) => !!(document.getElementById(id) || "
                                       "document.getElementsByName(id).length)", href[1:])
            except PWError:
                exists = True
            if not exists:
                probs.append(f"anchor {href} points at nothing on the page")
                res["status"] = "broken"

        offline_hit = not navigated and self.absorb_offline_failure(log)

        # Most specific first: a thrown error, then the failing request, then console noise.
        probs.extend(x for x in log["errors"] if not x.startswith("console."))
        probs.extend(f"HTTP {r}" for r in log["bad_responses"] if not res["status"] == "broken")
        probs.extend(f"request failed: {r}" for r in log["failed"])
        probs.extend(x for x in log["errors"] if x.startswith("console."))

        if res["status"] == "broken":
            return self.finish(res, "broken")
        if log["errors"] or log["bad_responses"] or log["failed"]:
            return self.finish(res, "error")
        if offline_hit and not (dom and (dom["added"] or dom["removed"] or dom["attrs"] or dom["text"])):
            return self.finish(res, "silent",
                               problems=["the request failed offline and the page showed nothing"])
        if not eff or (href in ("#", "") and eff == ["changed the URL hash"]):
            return self.finish(res, "dead", problems=["clicking it did nothing visible"])
        self.warn_slow(res, dom, log)

        # The click worked, but did it put junk on screen ("Hello, undefined", "$NaN")?
        new_junk = []
        if dom and not navigated:
            new_junk = [j for j in self.scan_junk(page)
                        if (j["kind"], j["snippet"]) not in before_junk]
        probs.extend(f"after the click the page shows {j['kind']}: {j['snippet']!r}" for j in new_junk)

        if not navigated and len(path) + 1 < self.args.depth:
            self.find_revealed(page, ctl, url, path)
        status = "junk" if new_junk else "works"
        if status == "works" and before_text is not None and dom and not navigated:
            status = self.reload_verdict(page, res, before_text)
        return self.finish(res, status)

    def absorb_offline_failure(self, log):
        """Offline, a failed request is expected: drop its noise from the log and say
        whether the click tried the network at all."""
        if self.args.network != "offline":
            return False
        hit = bool(log["failed"] or log["requests"]) or any(NETWORK_ERR.search(x) for x in log["errors"])
        if hit:
            log["errors"][:] = [x for x in log["errors"]
                                if not NETWORK_ERR.search(x) and not x.startswith("console.")]
            log["failed"].clear()
            log["bad_responses"].clear()
        return hit

    def warn_slow(self, res, dom, log):
        """Slow network: a click that sends a request should show something within 500 ms."""
        if self.args.network != "slow" or not dom or not log["requests"]:
            return
        ms = dom["firstMs"]
        if ms is not None and ms > FEEDBACK_MS:
            res["warnings"].append(
                f"nothing on the page changed for {ms / 1000:.1f}s after the click, until the reply "
                "arrived; show a spinner, disable the button or say \"Saving...\" straight away")

    def reload_verdict(self, page, res, before_text):
        """'works' if the change a save-like click made is still there after a reload, else 'unsaved'."""
        lines = lambda text: {ln.strip() for ln in text.splitlines() if ln.strip()}  # noqa: E731
        try:
            after = lines(page.evaluate(PAGE_TEXT_JS))
            page.context.set_offline(False)
            page.reload(wait_until="load")
            self.settle(page, 300)
            reloaded = lines(page.evaluate(PAGE_TEXT_JS))
        except PWError:
            res["effects"].append("could not reload the page to check that the change was saved")
            return "works"
        before = lines(before_text)
        added, removed = after - before, before - after
        if not added and not removed:
            return "works"  # no visible text change to compare
        if (added <= reloaded) if added else not (removed & reloaded):
            res["effects"].append("the change was still there after a reload")
            return "works"
        res["problems"].append("the page changed after the click, but the change was gone after "
                               "reloading the page, so it was never saved")
        return "unsaved"

    def find_revealed(self, page, ctl, url, path):
        # Anything visible now that is not already queued was revealed by this click
        # (a menu, a modal, a row an "Add" button created) and gets its own test.
        for new in self.discover(page):
            if not new["visible"]:
                continue
            key = (url, new["selector"], new["label"])
            if key in self.queued:
                continue
            self.queued.add(key)
            self.queue.append((new, path + [ctl["selector"]]))

    def check_external(self, res, href):
        if self.args.no_external:
            return self.finish(res, "skipped", note="external link (not checked)")
        try:
            resp = self.request.get(href, timeout=self.args.timeout, max_redirects=10)
            code = resp.status
        except PWError as e:
            return self.finish(res, "broken", problems=[f"external link unreachable: {str(e).splitlines()[0][:120]}"])
        res["effects"].append(f"external link returned HTTP {code}")
        if code in (401, 403, 429, 999):
            return self.finish(res, "skipped", note=f"site refused an automated check (HTTP {code})")
        if code >= 400:
            return self.finish(res, "broken", problems=[f"external link returned HTTP {code}"])
        return self.finish(res, "works")

    def finish(self, res, status, problems=(), note=None, check=None):
        res["status"] = status
        if check:
            res["check"] = check
        res["problems"].extend(problems)
        if note:
            res["effects"].append(note)
        self.results.append(res)
        self.print_line(res)
        return res

    def screenshot(self, page, rect=None):
        """Crop around the highlighted control so it is readable as a thumbnail."""
        self.shot_n += 1
        name = f"{self.shot_n:04d}.png"
        self.shot_dir.mkdir(parents=True, exist_ok=True)
        clip = None
        if rect:
            x, y, w, h, vw, vh = rect
            cw, ch = min(vw, max(640, w + 80)), min(vh, max(360, h + 80))
            cx = min(max(0, x + w / 2 - cw / 2), vw - cw)
            cy = min(max(0, y + h / 2 - ch / 2), vh - ch)
            clip = {"x": cx, "y": cy, "width": cw, "height": ch}
        page.screenshot(path=str(self.shot_dir / name), clip=clip)
        return f"shots/{name}"

    def page_junk(self, page, url):
        """Scan a freshly loaded page for leftovers; the same item in a shared
        header or footer is reported once, on the first page it appears."""
        found = []
        for j in self.scan_junk(page):
            key = (j["kind"], j["snippet"], j["selector"])
            if key in self.seen_junk:
                continue
            self.seen_junk.add(key)
            j["shot"] = None
            if not self.args.no_screens:
                try:
                    rect = (page.evaluate(HIGHLIGHT_JS, [j["selector"], j["kind"], OVERLAY_ATTR])
                            if j["selector"] else None)
                    if rect and self.args.headed:
                        page.wait_for_timeout(self.args.pause)
                    j["shot"] = self.screenshot(page, rect or None)
                    page.evaluate(CLEAR_JS, OVERLAY_ATTR)
                except PWError:
                    pass
            found.append(j)
            mark = "\033[35m✗ junk   \033[0m" if sys.stdout.isatty() else "✗ junk   "
            where = f"  ({j['selector']})" if j["selector"] else ""
            detail(f"   {mark} {j['kind']}: {j['snippet'][:70]!r}{where[:60]}", flush=True)
        return found

    # ---------- pages ----------
    def enqueue_page(self, url):
        key = page_key(url)
        if key not in self.page_keys and len(self.page_keys) < self.args.max_pages:
            self.page_keys.add(key)
            self.page_queue.append(urldefrag(url)[0])

    def audit_page(self, url):
        ctx, page, log, err = self.open(url)
        info = {"url": url, "browser": self.browser_name, "status": log["nav_status"],
                "load_errors": [], "controls": 0}
        self.pages.append(info)
        detail(f"\n== {url}  [{self.browser_name}]")
        if err:
            if url == self.start:
                _report.cannot_run(f"could not open {url}: {err}")
            info["load_errors"].append(err)
            detail(f"   could not load: {err}")
            ctx.close()
            return
        if log["nav_status"] and log["nav_status"] >= 400:
            info["load_errors"].append(f"page returned HTTP {log['nav_status']}")
        info["load_errors"] += log["errors"] + [f"HTTP {r}" for r in log["bad_responses"]]
        info["load_errors"] += [f"request failed: {r}" for r in log["failed"]]
        for e in info["load_errors"]:
            detail(f"   ! on load: {e}")
        info["junk"] = self.page_junk(page, url)
        controls = self.discover(page)
        ctx.close()
        if self.args.network == "offline":  # links are not followed offline, so crawl them now
            for c in controls:
                if c["abs_href"] and c["abs_href"].startswith("http") and same_origin(c["abs_href"], url):
                    self.enqueue_page(c["abs_href"])

        self.queue, self.queued = [], set()
        hidden = 0
        for c in controls:
            if not c["visible"]:
                hidden += 1
                continue
            self.queued.add((url, c["selector"], c["label"]))
            dedup = (c["selector"], c["label"], c["href"])
            if dedup in self.seen_controls:
                continue  # same nav/header control already tested on an earlier page
            self.seen_controls[dedup] = url
            self.queue.append((c, []))
        if hidden:
            detail(f"   ({hidden} hidden controls wait until something reveals them)")

        i = 0
        while i < len(self.queue) and self.tested < self.args.max:
            ctl, path = self.queue[i]
            i += 1
            self.tested += 1
            info["controls"] += 1
            self.test_control(url, ctl, path, i, len(self.queue))
        if i < len(self.queue):
            detail(f"   stopped at --max {self.args.max}; {len(self.queue) - i} controls untested")
            info["untested"] = len(self.queue) - i

    def run(self):
        start, server = self.args.target, None
        if not re.match(r"^https?://", start):
            if not Path(start).exists():
                _report.cannot_run(f"not a URL or an existing path: {start}")
            server, start = serve_path(start)
        self.start = start
        Path(self.args.out).mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        try:
            with sync_playwright() as pw:
                self.request = pw.request.new_context(ignore_https_errors=True)
                for name in self.args.browser:
                    self.audit_browser(pw, name, start)
                self.request.dispose()
            if not self.ran:
                _report.cannot_run("no requested browser could be launched: "
                                   + "; ".join(m["reason"] for m in self.missing))
        finally:
            if server:
                server.shutdown()
        return self.report(start, time.time() - t0)

    def audit_browser(self, pw, name, start):
        self.browser = self.launch(pw, name)
        if not self.browser:
            return
        self.browser_name = name
        self.ran.append(name)
        self.page_keys, self.page_queue, self.tested = {page_key(start)}, [start], 0
        self.seen_controls.clear()
        self.seen_junk.clear()
        detail(f"\n#### browser: {name}" + (f"  (network: {self.args.network})"
                                          if self.args.network != "online" else ""))
        while self.page_queue and self.tested < self.args.max:
            self.audit_page(self.page_queue.pop(0))
        self.browser.close()

    # ---------- output ----------
    MARKS = {"works": ("✓", "32"), "dead": ("✗", "31"), "error": ("✗", "31"),
             "broken": ("✗", "31"), "junk": ("✗", "35"), "blocked": ("!", "33"),
             "skipped": ("-", "90"), "unsaved": ("✗", "31"), "silent": ("✗", "31")}

    def print_line(self, r):
        mark, color = self.MARKS[r["status"]]
        tty = sys.stdout.isatty()
        status = f"\033[{color}m{mark} {r['status']:<7}\033[0m" if tty else f"{mark} {r['status']:<7}"
        why = (r["problems"] or [f"warning: {w}" for w in r["warnings"]] or r["effects"] or [""])[0]
        via = "  (inside: revealed by a click)" if r["revealed_by"] else ""
        detail(f"   {status} {r['label'][:40]!r:<44} {why[:90]}{via}  [{r['browser']}]", flush=True)

    def report(self, start, secs):
        counts = {s: sum(r["status"] == s for r in self.results) for s in self.MARKS}
        failing = sum(counts[s] for s in FAILING)
        load_errs = sum(len(p["load_errors"]) for p in self.pages)
        page_junk = sum(len(p.get("junk", [])) for p in self.pages)
        data = {"schema": _report.SCHEMA, "tool": "click_audit", "target": start,
                "seconds": round(secs, 1), "browsers": self.ran, "missing_browsers": self.missing,
                "network": self.args.network, "pages": self.pages, "counts": counts,
                "failing": failing, "page_junk": page_junk, "results": self.results}
        data["findings"] = build_findings(data)
        data["summary"] = {s: sum(f["status"] == s for f in data["findings"])
                           for s in ("pass", "warn", "fail", "skip")}
        out = Path(self.args.out)
        (out / "results.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
        (out / "index.html").write_text(render_html(data), encoding="utf-8")
        print(f"\n{len(self.results)} controls on {len(self.pages)} page(s) in {secs:.0f}s "
              f"({', '.join(self.ran)}): " + ", ".join(f"{v} {k}" for k, v in counts.items() if v))
        warned = sum(bool(r["warnings"]) for r in self.results)
        if warned:
            print(f"{warned} control(s) with a warning")
        for m in self.missing:
            print(f"skipped browser {m['browser']}: {m['reason']}")
        if load_errs:
            print(f"{load_errs} error(s) while pages loaded")
        if page_junk:
            print(f"{page_junk} leftover-junk item(s) on the pages")
        print(f"report: {(out / 'index.html').resolve()}")
        return 1 if self.args.strict and (failing or load_errs or page_junk or self.missing) else 0


# click-audit status -> (check id, check-results status, backlog idea)
VERDICTS = {"works": ("click-works", "pass", 3), "dead": ("click-dead", "fail", 3),
            "error": ("click-error", "fail", 11), "broken": ("click-broken", "fail", 3),
            "blocked": ("click-blocked", "fail", 3), "junk": ("click-junk", "fail", 3),
            "unsaved": ("click-unsaved", "fail", 4), "silent": ("click-silent", "fail", 5),
            "skipped": ("click-skipped", "skip", 3)}


def build_findings(data):
    """The check-results v1 view of a run: one finding per control verdict, warning,
    load error, junk item and browser that could not run."""
    out = []

    def add(check, status, message, location="", evidence="", idea=None, shot=None):
        out.append({"check": check, "status": status, "message": message, "location": location,
                    "evidence": evidence[:300], "idea": idea, "shot": shot})

    for m in data["missing_browsers"]:
        add("browser-not-installed", "skip", m["reason"], idea=2)
    for r in data["results"]:
        check, status, idea = VERDICTS[r["status"]]
        check = r.get("check", check)
        why = (r["problems"] or r["effects"] or [""])[0]
        where = f"{r['page']} {r['selector']}"
        add(check, status, f"{r['label']}: {why} [{r['browser']}]", where,
            "; ".join(r["effects"]), idea, r["shot"])
        for w in r["warnings"]:
            add("slow-no-feedback", "warn", f"{r['label']}: {w} [{r['browser']}]", where, idea=5,
                shot=r["shot"])
    for p in data["pages"]:
        for err in p["load_errors"]:
            add("page-load-error", "fail", f"{err} [{p['browser']}]", p["url"], idea=11)
        for j in p.get("junk", []):
            add("junk-" + j["kind"].replace(" ", "-"), "fail",
                f"{j['kind']}: {j['snippet']} [{p['browser']}]", f"{p['url']} {j['selector']}".strip(),
                idea=12 if "image" in j["kind"] else 3, shot=j.get("shot"))
    return out


def render_html(data):
    e = html.escape
    colors = {"works": "#1f8a4c", "dead": "#c0262d", "error": "#c0262d", "broken": "#c0262d",
              "junk": "#a3268f", "blocked": "#b26a00", "skipped": "#6b6b7b",
              "unsaved": "#c0262d", "silent": "#c0262d"}
    chips = "".join(f'<span class="chip" style="background:{colors[k]}">{v} {k}</span>'
                    for k, v in data["counts"].items() if v)
    order = {"dead": 0, "error": 0, "broken": 0, "junk": 0, "unsaved": 0, "silent": 0,
             "blocked": 1, "works": 2, "skipped": 3}
    sections = []
    for p in data["pages"]:
        rows = sorted((r for r in data["results"]
                       if r["page"] == p["url"] and r["browser"] == p["browser"]),
                      key=lambda r: order[r["status"]])
        errs = "".join(f"<li>{e(x)}</li>" for x in p["load_errors"])
        junk = []
        for j in p.get("junk", []):
            shot = (f'<a href="{e(j["shot"])}"><img src="{e(j["shot"])}" loading="lazy" alt=""></a>'
                    if j.get("shot") else '<div class="noshot">no screenshot</div>')
            sel = f'<code class="sel">{e(j["selector"])}</code>' if j["selector"] else ""
            junk.append(f'<div class="card s-junk">{shot}<div class="body">'
                        f'<span class="chip" style="background:{colors["junk"]}">{e(j["kind"])}</span>'
                        f'<ul><li class="bad">{e(j["snippet"])}</li></ul>{sel}</div></div>')
        cards = []
        for r in rows:
            shot = (f'<a href="{e(r["shot"])}"><img src="{e(r["shot"])}" loading="lazy" alt=""></a>'
                    if r["shot"] else '<div class="noshot">no screenshot</div>')
            lines = "".join(f'<li class="bad">{e(x)}</li>' for x in r["problems"])
            lines += "".join(f'<li class="warn">warning: {e(x)}</li>' for x in r["warnings"])
            lines += "".join(f"<li>{e(x)}</li>" for x in r["effects"])
            via = (f'<div class="via">revealed after clicking <code>{e(" → ".join(r["revealed_by"]))}</code></div>'
                   if r["revealed_by"] else "")
            cards.append(
                f'<div class="card s-{r["status"]}">{shot}<div class="body">'
                f'<span class="chip" style="background:{colors[r["status"]]}">{r["status"]}</span>'
                f'<b>{e(r["label"])}</b> <span class="kind">{e(r["kind"])} · {e(r["browser"])}</span>'
                f'<ul>{lines}</ul>{via}<code class="sel">{e(r["selector"])}</code></div></div>')
        sections.append(
            f'<h2>{e(p["url"])} <span class="kind">· {e(p["browser"])}</span></h2>'
            + (f'<div class="loaderr"><b>Errors while the page loaded</b><ul>{errs}</ul></div>' if errs else "")
            + (f'<h3>Leftover junk on this page ({len(junk)})</h3>' + "".join(junk) + "<h3>Controls</h3>"
               if junk else "")
            + ("".join(cards) or "<p>No clickable controls found.</p>"))
    problems = [f'{data["failing"]} control(s) need fixing'] if data["failing"] else []
    if data.get("page_junk"):
        problems.append(f'{data["page_junk"]} leftover-junk item(s) on the pages')
    problems += [f'{m["browser"]} was not tested: {m["reason"]}' for m in data["missing_browsers"]]
    verdict = ("All clickable controls responded and no leftover junk was found."
               if not problems else "; ".join(problems) + ".")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Click audit</title><style>
body{{margin:2rem auto;max-width:72rem;padding:0 1rem;color:#1c1c28;font:15px/1.5 system-ui,sans-serif}}
h2{{font-size:1rem;margin-top:2rem;word-break:break-all}} .chip{{color:#fff;border-radius:999px;padding:.1rem .6rem;
margin-right:.4rem;font-size:.8rem;font-weight:600}} .card{{display:flex;gap:1rem;border:1px solid #e2e2ea;
border-left:5px solid #ccc;border-radius:6px;padding:.75rem;margin:.6rem 0}}
.s-dead,.s-error,.s-broken{{border-left-color:#c0262d;background:#fff6f6}} .s-blocked{{border-left-color:#b26a00}}
.s-unsaved,.s-silent{{border-left-color:#c0262d;background:#fff6f6}} .warn{{color:#b26a00;font-weight:600}}
.s-works{{border-left-color:#1f8a4c}} .s-junk{{border-left-color:#a3268f;background:#fcf4fb}}
h3{{font-size:.9rem;margin:1.2rem 0 .3rem;color:#444}} .card img{{width:260px;border:1px solid #ddd;border-radius:4px}}
.noshot{{width:260px;color:#999;font-size:.8rem}} .body ul{{margin:.4rem 0;padding-left:1.1rem}}
.bad{{color:#c0262d;font-weight:600}} .kind{{color:#6b6b7b;font-size:.85rem}} .sel{{font-size:.75rem;color:#6b6b7b;
word-break:break-all}} .via{{font-size:.85rem}} .loaderr{{background:#fff6f6;border:1px solid #f1c4c4;
border-radius:6px;padding:.5rem 1rem;color:#c0262d}}
</style></head><body><h1>Click audit</h1><p>{e(data["target"])} · {e(", ".join(data["browsers"]))}{
" · network: " + e(data["network"]) if data["network"] != "online" else ""} · {len(data["pages"])} page(s) ·
{len(data["results"])} controls · {data["seconds"]}s</p><p>{chips}</p><p><b>{e(verdict)}</b>
Failures are listed first on each page; every screenshot highlights the control just before it was clicked.</p>
{"".join(sections)}</body></html>"""


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("target", help="URL, or a local directory / .html file (served on 127.0.0.1)")
    ap.add_argument("-o", "--out", default="click-audit-report", help="report directory (default: click-audit-report)")
    ap.add_argument("--headed", action="store_true", help="show the browser so you can watch every click")
    ap.add_argument("--slow-mo", type=int, default=None, help="ms between browser actions (headed default 250)")
    ap.add_argument("--pause", type=int, default=600, help="headed: ms to show the highlight before clicking")
    ap.add_argument("--strict", action="store_true", help="exit 1 if any control fails or a requested browser could not run")
    ap.add_argument("--quiet", action="store_true", help="print only the summary lines")
    ap.add_argument("--max", type=int, default=300, help="max controls to test in total (default 300)")
    ap.add_argument("--max-pages", type=int, default=15, help="max same-origin pages to crawl (default 15)")
    ap.add_argument("--depth", type=int, default=2,
                    help="1 = only controls visible on load; 2 = also controls a click reveals (default)")
    ap.add_argument("--skip", default=DEFAULT_SKIP, help="regex of control labels never to click")
    ap.add_argument("--browser", type=browser_list, default=["chromium"], metavar="NAME[,NAME]",
                    help="chromium (default), webkit or firefox; a comma list runs each in turn")
    ap.add_argument("--check-reload", action="store_true",
                    help="after a save-like click (add, save, delete...), reload and flag a change that is gone")
    ap.add_argument("--network", choices=("online", "offline", "slow"), default="online",
                    help="offline: click with no network; slow: delay requests 2s and expect feedback in 500 ms")
    ap.add_argument("--no-fill", action="store_true", help="do not fill empty inputs before clicking")
    ap.add_argument("--no-external", action="store_true", help="do not request external links")
    ap.add_argument("--no-screens", action="store_true", help="skip screenshots (faster)")
    ap.add_argument("--no-junk", action="store_true",
                    help="skip the leftover-junk scan (placeholder text, undefined/NaN, broken images...)")
    ap.add_argument("--storage-state", help="Playwright storage-state JSON for a signed-in test session")
    ap.add_argument("--wait", type=int, default=500, help="ms to wait for a click's effect (default 500)")
    ap.add_argument("--timeout", type=int, default=15000, help="page/navigation timeout in ms")
    ap.add_argument("--click-timeout", type=int, default=3000, help="ms before a click counts as blocked")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=800)
    args = ap.parse_args(argv)
    global QUIET
    QUIET = args.quiet
    if sync_playwright is None:
        _report.cannot_run("click_audit needs Playwright:\n"
                           "  pip install playwright && python3 -m playwright install chromium")
    return Auditor(args).run()


if __name__ == "__main__":
    sys.exit(main())
