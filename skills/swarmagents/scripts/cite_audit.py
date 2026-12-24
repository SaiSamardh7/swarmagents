#!/usr/bin/env python3
"""Check that a research report's citations open and that the sources back the claims.

Reads a report (.md, .html or .txt), finds every citation, fetches each cited
source once, and compares the report with what the sources actually say.

Citation forms understood: inline links [text](url), bare URLs, reference links
[text][ref] with "[ref]: url", numeric markers [3] with a numbered reference
list (a "References" section or a numbered list at the end), footnotes [^1],
and <a href> in HTML reports.

Rules (the stable ids in results.json):
  link-dead (fail)             URL returns 4xx/5xx or cannot be reached
  link-refused (skip)          401/403/429: the site refused an automated check
  link-soft-404 (warn)         redirects to the home page, or a 200 page that says "not found"
  citation-missing-target      [3], [^2] or [ref] is cited but never defined (fail)
  reference-unused (warn)      a defined reference nothing cites
  quote-not-in-source (fail)   a quote of 6+ words next to a citation is not in the source
  figure-not-in-source (warn)  a percentage, amount or number-with-unit next to a
                               citation does not appear in the source
  source-unreadable (skip)     the source is a PDF or other non-text content
  claim-uncited (warn)         a statistic, superlative or "studies show" claim with
                               no citation in its sentence or paragraph

Not covered: whether a source's wording really supports the claim's meaning
(paraphrases are not checked), pages that need JavaScript to render, PDF text,
paywalled pages, relative links, and figures written out in words ("twelve
percent"). Quotes are compared after normalising whitespace, curly/straight
quotes, dashes, case and HTML entities; an ellipsis in a quote matches skipped text.

Usage:
    python3 scripts/cite_audit.py report.md
    python3 scripts/cite_audit.py report.md report.html --workers 16 --timeout 20
    python3 scripts/cite_audit.py report.md --offline      # structural rules only, no network
    python3 scripts/cite_audit.py report.md --strict       # exit 1 on any fail
"""
import argparse
import html
import re
import socket
import ssl
import sys
import unicodedata
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

MAX_BYTES = 3_000_000
TEXT_TYPES = {"application/xhtml+xml", "application/json", "application/xml"}
FETCH_RULES = ("link-dead", "link-soft-404", "quote-not-in-source", "figure-not-in-source")

# ---------------------------------------------------------------- parsing

REF_HEAD = re.compile(r"^\s*(?:#{1,6}\s*)?(?:references?|sources|bibliography|citations|works cited|"
                      r"footnotes|notes|further reading)\s*:?\s*#*\s*$", re.I)
HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
FOOTDEF = re.compile(r"^\[\^([^\]\s]+)\]:\s*(.*)$")
REFDEF = re.compile(r"^\s{0,3}\[([^\]^][^\]]*)\]:\s*<?(\S+?)>?(?:\s+.*)?$")
ENTRY = re.compile(r"^\s*(?:[-*+]\s+)?(?:\[(\d+)\]:?|(\d+)[.)])\s+(.*)$")
TRAIL = re.compile(r"^\s*(?:\[\d+\]|\d+[.)])\s+.*https?://")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
MDLINK_URL = re.compile(r"\]\((https?://[^)\s]+)")
BARE_URL = re.compile(r"https?://[^\s<>\"'\]]+")


def clean_url(u):
    u = u.rstrip(".,;:!?'\"")
    while u.endswith(")") and u.count(")") > u.count("("):
        u = u[:-1].rstrip(".,;:!?'\"")
    return u


def first_url(text):
    m = MDLINK_URL.search(text) or BARE_URL.search(text)
    return clean_url(m.group(1) if m and m.re is MDLINK_URL else m.group(0)) if m else None


def label_key(label):
    label = label.strip()
    return "n:" + label if label.isdigit() else "r:" + label.lower()


class Block:
    """One paragraph, list item or table row: text plus where each source line starts."""

    def __init__(self, text, line):
        self.text, self.starts = text, [(0, line)]

    def add(self, text, line):
        self.starts.append((len(self.text) + 1, line))
        self.text += " " + text

    def line_at(self, offset):
        return [ln for off, ln in self.starts if off <= offset][-1]


def parse(lines):
    """lines = [(line number, text)] -> (defs, blocks). Skips headings, code and reference lists."""
    defs, blocks = {}, []
    heads = any(REF_HEAD.match(t) for _, t in lines)
    trail = len(lines)
    if not heads:
        i = len(lines)
        while i > 0 and (not lines[i - 1][1].strip() or TRAIL.match(lines[i - 1][1])):
            i -= 1
            if TRAIL.match(lines[i][1]):
                trail = i
    in_fence = in_refs = prev_blank = False
    prev_list, cur = False, None
    for idx, (no, raw) in enumerate(lines):
        line = raw.rstrip()
        if re.match(r"^\s*(```|~~~)", line):
            in_fence, cur = not in_fence, None
            continue
        if in_fence:
            continue
        if not line.strip():
            cur, prev_blank = None, True
            continue
        blank_before, prev_blank = prev_blank, False
        if REF_HEAD.match(line):
            in_refs, cur = True, None
            continue
        if HEADING.match(line):
            in_refs, cur = False, None
            continue
        m = FOOTDEF.match(line.strip())
        if m:
            defs.setdefault("f:" + m.group(1), {"url": first_url(m.group(2)), "line": no})
            cur = None
            continue
        m = REFDEF.match(line)
        if m:
            u = clean_url(m.group(2))
            defs.setdefault(label_key(m.group(1)), {"url": u if u.startswith("http") else None, "line": no})
            cur = None
            continue
        if in_refs or idx >= trail:
            m = ENTRY.match(line)
            if m:
                defs.setdefault("n:" + (m.group(1) or m.group(2)), {"url": first_url(m.group(3)), "line": no})
            cur = None
            continue
        if re.match(r"^( {4}|\t)", line) and blank_before and not prev_list:
            continue  # indented code block
        text = re.sub(r"^\s*>\s?", "", line).strip()
        text = re.sub(r"`[^`]*`", "", text)
        starts_item = bool(LIST_ITEM.match(text)) or text.startswith("|")
        if text.startswith("|") and re.fullmatch(r"[\s|:-]+", text):
            continue
        if starts_item:
            prev_list = True
            text = LIST_ITEM.sub("", text, count=1)
        elif not line.startswith((" ", "\t")):
            prev_list = False
        if cur is not None and not starts_item:
            cur.add(text, no)
        else:
            cur = Block(text, no)
            blocks.append(cur)
    return defs, blocks


class HtmlToLines(HTMLParser):
    """Flatten an HTML report to markdown-ish lines, keeping source line numbers."""
    BLOCKS = {"p", "div", "li", "tr", "blockquote", "section", "article", "ul", "ol", "table",
              "br", "h1", "h2", "h3", "h4", "h5", "h6", "dd", "dt", "figure", "footer"}
    SKIP = {"script", "style", "pre", "code", "head", "noscript"}

    def __init__(self):
        super().__init__()
        self.lines, self.buf, self.line, self.skip, self.lists, self.hrefs = [], [], 0, 0, [], []

    def flush(self):
        text = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        if text:
            self.lines.append((self.line, text))
            self.lines.append((self.line, ""))
        self.buf = []

    def text(self, s):
        if not self.buf:
            self.line = self.getpos()[0]
        self.buf.append(s)

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        if tag in self.BLOCKS:
            self.flush()
        if self.skip:
            return
        if tag in ("ul", "ol"):
            self.lists.append([tag, 0])
        elif tag == "li" and self.lists:
            self.lists[-1][1] += 1
            self.text("- " if self.lists[-1][0] == "ul" else f"{self.lists[-1][1]}. ")
        elif tag[0] == "h" and len(tag) == 2 and tag[1].isdigit():
            self.text("#" * int(tag[1]) + " ")
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            self.hrefs.append(href if href.startswith(("http://", "https://")) else None)
            if self.hrefs[-1]:
                self.text("[")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        if self.skip:
            return
        if tag == "a" and self.hrefs:
            href = self.hrefs.pop()
            if href:
                self.text("](" + href.replace(")", "%29").replace(" ", "%20") + ")")
        elif tag in ("ul", "ol") and self.lists:
            self.lists.pop()
        if tag in self.BLOCKS:
            self.flush()

    def handle_data(self, data):
        if not self.skip:
            self.text(data)

    def close(self):
        super().close()
        self.flush()


def read_lines(path):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    if Path(path).suffix.lower() in (".html", ".htm"):
        p = HtmlToLines()
        p.feed(text)
        p.close()
        return p.lines
    return list(enumerate(text.splitlines(), 1))


# ---------------------------------------------------------------- sentences and citations

TOKEN = re.compile(r"""
   (?P<fn>\[\^(?P<fnl>[^\]\s]+)\])
  |(?P<inl>(?<!!)\[(?P<it>[^\]]*)\]\(\s*<?(?P<iu>[^)\s>]*)>?(?:\s+(?:"[^"]*"|'[^']*'))?\s*\))
  |(?P<ref>\[(?P<rt>[^\]]+)\]\[(?P<rl>[^\]]*)\])
  |(?P<num>\[(?P<nl>\d+(?:\s*[,\-–]\s*\d+)*)\])
  |(?P<short>\[(?P<sl>[^\]\[^]+)\](?![(\[:]))
  |(?P<url><?(?P<uu>https?://[^\s<>"'\]]+))
""", re.X)
QUOTED = re.compile(r'"[^"\n]{3,}?"|“[^”\n]+”')
STOP = re.compile(r'(?<=[.!?])\s+(?=["“\[(A-Z0-9])|(?<=[.!?]["”])\s+(?=["“\[(A-Z0-9])')


@dataclass
class Sent:
    line: int
    clean: str
    cites: list = field(default_factory=list)  # (key or None, url or None, shown text)


@dataclass
class Doc:
    name: str
    defs: dict
    blocks: list  # list of lists of Sent


def tokenize(raw, defs):
    """Strip citation syntax from a sentence: (clean text, [(key, url, shown)])."""
    cites = []

    def sub(m):
        if m.group("fn"):
            cites.append(("f:" + m.group("fnl"), None, m.group(0)))
            return ""
        if m.group("inl"):
            if m.group("iu").startswith(("http://", "https://")):
                cites.append((None, m.group("iu"), m.group("it")))
            return m.group("it")
        if m.group("ref"):
            cites.append((label_key(m.group("rl") or m.group("rt")), None, m.group(0)))
            return m.group("rt")
        if m.group("num"):
            if not defs or re.search(r"(?<![\d.])0+(?![\d.])", m.group("nl")):
                return m.group(0)  # no reference list, or a number list holding 0: an interval, not a citation
            for part in re.split(r"\s*,\s*", m.group("nl")):
                ends = re.split(r"\s*[\-\u2013]\s*", part)
                for n in range(int(ends[0]), min(int(ends[-1]), int(ends[0]) + 50) + 1):
                    cites.append(("n:" + str(n), None, f"[{n}]"))
            return ""
        if m.group("short"):
            key = label_key(m.group("sl"))
            if key in defs:
                cites.append((key, None, m.group(0)))
                return m.group("sl")
            return m.group(0)
        url = clean_url(m.group("uu"))
        cites.append((None, url, url))
        return m.group("uu")[len(url):]

    return re.sub(r"\s+", " ", TOKEN.sub(sub, raw)).strip(), cites


def split_sentences(block, defs):
    text = block.text
    masked = QUOTED.sub(lambda m: re.sub(r"[.!?]", "\x00", m.group(0)), text)
    bounds = [0] + [m.end() for m in STOP.finditer(masked)] + [len(text) + 1]
    out = []
    for a, b in zip(bounds, bounds[1:]):
        raw = text[a:b].strip()
        if not raw:
            continue
        clean, cites = tokenize(raw, defs)
        if out and not re.search(r"[A-Za-z0-9]", clean):  # a lone "[3]" after the full stop
            out[-1].cites.extend(cites)
            continue
        out.append(Sent(block.line_at(a), clean, cites))
    return out


def load(path):
    defs, blocks = parse(read_lines(path))
    return Doc(Path(path).name, defs, [split_sentences(b, defs) for b in blocks])


def url_of(doc, cite):
    key, url, _ = cite
    return url or (doc.defs.get(key) or {}).get("url")


# ---------------------------------------------------------------- fetching

class TextOfHtml(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title, self.parts, self.skip, self.in_title = "", [], 0, False

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style", "noscript")
        self.in_title = tag == "title"
        self.parts.append(" ")

    def handle_endtag(self, tag):
        self.skip = max(0, self.skip - (tag in ("script", "style", "noscript")))
        self.in_title = False
        self.parts.append(" ")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.parts.append(data)


def describe(exc):
    why = getattr(exc, "reason", exc)
    if isinstance(why, ssl.SSLError):
        return "TLS error"
    if isinstance(why, (socket.timeout, TimeoutError)):
        return "timed out"
    if isinstance(why, socket.gaierror):
        return "DNS lookup failed"
    if isinstance(why, ConnectionRefusedError):
        return "connection refused"
    return str(why) or type(exc).__name__


NOT_FOUND = re.compile(r"page (?:was )?not found|404[ :,\-]+(?:page )?not found|(?:^|\W)not found(?:\W|$)|"
                       r"(?:does not|doesn't) exist", re.I)


def fetch(url, timeout):
    """Fetch one URL. Returns {"state": ok|dead|refused|soft404|unreadable, "reason", "text"}."""
    req = urllib.request.Request(url, headers={"User-Agent": "swarmagents-cite-audit/1.0",
                                               "Accept": "text/html,text/plain;q=0.9,*/*;q=0.5"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ctype, final = r.headers.get_content_type(), r.geturl()
            data, charset = r.read(MAX_BYTES), r.headers.get_content_charset() or "utf-8"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403, 429):
            return {"state": "refused", "reason": f"HTTP {e.code}"}
        return {"state": "dead", "reason": f"HTTP {e.code}"}
    except Exception as e:  # DNS, TLS, timeout, refused, redirect loop, bad URL
        return {"state": "dead", "reason": describe(e)}
    if not (ctype.startswith("text/") or ctype in TEXT_TYPES):
        return {"state": "unreadable", "reason": ctype}
    body = data.decode(charset, errors="replace")
    title = ""
    if ctype in ("text/html", "application/xhtml+xml"):
        p = TextOfHtml()
        p.feed(body)
        title, body = html.unescape(p.title), " ".join(p.parts)
    old, new = urlparse(url).path, urlparse(final).path
    if old not in ("", "/") and new in ("", "/", "/index.html") and final.rstrip("/") != url.rstrip("/"):
        return {"state": "soft404", "reason": "redirects to the site's home page"}
    if ctype == "text/html" and (NOT_FOUND.search(title) or re.search(r"\b404\b", title)
                                 or NOT_FOUND.search(" ".join(body.split())[:400])):
        return {"state": "soft404", "reason": "the page says it was not found"}
    return {"state": "ok", "reason": "", "text": body}


# ---------------------------------------------------------------- comparing text

def norm(s):
    s = unicodedata.normalize("NFKC", html.unescape(s))
    s = re.sub("[‘’‚′`´]", "'", s)
    s = re.sub("[“”„″]", '"', s)
    s = re.sub("[‐‑‒–—―−]", "-", s).replace("*", "").casefold()
    return re.sub(r"\s*-\s*", "-", re.sub(r"\s+", " ", s)).strip()


def quote_in(quote, source_norm):
    """True when every piece of the quote (split at ellipses) appears in order."""
    pos = 0
    for piece in re.split(r"\[?\s*(?:\.{3}|…)\s*\]?", norm(quote)):
        piece = piece.strip(" .,;:!?-'\"")
        if not piece:
            continue
        at = source_norm.find(piece, pos)
        if at < 0:
            return False
        pos = at + len(piece)
    return True


MULT = {"thousand": 1e3, "k": 1e3, "million": 1e6, "mn": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9,
        "b": 1e9, "trillion": 1e12, "tn": 1e12}
UNITS = ("users|customers|people|employees|kg|km|miles|mb|gb|tb|ms|mph|tons|tonnes|units|respondents|"
         "companies|patients|participants|workers|students|visitors|downloads|stars|mw|gw|kwh")
FIG = re.compile(r"(?P<cur>[$€£])?\s?(?<![\w.,])(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
                 r"(?:\s?(?P<suf>%|percent\b|per\s?cent\b|million\b|billion\b|trillion\b|thousand\b|"
                 rf"(?:mn|bn|tn|k|m|b)(?![A-Za-z])|(?:{UNITS})\b))?", re.I)


def figures(text):
    """[(shown, kind, value)]: kind is pct | cur | mult | unit | num (plain number, value scaled)."""
    out = []
    for m in FIG.finditer(text):
        suf = (m.group("suf") or "").lower().replace(" ", "")
        val = float(m.group("num").replace(",", ""))
        kind = "pct" if suf in ("%", "percent") else (
            "cur" if m.group("cur") else "mult" if suf in MULT else "unit" if suf else "num")
        if suf in MULT:
            val *= MULT[suf]
        out.append((m.group(0).strip(), kind, round(val, 4)))
    return out


def source_numbers(text):
    """(percent values, every number incl. scaled forms) found in a source text."""
    pct, nums = set(), set()
    for m in FIG.finditer(text):
        val = float(m.group("num").replace(",", ""))
        suf = (m.group("suf") or "").lower().replace(" ", "")
        nums.add(round(val, 4))
        if suf in MULT:
            nums.add(round(val * MULT[suf], 4))
        if suf in ("%", "percent"):
            pct.add(round(val, 4))
    return pct, nums


# ---------------------------------------------------------------- uncited claims

STAT = ("pct", "cur", "mult")
ATTRIB = re.compile(r"\b(?:studies|research|surveys|analyses|evidence|reports?|data|scientists|researchers)\s+"
                    r"(?:show|shows|suggest|suggests|indicate|indicates|found|finds|demonstrate\w*|reveal\w*)\b|"
                    r"\baccording to (?:experts|researchers|analysts|scientists|a study|studies|research|industry)\b|"
                    r"\b(?:experts|scientists|analysts|researchers) (?:say|agree|believe|warn|estimate)\b", re.I)
SUPER = re.compile(r"\bthe (?:largest|biggest|smallest|fastest|slowest|first|oldest|newest|highest|lowest|"
                   r"most (?:widely|commonly|popular|common|important|powerful)(?: used)?)\b", re.I)
OWN = re.compile(r"\b(?:we|i)\s+(?:\w+\s+)?(?:surveyed|interviewed|polled|measured|analy[sz]ed|collected|"
                 r"tested|observed|sampled|ran|conducted|asked|recorded|tracked|counted|found)\b|"
                 r"\b(?:our|my)\s+(?:own\s+)?(?:survey|data|dataset|sample|study|interviews?|analysis|results|"
                 r"findings|experiment|users|customers|respondents)\b|\bown (?:survey|data|research|analysis)\b", re.I)


def claim_kinds(clean, paragraph_own):
    own_here = bool(OWN.search(clean))
    kinds = []
    if any(k in STAT for _, k, _ in figures(clean)) and not own_here and not paragraph_own:
        kinds.append("statistic")
    if SUPER.search(clean) and not own_here:
        kinds.append("superlative")
    if ATTRIB.search(clean) and not own_here:
        kinds.append("research attribution")
    return kinds


# ---------------------------------------------------------------- the audit

def audit(docs, rep, args):
    where = lambda d, s: f"{d.name}:{s.line}"
    cited = {}  # url -> (doc, sentence) of first citation
    used = {d.name: set() for d in docs}
    for d in docs:
        reported = set()
        for block in d.blocks:
            for s in block:
                for c in s.cites:
                    if c[0]:
                        used[d.name].add(c[0])
                        if c[0] not in d.defs and c[0] not in reported:
                            reported.add(c[0])
                            rep.add("citation-missing-target", "fail",
                                    f"The report cites {c[2]} but no matching reference is defined.",
                                    where(d, s), s.clean, idea=33)
                    url = url_of(d, c)
                    if url and url.startswith(("http://", "https://")):
                        cited.setdefault(url, (d, s))
        for key, info in d.defs.items():
            if key not in used[d.name]:
                shown = {"n": "[%s]", "f": "[^%s]", "r": "[%s]"}[key[0]] % key[2:]
                rep.add("reference-unused", "warn", f"Reference {shown} is defined but nothing cites it.",
                        f"{d.name}:{info['line']}", info.get("url") or "", idea=33)

    sources = {}
    if args.offline:
        for rule in FETCH_RULES:
            rep.add(rule, "skip", "Skipped: --offline means no source was fetched.", idea=33 if rule[0] == "l" else 34)
    else:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            for url, result in zip(cited, pool.map(lambda u: fetch(u, args.timeout), cited)):
                sources[url] = result
        for url, r in sources.items():
            d, s = cited[url]
            if r["state"] == "dead":
                rep.add("link-dead", "fail", f"The link {url} does not open ({r['reason']}). "
                        "Fix the URL or remove the citation.", where(d, s), url, idea=33)
            elif r["state"] == "refused":
                rep.add("link-refused", "skip", f"{url} refused an automated check ({r['reason']}), so it "
                        "could not be verified. Open it by hand.", where(d, s), url, idea=33)
            elif r["state"] == "soft404":
                rep.add("link-soft-404", "warn", f"{url} opens but looks like a missing page: {r['reason']}.",
                        where(d, s), url, idea=33)
            elif r["state"] == "unreadable":
                rep.add("source-unreadable", "skip", f"{url} is not text ({r['reason']}); quotes and figures "
                        "cited to it were not checked.", where(d, s), url, idea=34)
        for rule, bad in (("link-dead", "dead"), ("link-soft-404", "soft404")):
            if not any(r["state"] == bad for r in sources.values()):
                rep.add(rule, "pass", f"{len(sources)} cited link(s) checked, none flagged.", idea=33)
        for r in sources.values():
            if r["state"] == "ok":
                r["norm"] = norm(r["text"])
                r["pct"], r["nums"] = source_numbers(r["text"])
        check_sources(docs, sources, rep, where)

    claims = 0
    for d in docs:
        for block in d.blocks:
            if any(s.cites for s in block):
                continue
            own = bool(OWN.search(" ".join(s.clean for s in block)))
            for s in block:
                kinds = claim_kinds(s.clean, own)
                if kinds:
                    claims += 1
                    rep.add("claim-uncited", "warn", f"This sentence makes a {' / '.join(kinds)} claim but "
                            "neither it nor its paragraph cites a source.", where(d, s), s.clean, idea=41)
    if not claims:
        rep.add("claim-uncited", "pass", "Every statistic, superlative and research claim is cited.", idea=41)
    for rule, idea in (("citation-missing-target", 33), ("reference-unused", 33)):
        if not any(f["check"] == rule and f["status"] != "pass" for f in rep.findings):
            rep.add(rule, "pass", "No problems found.", idea=idea)


def check_sources(docs, sources, rep, where):
    flagged = {"quote-not-in-source": 0, "figure-not-in-source": 0}
    for d in docs:
        for block in d.blocks:
            for s in block:
                urls = [u for u in {url_of(d, c) for c in s.cites} if u in sources]
                read = [sources[u] for u in urls if sources[u]["state"] == "ok"]
                if not read:
                    continue
                for q in re.findall(r'"([^"]+)"|“([^”]+)”', s.clean):
                    quote = q[0] or q[1]
                    if len(re.findall(r"\w+", re.sub(r"\.{3}|…", " ", quote))) < 6:
                        continue
                    if any(quote_in(quote, r["norm"]) for r in read):
                        continue
                    flagged["quote-not-in-source"] += 1
                    if len(read) == len(urls):
                        rep.add("quote-not-in-source", "fail", "This quoted passage does not appear in the "
                                "cited source. Check the wording or the link.", where(d, s), quote, idea=34)
                    else:
                        rep.add("quote-not-in-source", "skip", "This quote is not in the readable cited "
                                "source(s), but another cited source could not be read.", where(d, s), quote, idea=34)
                for shown, kind, val in figures(s.clean):
                    if kind not in ("pct", "cur", "mult", "unit"):
                        continue
                    if any(val in (r["pct"] if kind == "pct" else r["nums"]) for r in read):
                        continue
                    flagged["figure-not-in-source"] += 1
                    rep.add("figure-not-in-source", "warn", f"The figure '{shown}' is not in the cited "
                            "source. It may be rephrased there, or wrong.", where(d, s), s.clean, idea=34)
    for rule, n in flagged.items():
        if not n:
            rep.add(rule, "pass", "Every quote/figure next to a citation was found in its source.", idea=34)


def main():
    ap = argparse.ArgumentParser(description="Check a report's citations: do links open, do sources "
                                 "back the quotes and figures, are claims cited?")
    ap.add_argument("reports", nargs="+", help="report files (.md, .html, .txt)")
    ap.add_argument("--offline", action="store_true", help="skip every fetch; run only the structural rules")
    ap.add_argument("--timeout", type=float, default=10.0, help="seconds per request (default 10)")
    ap.add_argument("--workers", type=int, default=8, help="parallel fetches (default 8)")
    _report.base_args(ap, "cite-audit-report")
    args = ap.parse_args()
    for p in args.reports:
        if not Path(p).is_file():
            _report.cannot_run(f"not a file: {p}")
        if Path(p).suffix.lower() not in (".md", ".markdown", ".html", ".htm", ".txt"):
            _report.cannot_run(f"unsupported report type (use .md, .html or .txt): {p}")
    rep = _report.Report("cite_audit", ", ".join(Path(p).name for p in args.reports), quiet=args.quiet)
    audit([load(p) for p in args.reports], rep, args)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
