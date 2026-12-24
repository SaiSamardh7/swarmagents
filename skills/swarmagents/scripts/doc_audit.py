#!/usr/bin/env python3
"""Find internal inconsistencies in Markdown documents: broken cross-references,
tables whose totals do not add up, figures that contradict each other, and
mixed dates, currencies, units or abbreviation definitions.

Fenced code blocks, front matter and inline code are ignored everywhere. Every
finding's location is `file:line`.

Rules (check id | idea # | status):
  toc-missing-heading, broken-anchor, broken-section-ref          | 36 | fail
  heading-not-in-toc, heading-level-skip, duplicate-heading       | 36 | warn
  table-total-mismatch                                            | 37 | fail
  percent-column-sum, table-row-shape                             | 37 | warn
  figure-contradiction                                            | 35 | warn
  mixed-date-format, ambiguous-date, mixed-currency-notation,
  mixed-units, term-defined-twice                                 | 42 | warn

Does NOT cover: setext headings (underlined with === or ---), indented code
blocks, HTML tables, links to other files, figures that span line breaks,
quantities phrased in ways other than "<noun> of/was/is <value>" or
"<number> <plural noun>", or any judgement about whether a number is true.
Totals are only failed beyond the rounding the cells themselves show, so an
off-by-one in whole-number cells can pass. Figure and unit checks are
heuristics: they warn, never fail.

Usage:
    python3 scripts/doc_audit.py report.md
    python3 scripts/doc_audit.py docs/*.md --strict       # exit 1 on any fail
    python3 scripts/doc_audit.py spec.md -o out/ --quiet

Output: a live line per finding, <out>/index.html and <out>/results.json
(check-results v1). Exit codes: 0 finished, 1 --strict with a fail, 2 cannot run.
"""
import argparse
import math
import re
import sys
import urllib.parse
from collections import namedtuple
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

TOOL = "doc_audit"
FENCE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
INLINE_CODE = re.compile(r"(`+)(.+?)\1")
HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
Head = namedtuple("Head", "i level text slug num")
Num = namedtuple("Num", "value half mult suffix cur")


def plain(text):
    """Heading/entry text without link syntax, emphasis marks or code ticks."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"[*`]", "", text).strip()


def slugify(text):
    return re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")


def norm(text):
    text = re.sub(r"^\d{1,2}(?:\.\d+)*\.?\s+", "", plain(text))
    return re.sub(r"\W+", " ", text.lower()).strip()


class Doc:
    def __init__(self, path):
        self.path = str(path)
        self.raw = Path(path).read_text(encoding="utf-8").splitlines()
        self.code = [False] * len(self.raw)
        if self.raw and self.raw[0].strip() == "---":
            for j in range(1, len(self.raw)):
                if self.raw[j].strip() in ("---", "..."):
                    self.code[:j + 1] = [True] * (j + 1)
                    break
        fence = None
        for i, line in enumerate(self.raw):
            if self.code[i]:
                continue
            m = FENCE.match(line)
            if fence:
                self.code[i] = True
                if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) \
                        and set(line.strip()) == {fence[0]}:
                    fence = None
            elif m:
                fence, self.code[i] = m.group(1), True
        self.clean = ["" if c else INLINE_CODE.sub(lambda m: " " * len(m.group()), s)
                      for s, c in zip(self.raw, self.code)]
        self.heads, seen = [], {}
        for i, line in enumerate(self.raw):
            m = None if self.code[i] else HEADING.match(line)
            if m:
                text = plain(m.group(2))
                base = slugify(text)
                n = seen.get(base, 0)
                seen[base] = n + 1
                num = re.match(r"^(\d{1,2}(?:\.\d+)*)\.?\s+\S", text)
                self.heads.append(Head(i, len(m.group(1)), text, base if not n else f"{base}-{n}",
                                       num.group(1) if num else None))
        self.head_lines = {h.i for h in self.heads}
        self.found = []

    def flag(self, check, status, i, message, idea):
        self.found.append((i, check, status, message, self.raw[i].strip(), idea))


# ---------- numbers and tables ----------

_CUR = re.compile(r"^(?:US\$|[$€£¥]|USD|EUR|GBP)\s*", re.I)
_NUM = re.compile(r"^(\d[\d,]*(?:\.\d+)?|\.\d+)\s*(%|bn|billion|million|thousand|[kmb])?$", re.I)
_MULT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9}


def parse_num(text):
    """Parse '$1,200', '(3.5%)', '4.2M', '-7' ...; None when the text is not one number."""
    s, neg = re.sub(r"[*_]", "", text).strip(), False
    if s.startswith("(") and s.endswith(")"):
        s, neg = s[1:-1].strip(), True

    def sign(s, neg):
        if s[:1] in ("-", "−", "–"):
            return s[1:].strip(), True
        return (s[1:].strip(), neg) if s[:1] == "+" else (s, neg)
    s, neg = sign(s, neg)
    cur = _CUR.match(s)
    s = s[cur.end():] if cur else s
    s, neg = sign(s, neg)
    m = _NUM.match(s)
    if not m:
        return None
    digits, suffix = m.group(1), (m.group(2) or "").lower()
    mult = _MULT.get(suffix, 1)
    decimals = len(digits.split(".")[1]) if "." in digits else 0
    value = float(digits.replace(",", "")) * mult
    return Num(-value if neg else value, 0.5 * 10 ** -decimals * mult, mult, suffix, bool(cur))


def split_cells(line):
    s = line.strip()
    s = s[1:] if s.startswith("|") else s
    s = s[:-1] if s.endswith("|") and not s.endswith("\\|") else s
    return [c.strip() for c in re.split(r"(?<!\\)\|", s)]


def find_tables(doc):
    """[(header_index, header_cells, [(index, cells)])] for each pipe table."""
    sep = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
    out, i = [], 0
    while i < len(doc.clean) - 1:
        if "|" in doc.clean[i] and "|" in doc.clean[i + 1] and sep.match(doc.clean[i + 1]):
            rows, j = [], i + 2
            while j < len(doc.clean) and doc.clean[j].strip() and "|" in doc.clean[j]:
                rows.append((j, split_cells(doc.clean[j])))
                j += 1
            out.append((i, split_cells(doc.clean[i]), rows))
            i = j
        else:
            i += 1
    return out


def total_kind(label):
    m = re.fullmatch(r"(grand\s+total|sub-?total|total|sum)\s*(\(.*\))?:?",
                     re.sub(r"[*_]", "", label).strip(), re.I)
    return None if not m else ("sub" if m.group(1).lower().startswith("sub") else "total")


def check_tables(doc):
    for hi, header, rows in find_tables(doc):
        for i, cells in rows:
            if len(cells) != len(header):
                doc.flag("table-row-shape", "warn", i,
                         f"This row has {len(cells)} cells but the table header has {len(header)}.", 37)
        block, subs = [], []
        for i, cells in rows:
            kind = total_kind(cells[0]) if cells else None
            if not kind:
                block.append((i, cells))
                continue
            members = block if kind == "sub" else subs + block
            subs = subs + [(i, cells)] if kind == "sub" else []
            block = []
            if len(members) >= 2:
                check_total_row(doc, header, i, cells, members)
        check_percent_columns(doc, hi, header, rows)


def check_total_row(doc, header, i, cells, members):
    for j in range(1, len(cells)):
        total = parse_num(cells[j])
        if total is None:
            continue
        nums = []
        for _, mc in members:
            cell = mc[j] if j < len(mc) else "?"
            nums.append(Num(0, 0, 1, "", False) if cell in ("", "-", "—", "–") else parse_num(cell))
        if any(n is None or (n.suffix == "%") != (total.suffix == "%") for n in nums):
            continue
        s = sum(n.value for n in nums)
        if abs(s - total.value) > total.half + sum(n.half for n in nums) + 1e-9 * max(1.0, abs(s)):
            name = header[j] if j < len(header) else f"column {j + 1}"
            places = max(_places(n) for n in nums + [total])
            shown = f"{s / total.mult:,.{places}f}{total.suffix.upper()}"
            doc.flag("table-total-mismatch", "fail", i,
                     f"The total in column '{name}' is {cells[j]}, but the rows above add up to {shown}.", 37)


def _places(n):
    return round(-math.log10(n.half * 2 / n.mult)) if n.half else 0


def check_percent_columns(doc, hi, header, rows):
    about = re.compile(r"breakdown|share|split|distribution|composition|proportion|\bmix\b|allocation", re.I)
    above = [doc.raw[k] for k in range(max(0, hi - 3), hi)]
    prior = [h.text for h in doc.heads if h.i < hi][-1:]
    context = " ".join(above + prior)
    data = [(i, c) for i, c in rows if not (c and total_kind(c[0]))]
    for j in range(1, len(header)):
        nums = [parse_num(c[j]) if j < len(c) else None for _, c in data]
        if len(nums) < 2 or any(n is None or n.suffix != "%" for n in nums):
            continue
        if not (about.search(header[j]) or about.search(context)):
            continue
        s = sum(n.value for n in nums)
        if abs(s - 100) > sum(n.half for n in nums) + 1e-9:
            doc.flag("percent-column-sum", "warn", hi,
                     f"The '{header[j]}' percentages add up to {s:g}%, not 100%.", 37)


# ---------- structure and cross-references ----------

def check_headings(doc):
    stack, prev, seen = [], None, set()
    for h in doc.heads:
        if prev and h.level > prev.level + 1:
            doc.flag("heading-level-skip", "warn", h.i,
                     f"This h{h.level} heading follows an h{prev.level} with no h{prev.level + 1} between them.", 36)
        while stack and stack[-1].level >= h.level:
            stack.pop()
        key = (h.level, norm(h.text), tuple(p.text for p in stack))
        if key in seen:
            doc.flag("duplicate-heading", "warn", h.i,
                     f"Another heading at this level under the same parent is also titled '{h.text}'.", 36)
        seen.add(key)
        stack.append(h)
        prev = h


def check_toc(doc):
    """Returns (lines handled by the TOC checks, lines inside the TOC)."""
    toc = next((h for h in doc.heads if re.fullmatch(r"(table of )?contents", h.text, re.I)), None)
    if not toc:
        return set(), set()
    end = next((h.i for h in doc.heads if h.i > toc.i), len(doc.raw))
    slugs = {h.slug: h for h in doc.heads}
    by_text = {norm(h.text): h for h in doc.heads if h is not toc}
    matched, handled = set(), set()
    for i in range(toc.i + 1, end):
        m = None if doc.code[i] else re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.+)$", doc.raw[i])
        if not m:
            continue
        link = re.match(r"\[([^\]]+)\]\(([^)]*)\)", m.group(1))
        text = plain(link.group(1) if link else m.group(1))
        anchor = urllib.parse.unquote(link.group(2)[1:]).lower() if link and link.group(2).startswith("#") else None
        target = slugs.get(anchor) if anchor else None
        target = target or by_text.get(norm(text))
        if target:
            matched.add(target)
        else:
            handled.add(i)
            doc.flag("toc-missing-heading", "fail", i,
                     f"The table of contents lists '{text}' but no heading has that title.", 36)
    levels = {h.level for h in matched}
    listed = {norm(h.text) for h in matched}
    for h in doc.heads:
        if h is not toc and h.level in levels and h not in matched and norm(h.text) not in listed:
            doc.flag("heading-not-in-toc", "warn", h.i,
                     f"The heading '{h.text}' is missing from the table of contents.", 36)
    return handled, set(range(toc.i, end))


def check_anchors(doc, handled):
    slugs = {h.slug for h in doc.heads} | {"", "top"}  # "#" and "#top" always work in a browser
    for line in doc.raw:  # ids and names defined in HTML are valid targets too
        slugs.update(a.lower() for a in re.findall(r"""\b(?:id|name)\s*=\s*["']([^"']+)["']""", line))
    for i, line in enumerate(doc.clean):
        for m in re.finditer(r"\[[^\]]*\]\(#([^)\s]*)\)", line):
            if i not in handled and urllib.parse.unquote(m.group(1)).lower() not in slugs:
                doc.flag("broken-anchor", "fail", i,
                         f"The link to #{m.group(1)} does not match any heading in this document.", 36)


def check_refs(doc, toc_lines):
    nums = {h.num for h in doc.heads if h.num}
    appendices = {m.group(1) for h in doc.heads if (m := re.match(r"Appendix\s+([A-Z0-9]+)\b", h.text))}
    captions, spans = {"Figure": set(), "Table": set()}, set()
    cap = re.compile(r"(?:^[\s>*_|]*|!\[)(Figure|Table)\s+(\d+)(?=\s*[:.—–-]|[^\]]*\])")
    for h in doc.heads:
        m = re.match(r"(Figure|Table)\s+(\d+)\b", h.text)
        if m:
            captions[m.group(1)].add(m.group(2))
    for i, line in enumerate(doc.clean):
        m = cap.search(line)
        if m and i not in doc.head_lines:
            captions[m.group(1)].add(m.group(2))
            spans.add((i, m.start(1)))
    for i, line in enumerate(doc.clean):
        if i in doc.head_lines or i in toc_lines:
            continue
        for m in re.finditer(r"\b[Ss]ections?\s+(\d+(?:\.\d+)*)(?![\d.]*\d)", line):
            ref, after, before = m.group(1), line[m.end():], line[:m.start()]
            if (re.match(r"\s+of\s+(?:the\s+|[A-Z])", after)
                    or re.search(r"(?:Act|Statute|Title|Code|Law|Regulations?|U\.?S\.?C\.?)[\s,]*$", before)):
                continue  # a section of some other work
            if nums and ref not in nums and not any(n.startswith(ref + ".") for n in nums):
                status = "warn" if re.match(r"\s+of\b", after) else "fail"
                doc.flag("broken-section-ref", status, i, f"Section {ref} is referenced but no heading is numbered {ref}.", 36)
        for m in re.finditer(r"\b(Figure|Table)\s+(\d+)\b", line):
            if captions[m.group(1)] and m.group(2) not in captions[m.group(1)] and (i, m.start()) not in spans:
                doc.flag("broken-section-ref", "fail", i,
                         f"{m.group(1)} {m.group(2)} is referenced but no caption with that number exists.", 36)
        for m in re.finditer(r"\bAppendix\s+([A-Z])\b", line):
            if appendices and m.group(1) not in appendices:
                doc.flag("broken-section-ref", "fail", i, f"Appendix {m.group(1)} is referenced but no such appendix heading exists.", 36)


# ---------- contradictory figures ----------

_VALUE = (r"(?:(?:US\$|[$€£])\s?\d[\d,]*(?:\.\d+)?\s?(?:[KMB]\b|million\b|billion\b|bn\b)?"
          r"|\d[\d,]*(?:\.\d+)?\s?%)")
_PHRASE = re.compile(r"((?:[A-Za-z][\w'’-]*\s+){0,2}?[A-Za-z][\w'’-]*)\s+"
                     r"(?:of|was|were|is|are|reached|totaled|totalled|hit|stood at|came to|amounted to|equals?)\s+"
                     r"(?:about\s+|approximately\s+|roughly\s+|around\s+|only\s+)?(" + _VALUE + ")")
_COUNT = re.compile(r"(?<![\w$€£.,])(\d{1,3}(?:,\d{3})+|\d{3,})(?![\d,.]*\d)\s+([a-z]{3,}s)\b")
_STOP = set("the a an our its their this that these those total overall which and or but also in on for with "
            "by from to as at we it".split())
_GENERIC = set("it this that which there what result figure number amount value total one both all most each".split())
_NOT_COUNTED = set("days hours minutes seconds weeks months years times lines words pages ms".split())
_CONTRAST = re.compile(r"\b(from|versus|vs|compared|grew|rose|fell|dropped|increased|decreased|up|down|"
                       r"growth|than|between)\b", re.I)
_PERIOD = re.compile(
    r"\b(?:(?:19|20)\d\d|Q[1-4]|FY\s?\d{2,4}|H[12]|(?:last|this|next|previous|prior|current|past|same)\s+"
    r"(?:year|quarter|month|week|day|period)|January|February|March|April|June|July|August|September|October|"
    r"November|December|Sept?|May(?=\s+\d)|annual(?:ly)?|monthly|quarterly|weekly|daily|yearly|projected|"
    r"forecast(?:ed)?|target(?:ed)?|budget(?:ed)?|expected|estimated|average|median|peak|minimum|maximum|"
    r"baseline|previously|formerly|currently|now|then)\b", re.I)
_REGION = re.compile(r"\b(?i:in|for|across|within|from|at|by)\s+(?:the\s+)?([A-Z][\w&-]*(?:\s+[A-Z][\w&-]*)*)")


def _qualifiers(text):
    """Period, region and scope words in `text`: what makes two figures legitimately differ."""
    return {m.group().lower() for m in _PERIOD.finditer(text)} | {m.group(1).lower() for m in _REGION.finditer(text)}


def _quantities(clause):
    """(noun, value text, modifier words) for each named quantity in a clause."""
    found = []
    for m in _PHRASE.finditer(clause):
        words = [w.lower().rstrip("'’s").rstrip("'’") for w in m.group(1).split()]
        head = words[-1]
        if head not in _GENERIC and head not in _STOP:
            found.append((head, m.group(2), {w for w in words[:-1] if w not in _STOP}))
    for m in _COUNT.finditer(clause):
        value = m.group(1)
        if not (1900 <= int(value.replace(",", "")) <= 2100 and "," not in value) and m.group(2) not in _NOT_COUNTED:
            found.append((m.group(2), value, set()))
    return found


def check_figures(doc):
    mentions, heading_scope = {}, set()
    for i, line in enumerate(doc.clean):
        if i in doc.head_lines:
            heading_scope = {m.group().lower() for m in _PERIOD.finditer(line)}
            continue
        if "|" in line or not line.strip():
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", re.sub(r"^\s*(?:[-*+>]|\d+[.)])\s+", "", line)):
            if _CONTRAST.search(sentence):
                continue
            whole = _qualifiers(sentence)
            for clause in re.split(r";\s+|,\s+|\s+(?:and|but|while|whereas)\s+", sentence):
                scope = (_qualifiers(clause) or whole) | heading_scope
                for head, text, mods in _quantities(clause):
                    n = parse_num(text.replace("US$", "$"))
                    if n:
                        kind = "pct" if n.suffix == "%" else "money" if n.cur else "count"
                        mentions.setdefault((head, kind), []).append((i, n, frozenset(scope | mods), text))
    for (head, kind), items in mentions.items():
        for k, (i, n, scope, text) in enumerate(items):
            clash = next((o for o in items[:k] if o[2] == scope
                          and abs(o[1].value - n.value) > max(o[1].half, n.half)), None)
            if clash:
                doc.flag("figure-contradiction", "warn", i,
                         f"'{head}' is given as {text.strip()} here but as {clash[3].strip()} on line {clash[0] + 1}, "
                         f"with no different period or scope to explain it.", 35)
                break


# ---------- dates, currency, units, definitions ----------

_MONTH = ("January|February|March|April|May|June|July|August|September|October|November|December|"
          "Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec")
_DATES = {
    "2026-03-04": r"\b\d{4}-\d{2}-\d{2}\b",
    "03/04/2026": r"\b\d{1,2}[/.]\d{1,2}[/.]\d{4}\b",
    "4 March 2026": rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{_MONTH})\.?,?\s+\d{{4}}\b",
    "March 4, 2026": rf"\b(?:{_MONTH})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b",
}


def check_dates(doc):
    seen = []
    for i, line in enumerate(doc.clean):
        for style, pattern in _DATES.items():
            for m in re.finditer(pattern, line):
                seen.append((i, m.start(), style, m.group()))
                a = re.match(r"(\d{1,2})[/.](\d{1,2})[/.]\d{4}$", m.group())
                if style == "03/04/2026" and a and int(a.group(1)) <= 12 and int(a.group(2)) <= 12 \
                        and a.group(1) != a.group(2):
                    doc.flag("ambiguous-date", "warn", i,
                             f"{m.group()} reads as a different date in the US (month first) than elsewhere; "
                             "write it as 2026-03-04 or spell the month.", 42)
    seen.sort()
    styles = {s for _, _, s, _ in seen}
    if len(styles) > 1:
        first = seen[0][2]
        other = next(d for d in seen if d[2] != first)
        examples = {}
        for _, _, style, text in seen:
            examples.setdefault(style, text)
        doc.flag("mixed-date-format", "warn", other[0],
                 f"Dates appear in {len(styles)} formats ({', '.join(examples[s] for s in sorted(styles))}); "
                 f"{other[3]} is one format but line {seen[0][0] + 1} has {seen[0][3]} in another. Pick one.", 42)


_CURRENCIES = {
    "dollar": {"$5": r"(?<![A-Za-z])\$\s?\d", "US$5": r"\bUS\$\s?\d", "USD 5": r"\bUSD\s?\d|\d\s?USD\b",
               "5 dollars": r"\b\d[\d,.]*\s?(?:[KMB]|million|billion)?\s+(?:US\s+)?dollars?\b"},
    "euro": {"€5": r"€\s?\d|\d\s?€", "EUR 5": r"\bEUR\s?\d|\d\s?EUR\b", "5 euros": r"\b\d[\d,.]*\s+euros?\b"},
    "pound": {"£5": r"£\s?\d", "GBP 5": r"\bGBP\s?\d|\d\s?GBP\b"},
}


def check_currency(doc):
    for name, notations in _CURRENCIES.items():
        seen = sorted((i, m.start(), label) for i, line in enumerate(doc.clean)
                      for label, pat in notations.items() for m in re.finditer(pat, line))
        used = {s[2] for s in seen}
        if len(used) > 1:
            other = next(s for s in seen if s[2] != seen[0][2])
            doc.flag("mixed-currency-notation", "warn", other[0],
                     f"The {name} is written as {other[2]} here and as {seen[0][2]} on line {seen[0][0] + 1}. "
                     f"Notations used: {', '.join(sorted(used))}.", 42)


_UNITS = {
    "distance": (r"km|kilomet(?:er|re)s?|cm|centimet(?:er|re)s?|meters?|metres?",
                 r"miles?|mi|ft|feet|foot|inch(?:es)?|yards?|yd"),
    "weight": (r"kg|kilograms?|tonnes?", r"lbs?|oz|ounces?"),
    "temperature": (r"°\s?C|℃|degrees?\s+Celsius", r"°\s?F|℉|degrees?\s+Fahrenheit"),
    "volume": (r"liters?|litres?|ml|mL", r"gallons?|gal|pints?|quarts?|fl\.?\s?oz"),
}


def check_units(doc):
    for kind, (metric, imperial) in _UNITS.items():
        seen = []
        for i, line in enumerate(doc.clean):
            for system, units in (("metric", metric), ("imperial", imperial)):
                for m in re.finditer(rf"(?<![\w.])\d[\d,.]*\s?(?:{units})(?!\w)", line):
                    if not re.search(r"\(\s*(?:[~≈]|about |approx\.? |roughly )?\s*$", line[:m.start()]):
                        seen.append((i, m.start(), system))
        seen.sort()
        other = next((s for s in seen if seen and s[2] != seen[0][2]), None)
        if other:
            doc.flag("mixed-units", "warn", other[0],
                     f"The document gives {kind} in both metric and imperial units ({other[2]} here, "
                     f"{seen[0][2]} on line {seen[0][0] + 1}) without one being a parenthetical conversion.", 42)


_SMALL = {"of", "and", "the", "for", "a", "an", "in", "to", "on"}


def _initials(words, abbr):
    return "".join(w[0] for w in words if w.lower() not in _SMALL).upper() == abbr


def check_terms(doc):
    defs = {}
    for i, line in enumerate(doc.clean):
        for m in re.finditer(r"\b([A-Z]{2,10})s?\s*\(([^()]{3,80})\)", line):
            words = re.findall(r"[A-Za-z][\w-]*", m.group(2))
            if _initials(words, m.group(1)):
                defs.setdefault(m.group(1), []).append((i, " ".join(w.lower() for w in words)))
        for m in re.finditer(r"\(([A-Z]{2,10})s?\)", line):
            before = re.findall(r"[A-Za-z][\w-]*", line[:m.start()])
            for n in range(1, min(len(before), 8) + 1):
                if _initials(before[-n:], m.group(1)):
                    defs.setdefault(m.group(1), []).append((i, " ".join(w.lower() for w in before[-n:])))
                    break
    for abbr, items in defs.items():
        first = items[0]
        other = next((d for d in items if d[1] != first[1]), None)
        if other:
            doc.flag("term-defined-twice", "warn", other[0],
                     f"{abbr} is expanded as '{other[1]}' here but as '{first[1]}' on line {first[0] + 1}.", 42)


def audit(doc):
    check_headings(doc)
    handled, toc_lines = check_toc(doc)
    check_anchors(doc, handled)
    check_refs(doc, toc_lines)
    check_tables(doc)
    for check in (check_figures, check_dates, check_currency, check_units, check_terms):
        check(doc)
    return sorted(doc.found)


def main():
    ap = argparse.ArgumentParser(description="Audit Markdown documents for internal inconsistencies.")
    ap.add_argument("docs", nargs="+", metavar="doc.md", help="Markdown (or plain text) files to audit")
    _report.base_args(ap, "doc-audit-report")
    args = ap.parse_args()
    docs = []
    for name in args.docs:
        try:
            docs.append(Doc(name))
        except (OSError, UnicodeDecodeError) as err:
            _report.cannot_run(f"cannot read {name}: {err}")
    rep = _report.Report(TOOL, ", ".join(args.docs), quiet=args.quiet)
    for doc in docs:
        findings = audit(doc)
        for i, check, status, message, evidence, idea in findings:
            rep.add(check, status, message, f"{doc.path}:{i + 1}", evidence, idea=idea)
        if not findings:
            rep.add("doc-consistency", "pass", "No internal inconsistencies found.", doc.path)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
