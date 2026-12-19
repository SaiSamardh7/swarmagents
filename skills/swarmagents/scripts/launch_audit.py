#!/usr/bin/env python3
"""Launch-readiness audit: the things people forget to check before a site goes live.

Crawls same-origin pages in Chromium (default 10), reads the rendered DOM, and
makes plain HTTP probes of the same origin. Findings are grouped into five
families so the report reads as a launch checklist (idea 74):

  error-pages     no-404-status (fail), bare-404-page (warn)               idea 13
  metadata        missing-description, missing-favicon, missing-og-title,
                  missing-og-image, duplicate-title (warn);
                  og-image-broken, missing-viewport (fail)                 idea 14
  copy            name-inconsistent, doubled-word, mixed-spelling (warn)   idea 15
  dev-leftovers   localhost-link (fail with --production, else warn),
                  source-map-exposed, debug-leftover (warn)                idea 16
  exposed-paths   exposed-path (fail), directory-listing (warn)            idea 65

Each family also gets one checklist-<family> finding (pass, warn or fail; skip
when it could not be evaluated). A compact checklist table sits at the top of
the HTML report.

Does NOT cover: spelling against a dictionary (the standard library has no word
list, so typos are not found; only doubled words and a short list of
either/or spellings are), grammar, broken links (use click_audit), security
headers or TLS, and any page the crawl does not reach. Off-origin og:image
URLs are not fetched unless --external is given; they are reported as skip.
Exposed-path evidence is the path and status only, never file contents.

Heuristics that can misfire: console.log in minified vendor bundles, a product
name that is also an ordinary word (the --name check is case and spacing
only), and "sign in" / "log in" noun-versus-verb patterns.

Requires Playwright (see click_audit.py). Usage:
    python3 scripts/launch_audit.py <url | dir | file.html> [options]
    python3 scripts/launch_audit.py dist/ --name "Lumen"
    python3 scripts/launch_audit.py https://staging.example.com --production --strict

Probes only send GET requests to the origin you name. Run it against staging.
"""
import argparse
import html
import ipaddress
import json
import re
import sys
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urldefrag, urljoin, urlparse
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

TOOL = "launch_audit"
FAMILIES = {"error-pages": ("Error pages", 13), "metadata": ("Page metadata", 14),
            "copy": ("Copy consistency", 15), "dev-leftovers": ("Development leftovers", 16),
            "exposed-paths": ("Exposed paths", 65)}
NOT_PAGES = re.compile(r"\.(pdf|zip|png|jpe?g|gif|svg|webp|ico|css|js|json|xml|txt|mp[34]|woff2?)$", re.I)
LISTING = re.compile(r"<title>\s*(Index of /|Directory listing for)|<h1>\s*Index of /", re.I)
DOUBLED_OK = {"had", "that", "ha", "bye", "no"}
PAIRS = [  # (label, pattern for form A, pattern for form B): flagged when a site uses both
    ("email / e-mail", r"\be-mail\b", r"\bemail\b"),
    ("website / web site", r"\bweb site\b", r"\bwebsite\b"),
    ("color / colour", r"\bcolours?\b", r"\bcolors?\b"),
    ("sign-in as a noun", r"\b(?:the|a|your|my|our) sign in\b", r"\b(?:the|a|your|my|our) sign-?in\b"),
    ("login as a noun", r"\b(?:the|a|your|my|our) log in\b", r"\b(?:the|a|your|my|our) login\b"),
    ("sign in as a verb", r"\b(?:to|please|can|will|must|should) sign-?in\b",
     r"\b(?:to|please|can|will|must|should) sign in\b"),
    ("log in as a verb", r"\b(?:to|please|can|will|must|should) login\b",
     r"\b(?:to|please|can|will|must|should) log in\b"),
]


def _is_json_object(b):
    try:
        return isinstance(json.loads(b.decode("utf-8", "replace")), dict)
    except ValueError:
        return False


# What the real file looks like; a soft-404 HTML page matches none of these.
SIGNATURES = {
    "/.env": lambda b: not re.match(rb"\s*<", b) and re.search(rb"^[A-Za-z_][A-Za-z0-9_]*=", b, re.M),
    "/.git/config": lambda b: b"[core]" in b,
    "/.git/HEAD": lambda b: b.startswith(b"ref: refs/"),
    "/.DS_Store": lambda b: b.startswith(b"\x00\x00\x00\x01Bud1"),
    "/config.json": _is_json_object,
    "/backup.zip": lambda b: b.startswith(b"PK\x03\x04"),
    "/.htpasswd": lambda b: re.search(rb"^[^\s:<]+:(\$apr1\$|\$2[aby]\$|\{SHA\}|[./0-9A-Za-z]{13}\s*$)", b, re.M),
    "/server-status": lambda b: b"Apache Server Status" in b,
    "/phpinfo.php": lambda b: b"phpinfo()" in b or b"PHP Version" in b,
    "/wp-config.php.bak": lambda b: b"DB_NAME" in b or b.lstrip().startswith(b"<?php"),
}

JS_PAGE = r"""() => {
  const abs = u => { try { return new URL(u, document.baseURI).href; } catch (e) { return null; } };
  const meta = sel => { const m = document.querySelector(sel); return m ? (m.getAttribute('content') || '').trim() : null; };
  const refs = [];
  const add = (sel, attr, kind) => document.querySelectorAll(sel).forEach(el => {
    const v = el.getAttribute(attr); const u = v && abs(v); if (u) refs.push([kind, u]); });
  add('a[href]', 'href', 'link'); add('form[action]', 'action', 'form action');
  add('script[src]', 'src', 'script'); add('img[src]', 'src', 'image'); add('iframe[src]', 'src', 'iframe');
  add('link[rel~="stylesheet" i][href]', 'href', 'stylesheet');
  add('link[href]:not([rel~="stylesheet" i])', 'href', 'head link');
  const skip = 'script,style,noscript,code,pre,kbd,samp,textarea,template,title,svg';
  const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
  const text = []; let n;
  while ((n = walker.nextNode())) {
    const p = n.parentElement;
    if (!p || p.closest(skip) || !p.checkVisibility()) continue;
    const t = n.nodeValue.replace(/\s+/g, ' ').trim();
    if (t) text.push(t);
  }
  return {title: document.title.trim(), description: meta('meta[name="description" i]'),
          viewport: !!document.querySelector('meta[name="viewport" i]'),
          ogTitle: meta('meta[property="og:title"]'), ogImage: meta('meta[property="og:image"]'),
          icon: !!document.querySelector('link[rel~="icon" i]'), refs, text: text.join('\n')};
}"""


def fetch(url, limit=65536):
    """GET without ever raising: (status, content type, first `limit` bytes); status 0 = no answer."""
    try:
        with urlopen(Request(url, headers={"User-Agent": "swarmagents-launch-audit"}), timeout=10) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read(limit)
    except HTTPError as err:
        try:
            return err.code, err.headers.get("Content-Type", ""), err.read(limit)
        finally:
            err.close()
    except Exception:  # refused, timed out, bad TLS: all "no answer"
        return 0, "", b""


def is_dev_url(url, origin):
    """True for a localhost / loopback / private-network URL that is not the origin under test."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or p.netloc == origin:
        return False
    host = (p.hostname or "").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_unspecified


def strip_links(text):
    """Drop URLs, email addresses and bare domains so the copy rules read prose only."""
    text = re.sub(r"\S+@\S+|\b(?:https?://|www\.)\S+", " ", text)
    return re.sub(r"\b[\w-]+(?:\.[\w-]+)*\.(?:com|io|dev|app|org|net|co|ai|example)\b(?:/\S*)?", " ", text)


def canonical(url):
    """One key per page: '/', '/index.html' and 'dir', 'dir/' are the same page."""
    url = re.sub(r"index\.html?$", "", urldefrag(url)[0])
    return url if urlparse(url).path in ("", "/") else url.rstrip("/")


class Audit:
    def __init__(self, rep, start, args):
        self.rep, self.args, self.start = rep, args, start
        p = urlparse(start)
        self.origin, self.base = p.netloc, f"{p.scheme}://{p.netloc}"
        self.statuses = {f: [] for f in FAMILIES}
        self.ran = set()

    def flag(self, family, check, status, message, location="", evidence=""):
        self.statuses[family].append(status)
        self.rep.add(check, status, message, location, evidence, idea=FAMILIES[family][1])

    def crawl(self, browser):
        pages, queue, seen = [], [self.start], {canonical(self.start)}
        while queue and len(pages) < self.args.max_pages:
            url = queue.pop(0)
            page, requests = browser.new_page(), []
            page.on("request", lambda r: requests.append(r.url))
            try:
                resp = page.goto(url, wait_until="load", timeout=20000)
                if resp is None or resp.status >= 400:
                    if url == self.start:
                        _report.cannot_run(f"{url} did not load (HTTP {resp.status if resp else 'none'})")
                    continue
                data = page.evaluate(JS_PAGE)
            except Exception as err:  # a page that will not load is skipped; the start page must load
                if url == self.start:
                    _report.cannot_run(f"{url} did not load: {str(err).splitlines()[0][:120]}")
                continue
            finally:
                page.close()
            data.update(url=url, requests=requests)
            pages.append(data)
            for kind, ref in data["refs"]:
                ref = urldefrag(ref)[0]
                if (kind == "link" and urlparse(ref).netloc == self.origin and canonical(ref) not in seen
                        and urlparse(ref).scheme in ("http", "https") and not NOT_PAGES.search(urlparse(ref).path)):
                    seen.add(canonical(ref))
                    queue.append(ref)
        return pages

    # ---- idea 13 ----
    def error_pages(self):
        status, _, body = fetch(f"{self.base}/launch-audit-{uuid.uuid4().hex}")
        if status == 0:
            return
        self.ran.add("error-pages")
        if status == 200:
            self.flag("error-pages", "no-404-status", "fail",
                      "A page that cannot exist answers 200 OK (a soft 404). Search engines will index every "
                      "mistyped URL; make unknown paths return a 404 status.", "/launch-audit-<random>", "GET -> 200")
        elif status >= 400 and not re.search(rb"<a\s[^>]*href=", body, re.I):
            self.flag("error-pages", "bare-404-page", "warn",
                      "The 404 page has no link back to the site, so visitors who mistype a URL hit a dead end. "
                      "Add a link to the home page.", "/launch-audit-<random>", f"GET -> {status}")

    # ---- idea 14 ----
    def metadata(self, pages):
        self.ran.add("metadata")
        favicon = None
        titles, og_checked = {}, {}
        for pg in pages:
            url = pg["url"]

            def flag(check, status, message):
                self.flag("metadata", check, status, message, url)

            if not pg["description"]:
                flag("missing-description", "warn", "No meta description. Search results will show random page text.")
            if not pg["viewport"]:
                flag("missing-viewport", "fail", "No viewport meta tag. The page renders zoomed-out on phones: "
                     'add <meta name="viewport" content="width=device-width, initial-scale=1">.')
            if not pg["icon"]:
                if favicon is None:
                    st, ctype, _ = fetch(f"{self.base}/favicon.ico", 16)
                    favicon = st == 200 and "html" not in ctype.lower()
                if not favicon:
                    flag("missing-favicon", "warn", "No favicon: there is no <link rel=icon> and /favicon.ico is missing.")
            if pg["ogTitle"] is None:
                flag("missing-og-title", "warn", "No og:title tag. Shared links will show a bare URL or the raw title.")
            if not pg["ogImage"]:
                flag("missing-og-image", "warn", "No og:image tag. Shared links will have no preview picture.")
            else:
                self.check_og_image(url, urljoin(url, pg["ogImage"]), og_checked)
            titles.setdefault(pg["title"], []).append(url)
        for title, urls in titles.items():
            if title and len(urls) > 1:
                self.flag("metadata", "duplicate-title", "warn",
                          f"{len(urls)} pages share the title '{title}'. Give each page its own title.",
                          urls[0], ", ".join(urls[1:4]))

    def check_og_image(self, page_url, image, cache):
        if urlparse(image).netloc != self.origin and not self.args.external:
            self.rep.add("og-image-broken", "skip", "og:image is on another site; not fetched (use --external to check it).",
                         page_url, image, idea=14)
            return
        if image not in cache:
            cache[image] = fetch(image, 1)[0]
        if cache[image] == 0 or cache[image] >= 400:
            self.flag("metadata", "og-image-broken", "fail",
                      f"The og:image URL does not load (HTTP {cache[image] or 'no answer'}), so shared links show no picture.",
                      page_url, image)

    # ---- idea 15 ----
    def copy(self, pages):
        self.ran.add("copy")
        texts = [(pg["url"], strip_links(pg["text"])) for pg in pages]
        if self.args.name:
            letters = [re.escape(c) for c in self.args.name if not c.isspace()]
            pattern = re.compile(r"(?<!\w)" + r"\s*".join(letters) + r"(?!\w)", re.I)
            bad = {}
            for url, text in texts:
                for m in pattern.finditer(text):
                    if m.group(0) != self.args.name:
                        bad.setdefault(m.group(0), url)
            for variant, url in list(bad.items())[:5]:
                self.flag("copy", "name-inconsistent", "warn",
                          f"The product name appears as '{variant}' but should be '{self.args.name}'.", url, variant)
        doubled = {}
        for url, text in texts:
            for m in re.finditer(r"\b([A-Za-z]+)[ \t]+\1\b", text, re.I):
                if m.group(1).lower() not in DOUBLED_OK:
                    doubled.setdefault(m.group(0).lower(), url)
        for phrase, url in list(doubled.items())[:10]:
            self.flag("copy", "doubled-word", "warn", f"The word is repeated: '{phrase}'.", url, phrase)
        joined = "\n".join(t for _, t in texts)
        for label, a, b in PAIRS:
            found_a, found_b = re.search(a, joined, re.I), re.search(b, joined, re.I)
            if found_a and found_b:
                self.flag("copy", "mixed-spelling", "warn",
                          f"The site spells {label} both ways: '{found_a.group(0)}' and '{found_b.group(0)}'. Pick one.",
                          "", f"{found_a.group(0)} | {found_b.group(0)}")

    # ---- idea 16 ----
    def dev_leftovers(self, pages):
        self.ran.add("dev-leftovers")
        status = "fail" if self.args.production else "warn"
        reported, assets = set(), {}
        for pg in pages:
            found = [(kind, ref) for kind, ref in pg["refs"]] + [("request", r) for r in pg["requests"]]
            for kind, ref in found:
                if is_dev_url(ref, self.origin) and ref not in reported and len(reported) < 10:
                    reported.add(ref)
                    self.flag("dev-leftovers", "localhost-link", status,
                              f"A {kind} points at a development address ({urlparse(ref).netloc}) that visitors cannot reach.",
                              pg["url"], ref)
                if kind in ("script", "stylesheet") and urlparse(ref).netloc == self.origin:
                    assets.setdefault(ref, kind)
        shown = 0
        for ref, kind in list(assets.items())[:20]:
            st, _, body = fetch(ref, 1 << 20)
            if st != 200:
                continue
            text = body.decode("utf-8", "replace")
            m = re.search(r"sourceMappingURL=(\S+?)\s*(?:\*/)?\s*$", text[-300:])
            map_url = urljoin(ref, m.group(1)) if m else ref + ".map"
            if not map_url.startswith("data:") and urlparse(map_url).netloc == self.origin:
                st, _, mbody = fetch(map_url, 1 << 21)
                if st == 200 and b'"mappings"' in mbody:
                    self.flag("dev-leftovers", "source-map-exposed", "warn",
                              "A source map is publicly downloadable, so anyone can read your original source code.",
                              map_url, f"GET -> {st}")
            if kind == "script" and shown < 5:
                logs, dbg = len(re.findall(r"\bconsole\.log\(", text)), len(re.findall(r"\bdebugger\s*;", text))
                if logs or dbg:
                    shown += 1
                    self.flag("dev-leftovers", "debug-leftover", "warn",
                              f"This script has {logs} console.log call(s) and {dbg} debugger statement(s) left in.",
                              ref, f"console.log: {logs}, debugger: {dbg}")

    # ---- idea 65 ----
    def exposed_paths(self, pages):
        self.ran.add("exposed-paths")
        for path, looks_real in SIGNATURES.items():
            st, _, body = fetch(self.base + path, 262144)
            if st == 200 and looks_real(body):
                self.flag("exposed-paths", "exposed-path", "fail",
                          f"{path} is publicly downloadable and looks like the real file. Remove it from the server now; "
                          "treat anything it held as leaked.", path, f"GET {path} -> {st}")
        dirs = {"/assets/", "/static/", "/uploads/", "/images/", "/files/"}
        for pg in pages:
            for _, ref in pg["refs"]:
                p = urlparse(ref)
                if p.netloc == self.origin and p.path.count("/") > 1 and not p.path.endswith("/"):
                    dirs.add(p.path.rsplit("/", 1)[0] + "/")
        for d in sorted(dirs)[:12]:
            st, _, body = fetch(self.base + d)
            if st == 200 and LISTING.search(body.decode("utf-8", "replace")):
                self.flag("exposed-paths", "directory-listing", "warn",
                          f"{d} shows an auto-generated list of its files. Turn directory listing off.", d, f"GET {d} -> {st}")

    def checklist(self):
        rows = []
        for fam, (title, idea) in FAMILIES.items():
            sts = self.statuses[fam]
            status = ("fail" if "fail" in sts else "warn" if "warn" in sts else
                      "pass" if fam in self.ran else "skip")
            issues = sum(s in ("fail", "warn") for s in sts)
            msg = (f"{title}: {issues} issue(s) to fix." if issues else
                   f"{title}: clean." if status == "pass" else f"{title}: could not be checked.")
            self.rep.add(f"checklist-{fam}", status, msg, "", "", idea=74)
            rows.append((title, status, issues))
        colors = {"fail": "#c0262d", "warn": "#b26a00", "pass": "#1f8a4c", "skip": "#6b6b7b"}
        cells = "".join(
            f'<tr><td>{html.escape(t)}</td><td><span class="chip" style="background:{colors[s]}">{s}</span></td>'
            f"<td>{n or ''}</td></tr>" for t, s, n in rows)
        return f"<h2>Launch checklist</h2><table><tr><td><b>Area</b></td><td><b>Result</b></td><td><b>Issues</b></td></tr>{cells}</table>"


def main():
    ap = argparse.ArgumentParser(description="Launch-readiness audit of a site's error pages, metadata, copy, "
                                 "development leftovers and exposed files.")
    ap.add_argument("target", help="URL, built site directory, or .html file")
    ap.add_argument("--max-pages", type=int, default=10, help="pages to crawl (default: 10)")
    ap.add_argument("--name", help='product name to check for consistent spelling, e.g. "Lumen"')
    ap.add_argument("--production", action="store_true", help="treat development addresses as failures")
    ap.add_argument("--external", action="store_true", help="also fetch off-origin og:image URLs")
    _report.base_args(ap, "launch-audit-report")
    args = ap.parse_args()
    sync = _report.require_playwright()
    server, url = _report.serve_path(args.target)
    try:
        rep = _report.Report(TOOL, args.target, quiet=args.quiet)
        audit = Audit(rep, url, args)
        with sync.sync_playwright() as pw:
            browser = _report.launch(pw)
            pages = audit.crawl(browser)
            browser.close()
        audit.error_pages()
        audit.metadata(pages)
        audit.copy(pages)
        audit.dev_leftovers(pages)
        audit.exposed_paths(pages)
        extra = audit.checklist()
    finally:
        if server:
            server.shutdown()
    sys.exit(rep.finish(args.out, args.strict, extra_html=extra))


if __name__ == "__main__":
    main()
