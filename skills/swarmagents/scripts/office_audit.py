#!/usr/bin/env python3
"""Audit spreadsheets (.xlsx), CSV data and slide decks (.pptx) for numbers that do not add up.

Reads .xlsx and .pptx directly with zipfile + ElementTree (no openpyxl or python-pptx).
Locations are `file!Sheet!A1` for cells, `file!slide N` for slides, `report.md:LINE` for
report statements.

Spreadsheet rules (check id | idea # | status):
  formula-error                       | 39 | fail  cached value is #REF!, #DIV/0!, #VALUE!, #NAME?, #N/A, #NUM!, #NULL!
  total-mismatch                      | 39 | fail  a typed-in total differs from the cells it sits under or beside
  hardcoded-total                     | 39 | warn  a typed-in number in a Total/Sum/Subtotal row or column whose
                                                   neighbouring totals are formulas
  inconsistent-formula                | 39 | warn  one formula breaks the pattern of its neighbours (compared in R1C1 form;
                                                   only a cell in the middle of a run, so seed and total rows stay quiet)
  number-stored-as-text               | 39 | warn  text such as "30" inside a numeric column (leading-zero codes are ignored)
  formula-refs-empty                  | 39 | warn  a formula reads cells that are all empty
  stale-cached-value                  | 38 | fail  the saved result differs from recomputing the formula
  formula-not-evaluated, no-cached-values | 38 | skip  grouped per sheet: what could not be re-run, and why
Re-running supports SUM, AVERAGE, COUNT, COUNTA, MIN, MAX, ROUND and + - * / ^ over cell
references and ranges, on the same sheet or another sheet by name. Inputs are the cells' cached
values, so one stale cell does not make every cell that depends on it look stale.

Report rule (needs --report and a .csv, or the first sheet of an .xlsx, as the data):
  reported-stat-not-reproducible      | 38 | warn  the report states "N rows/records/responses", or a total, average,
                                                   minimum or maximum for a column named in the same sentence, and the
                                                   data gives a different number
Only statements tied to a column by name are checked, to the precision the report states. Free-form
analysis claims (trends, medians, group comparisons, percentages of a subset) are out of scope.

Slide rules (.pptx; the figure rule needs --source doc.md or doc.txt):
  slide-figure-not-in-source          | 40 | warn  a percentage, currency amount, number with a unit, or number of three or
                                                   more digits on a slide (or in its notes) that is not in the source.
                                                   4,200 = 4200, $4.2M = 4.2 million, 12% = 12 percent. Four-digit years
                                                   are ignored; a rounded slide figure matches a more precise source figure.
  slide-title-duplicate               | 40 | warn  two slides share a title
  slide-empty                         | 40 | warn  a slide with no text, picture, table or chart
Speaker notes are scanned too and the message says "speaker notes".

Untrusted files: an archive is refused (file-unreadable, skip, with the reason) when it has more than
2,000 members, a member declares more than 50 MB uncompressed, or the members together declare more than
200 MB. The same limits are enforced while reading (at most cap+1 bytes of a member are decompressed).
An XML part containing a DOCTYPE or ENTITY declaration is refused before parsing: Office files never
need one. Nothing is extracted to disk; member names are only looked up inside the archive.

Does NOT cover: formatting or number formats, named ranges, structured table references, array
formulas, macros, charts, hidden sheets, date serials, merged-cell layouts, a total whose
operands are not directly above or beside it, and whether a figure is true, only whether it
matches the source. Heuristics that can misfire: a typed total that is really price x quantity is
accepted when it equals the product of the cells beside it; a column's top cell is treated as a
header and never flagged as text-number.

Usage:
    python3 scripts/office_audit.py budget.xlsx
    python3 scripts/office_audit.py data.csv --report summary.md
    python3 scripts/office_audit.py deck.pptx --source brief.md --strict
    python3 scripts/office_audit.py a.xlsx deck.pptx --source brief.md -o out/ --quiet

Output: a live line per finding, <out>/index.html and <out>/results.json (check-results v1).
Exit codes: 0 finished, 1 --strict with a fail, 2 cannot run (missing or unsupported file).
"""
import argparse
import csv
import posixpath
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter, namedtuple
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _report  # noqa: E402

MAX_MEMBERS = 2000
MAX_MEMBER = 50 * 1024 * 1024
MAX_TOTAL = 200 * 1024 * 1024
DTD = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)", re.I)


class UnsafeFile(Exception):
    """An archive or XML part that breaks a limit meant for untrusted files."""


def open_zip(path):
    """Open an archive after checking its directory against the member-count and size limits."""
    z = zipfile.ZipFile(path)
    infos = z.infolist()
    if len(infos) > MAX_MEMBERS:
        raise UnsafeFile(f"the archive has too many members ({len(infos)}; the limit is {MAX_MEMBERS})")
    if any(i.file_size > MAX_MEMBER for i in infos):
        raise UnsafeFile(f"a member declares a size too large to read (limit {MAX_MEMBER // 2**20} MB each)")
    if sum(i.file_size for i in infos) > MAX_TOTAL:
        raise UnsafeFile(f"the archive's declared size is too large to read (limit {MAX_TOTAL // 2**20} MB in total)")
    z.read_total = 0
    return z


def read_part(z, name):
    """The bytes of one member, read at most MAX_MEMBER+1 bytes and counted against MAX_TOTAL."""
    with z.open(name) as f:
        data = f.read(MAX_MEMBER + 1)
    z.read_total = getattr(z, "read_total", 0) + len(data)
    if len(data) > MAX_MEMBER or z.read_total > MAX_TOTAL:
        raise UnsafeFile(f"{name} expands past the size limit (too large to read)")
    return data


def read_xml(z, name):
    data = read_part(z, name)
    if DTD.search(data.replace(b"\x00", b"")):  # also catches UTF-16 text
        raise UnsafeFile(f"{name} contains a DOCTYPE or ENTITY declaration, which Office files never need")
    return ET.fromstring(data)

TOOL = "office_audit"
REL_ID = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
ERRORS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!")
TOTAL = re.compile(r"^\s*(?:grand\s+|sub-?\s*)?(?:total|sum)s?\b", re.I)  # row labels: "Total revenue"
TOTAL_HEADER = re.compile(r"^\s*(?:grand\s+|sub-?\s*)?(?:total|sum)s?\s*:?\s*$", re.I)  # column headers: only "Total"
Cell = namedtuple("Cell", "ref row col kind value raw formula")  # kind: num str err bool empty
Sheet = namedtuple("Sheet", "name cells")
Slide = namedtuple("Slide", "n title text notes has_media")


# ---------- A1 references and formula text ----------

def col_num(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def col_name(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


REF_SRC = (r"(?<![\w.$])(?:(?P<sheet>'(?:[^']|'')+'|[A-Za-z_][\w.]*)!)?"
           r"(?P<c1d>\$?)(?P<c1>[A-Z]{1,3})(?P<r1d>\$?)(?P<r1>\d+)"
           r"(?::(?P<c2d>\$?)(?P<c2>[A-Z]{1,3})(?P<r2d>\$?)(?P<r2>\d+))?(?![\w(])")
REF = re.compile(REF_SRC)
STRING = re.compile(r'("(?:[^"]|"")*")')


def map_refs(formula, fn):
    """Apply fn to every cell reference outside string literals."""
    parts = STRING.split(formula)
    return "".join(p if i % 2 else REF.sub(fn, p) for i, p in enumerate(parts))


def _prefix(m):
    return m["sheet"] + "!" if m["sheet"] else ""


def shift(formula, dr, dc):
    """Move the relative parts of every reference (used to expand shared formulas)."""
    def end(c, cd, r, rd):
        return f"{cd}{col_name(col_num(c) + (0 if cd else dc))}{rd}{int(r) + (0 if rd else dr)}"

    def fn(m):
        out = _prefix(m) + end(m["c1"], m["c1d"], m["r1"], m["r1d"])
        return out + (":" + end(m["c2"], m["c2d"], m["r2"], m["r2d"]) if m["c2"] else "")
    return map_refs(formula, fn)


def relative(formula, row, col):
    """The formula in R1C1 form, so copies of one formula compare equal."""
    def end(c, cd, r, rd):
        cn = col_num(c)
        return (f"R{r}" if rd else f"R[{int(r) - row}]") + (f"C{cn}" if cd else f"C[{cn - col}]")

    def fn(m):
        out = _prefix(m) + end(m["c1"], m["c1d"], m["r1"], m["r1d"])
        return out + (":" + end(m["c2"], m["c2d"], m["r2"], m["r2d"]) if m["c2"] else "")
    return map_refs(formula, fn)


def ref_boxes(formula):
    """(sheet name or None, r1, c1, r2, c2) for each reference in a formula."""
    for part in STRING.split(formula)[::2]:
        for m in REF.finditer(part):
            r1, c1 = int(m["r1"]), col_num(m["c1"])
            r2, c2 = (int(m["r2"]), col_num(m["c2"])) if m["c2"] else (r1, c1)
            sheet = m["sheet"].strip("'").replace("''", "'") if m["sheet"] else None
            yield sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


def split_ref(ref):
    m = re.match(r"([A-Z]+)(\d+)$", ref)
    return int(m.group(2)), col_num(m.group(1))


# ---------- reading xlsx ----------

def read_rels(z, part):
    """{rel id: (type, resolved part name)} for the relationships of `part`."""
    folder, base = posixpath.split(part)
    rels = posixpath.join(folder, "_rels", base + ".rels")
    out = {}
    if rels in z.namelist():
        for r in read_xml(z, rels):
            target = r.get("Target", "")
            path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
            out[r.get("Id")] = (r.get("Type", ""), path)
    return out


def rich_text(si):
    out = []
    for el in si:
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "t":
            out.append(el.text or "")
        elif tag == "r":
            out += [t.text or "" for t in el.iterfind(".//{*}t")]
    return "".join(out)


def parse_sheet(root, strings):
    cells, shared = {}, {}
    for c in root.iterfind(".//{*}c"):
        row, col = split_ref(c.get("r"))
        t, f, v = c.get("t", "n"), c.find("{*}f"), c.find("{*}v")
        raw = v.text if v is not None else None
        formula = None
        if f is not None:
            si = f.get("si")
            if f.get("t") == "shared" and f.text:
                shared[si] = (f.text, row, col)
            if f.text:
                formula = f.text
            elif f.get("t") == "shared" and si in shared:
                text, r0, c0 = shared[si]
                formula = shift(text, row - r0, col - c0)
            else:
                formula = ""
        if t == "inlineStr":
            kind, value = "str", rich_text(c.find("{*}is")) if c.find("{*}is") is not None else ""
        elif raw is None:
            kind, value = "empty", None
        elif t == "s":
            kind, value = "str", strings[int(raw)]
        elif t == "str":
            kind, value = "str", raw
        elif t == "e":
            kind, value = "err", raw
        elif t == "b":
            kind, value = "bool", float(raw)
        else:
            try:
                kind, value = "num", float(raw)
            except ValueError:
                kind, value = "str", raw
        if kind != "empty" or formula is not None:
            cells[(row, col)] = Cell(c.get("r"), row, col, kind, value, raw, formula)
    return cells


def read_xlsx(path):
    with open_zip(path) as z:
        names = z.namelist()
        strings = []
        if "xl/sharedStrings.xml" in names:
            strings = [rich_text(si) for si in read_xml(z, "xl/sharedStrings.xml").iterfind(".//{*}si")]
        sheets = []
        if "xl/workbook.xml" in names:
            rels = read_rels(z, "xl/workbook.xml")
            for s in read_xml(z, "xl/workbook.xml").iterfind(".//{*}sheet"):
                part = rels.get(s.get(REL_ID), (None, None))[1]
                if part in names:
                    sheets.append((s.get("name"), part))
        if not sheets:
            parts = sorted((n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                           key=lambda n: int(re.search(r"(\d+)\.xml", n).group(1)))
            sheets = [(Path(p).stem, p) for p in parts]
        return [Sheet(name, parse_sheet(read_xml(z, part), strings)) for name, part in sheets]


def filled(cell):
    return cell is not None and (cell.formula is not None
                                 or (cell.kind != "empty" and not (cell.kind == "str" and not cell.value.strip())))


def numcell(cells, r, c):
    x = cells.get((r, c))
    return x if x is not None and x.kind == "num" else None


# ---------- re-calculation ----------

class Unsupported(Exception):
    def __init__(self, *reasons):
        super().__init__(", ".join(reasons))
        self.reasons = list(reasons)


FUNCS = ("SUM", "AVERAGE", "COUNT", "COUNTA", "MIN", "MAX", "ROUND")
TOKEN = re.compile(r"\s*(?:(?P<func>[A-Z][A-Z0-9.]*)(?=\()|(?P<ref>" + REF_SRC + r")"
                   r"|(?P<num>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|(?P<op>[-+*/^(),]))")


class Rng:
    def __init__(self, cells, single):
        self.cells, self.single = cells, single


class Evaluator:
    def __init__(self, formula, sheets, here):
        self.sheets, self.here, self.i = {s.name.lower(): s for s in sheets}, here, 0
        bad = sorted(set(re.findall(r"([A-Z][A-Z0-9.]*)\(", STRING.sub('""', formula))) - set(FUNCS))
        if bad:
            raise Unsupported(*bad)
        self.toks, pos = [], 0
        while formula[pos:].strip():
            m = TOKEN.match(formula, pos)
            if not m:
                raise Unsupported("text or comparison syntax")
            kind = m.lastgroup if m.lastgroup in ("func", "num", "op") else "ref"
            self.toks.append((kind, m.group(kind)))
            pos = m.end()

    def run(self):
        v = self.expr()
        if self.i != len(self.toks):
            raise Unsupported("unrecognised syntax")
        return self.scalar(v)

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self, want=None):
        tok = self.peek()
        if tok[0] is None or (want and tok[1] != want):
            raise Unsupported("unrecognised syntax")
        self.i += 1
        return tok

    def expr(self):
        v = self.term()
        while self.peek()[0] == "op" and self.peek()[1] in "+-":
            op = self.take()[1]
            w = self.term()
            v = self.scalar(v) + self.scalar(w) if op == "+" else self.scalar(v) - self.scalar(w)
        return v

    def term(self):
        v = self.power()
        while self.peek()[0] == "op" and self.peek()[1] in "*/":
            op = self.take()[1]
            w = self.scalar(self.power())
            if op == "/" and w == 0:
                raise Unsupported("division by zero")
            v = self.scalar(v) * w if op == "*" else self.scalar(v) / w
        return v

    def power(self):
        v = self.unary()
        if self.peek() == ("op", "^"):
            self.take()
            try:
                return self.scalar(v) ** self.scalar(self.power())
            except (ZeroDivisionError, OverflowError, ValueError, TypeError):
                raise Unsupported("power out of range")
        return v

    def unary(self):
        if self.peek()[0] == "op" and self.peek()[1] in "+-":
            sign = self.take()[1]
            v = self.scalar(self.unary())
            return -v if sign == "-" else v
        return self.atom()

    def atom(self):
        kind, text = self.take()
        if kind == "num":
            return float(text)
        if kind == "op" and text == "(":
            v = self.expr()
            self.take(")")
            return v
        if kind == "ref":
            return self.resolve(text)
        if kind == "func":
            self.take("(")
            args = []
            while self.peek() != ("op", ")"):
                args.append(self.expr())
                if self.peek() == ("op", ","):
                    self.take()
            self.take(")")
            return self.call(text, args)
        raise Unsupported("unrecognised syntax")

    def resolve(self, text):
        m = REF.fullmatch(text)
        r1, c1 = int(m["r1"]), col_num(m["c1"])
        r2, c2 = (int(m["r2"]), col_num(m["c2"])) if m["c2"] else (r1, c1)
        name = m["sheet"].strip("'").replace("''", "'") if m["sheet"] else self.here
        sheet = self.sheets.get(name.lower())
        if sheet is None:
            raise Unsupported("unknown sheet")
        lo_r, hi_r, lo_c, hi_c = min(r1, r2), max(r1, r2), min(c1, c2), max(c1, c2)
        found = [x for (r, c), x in sheet.cells.items() if lo_r <= r <= hi_r and lo_c <= c <= hi_c]
        return Rng(found, not m["c2"])

    @staticmethod
    def usable(cell):
        if cell.kind == "err":
            raise Unsupported("input is an error")
        if cell.formula is not None and cell.kind == "empty":
            raise Unsupported("input has no cached value")
        return cell

    def scalar(self, v):
        if not isinstance(v, Rng):
            return v
        if not v.single:
            raise Unsupported("range used as a single value")
        if not v.cells:
            return 0.0
        cell = self.usable(v.cells[0])
        if cell.kind in ("num", "bool"):
            return cell.value
        if cell.kind == "empty" or not cell.value.strip():
            return 0.0
        raise Unsupported("text used as a number")

    def call(self, name, args):
        if name == "ROUND":
            if len(args) != 2:
                raise Unsupported("ROUND")
            x, n = self.scalar(args[0]), int(self.scalar(args[1]))
            return float(Decimal(repr(x)).quantize(Decimal(1).scaleb(-n), rounding=ROUND_HALF_UP))
        nums, count_a = [], 0
        for a in args:
            if isinstance(a, Rng):
                for x in a.cells:
                    if name != "COUNTA":
                        self.usable(x)
                    count_a += filled(x)
                    if x.kind == "num":
                        nums.append(x.value)
            else:
                nums.append(a)
                count_a += 1
        if name == "COUNT":
            return float(len(nums))
        if name == "COUNTA":
            return float(count_a)
        if name == "SUM":
            return sum(nums)
        if name == "MIN" or name == "MAX":
            return (min if name == "MIN" else max)(nums) if nums else 0.0
        if not nums:
            raise Unsupported("average of nothing")
        return sum(nums) / len(nums)


def fmt(x):
    return f"{x:.10g}"


# ---------- spreadsheet checks ----------

def check_errors(sh, rep, loc):
    for x in sorted(sh.cells.values(), key=lambda x: (x.row, x.col)):
        if x.kind == "err" and x.value in ERRORS:
            rep.add("formula-error", "fail", f"Cell {x.ref} shows the error {x.value}; fix the formula or the cells it reads.",
                    loc(x), x.formula or x.value, idea=39)


def sum_matches(run, typed, raw):
    """True if `typed` equals a plausible sum (or product) of `run` cells, to the digits typed."""
    dec = len(raw.split(".")[1]) if raw and "." in raw and "e" not in raw.lower() else 0
    tol = 0.5 * 10 ** -dec + 1e-9
    for part in (run, run[1:]):  # dropping the far cell tolerates a numeric header such as a year
        if not part:
            continue
        sets = [part, [x for x in part if not x.is_total], [x for x in part if x.is_total]]
        if any(s and abs(sum(x.value for x in s) - typed) <= tol for s in sets):
            return True
    prod = 1.0
    for x in run:
        prod *= x.value
    return len(run) >= 2 and abs(prod - typed) <= tol


def check_totals(sh, rep, loc):
    cells = sh.cells
    total_rows = {r for (r, c), x in cells.items() if x.kind == "str" and TOTAL.match(x.value)}
    total_cols = {}
    for (r, c), x in cells.items():
        if x.kind == "str" and TOTAL_HEADER.match(x.value) and numcell(cells, r + 1, c):
            total_cols[c] = min(total_cols.get(c, r), r)
    Tagged = namedtuple("Tagged", "value is_total")

    def run(r, c, dr, dc):  # contiguous numeric cells away from (r, c), farthest first
        out = []
        r, c = r + dr, c + dc
        while (x := numcell(cells, r, c)) is not None:
            out.append(Tagged(x.value, x.row in total_rows or x.col in total_cols))
            r, c = r + dr, c + dc
        return out[::-1]

    groups = []
    for r in sorted(total_rows):
        sibs = [x for (rr, c), x in sorted(cells.items()) if rr == r and x.kind == "num"]
        groups.append(("row", sibs, [run(r, x.col, -1, 0) for x in sibs]))
    for c, hr in sorted(total_cols.items()):
        sibs = [x for (r, cc), x in sorted(cells.items()) if cc == c and r > hr and x.kind == "num" and r not in total_rows]
        groups.append(("column", sibs, [run(x.row, c, 0, -1) for x in sibs]))
    seen = set()
    for axis, sibs, runs in groups:
        typed = [(x, ops) for x, ops in zip(sibs, runs) if x.formula is None and ops and x.ref not in seen]
        verdicts = [(x, ops, sum_matches(ops, x.value, x.raw)) for x, ops in typed]
        # A column that is wrong almost everywhere is a data column that happens to be called "Total".
        if len(verdicts) >= 3 and sum(ok for _, _, ok in verdicts) * 2 < len(verdicts):
            continue
        for x, ops, ok in verdicts:
            seen.add(x.ref)
            if any(s.formula is not None for s in sibs if s is not x):
                rep.add("hardcoded-total", "warn", f"Total cell {x.ref} is a typed-in number while the other totals in its "
                        f"{axis} are formulas, so it will not update when the data changes.", loc(x), x.raw, idea=39)
            if not ok:
                rep.add("total-mismatch", "fail", f"Total {x.ref} is {fmt(x.value)} but the cells it totals add up to "
                        f"{fmt(sum(o.value for o in ops))}.", loc(x), x.raw, idea=39)


def check_patterns(sh, rep, loc):
    formulas = {k: x for k, x in sh.cells.items() if x.formula}
    for axis in ("column", "row"):
        lines = {}
        for (r, c), x in formulas.items():
            lines.setdefault(c if axis == "column" else r, []).append(x)
        for members in lines.values():
            members.sort(key=lambda x: x.row if axis == "column" else x.col)
            chunk = []
            for x in members + [None]:
                pos = (x.row if axis == "column" else x.col) if x else None
                last = (chunk[-1].row if axis == "column" else chunk[-1].col) if chunk else None
                if x is not None and (not chunk or pos == last + 1):
                    chunk.append(x)
                    continue
                if len(chunk) >= 3:
                    flag_odd(chunk, axis, rep, loc)
                chunk = [x] if x else []


def flag_odd(chunk, axis, rep, loc):
    pats = [relative(x.formula, x.row, x.col) for x in chunk]
    common, count = Counter(pats).most_common(1)[0]
    odd = [i for i, p in enumerate(pats) if p != common and 0 < i < len(chunk) - 1]  # seed and total rows sit at the ends
    if count < 2 or count * 2 < len(chunk) or len(odd) != 1:
        return
    x = chunk[odd[0]]
    example = chunk[pats.index(common)]
    rep.add("inconsistent-formula", "warn", f"Formula in {x.ref} breaks the pattern of the formulas "
            f"{'above and below' if axis == 'column' else 'beside'} it (for example {example.ref} is ={example.formula}).",
            loc(x), f"{x.ref}: ={x.formula}", idea=39)


NUMBER_TEXT = re.compile(r"^[-+]?[$€£]?\d[\d,]*(\.\d+)?%?$")


def check_text_numbers(sh, rep, loc):
    columns = {}
    for (r, c), x in sh.cells.items():
        if filled(x):
            columns.setdefault(c, []).append(x)
    for members in columns.values():
        members.sort(key=lambda x: x.row)
        body = members[1:] if members[0].kind == "str" else members
        numeric = [x for x in body if x.kind == "num"]
        texts = [x for x in body if x.kind == "str" and x.formula is None]
        if len(numeric) < 3 or len(numeric) < len(texts):
            continue
        for x in texts:
            s = x.value.strip()
            if NUMBER_TEXT.match(s) and not re.match(r"0\d", s):
                rep.add("number-stored-as-text", "warn", f"Cell {x.ref} holds the text \"{s}\" in a column of numbers, "
                        "so totals and charts will ignore it.", loc(x), s, idea=39)


def check_empty_refs(sh, sheets, rep, loc):
    by_name = {s.name.lower(): s for s in sheets}
    for x in sorted((x for x in sh.cells.values() if x.formula), key=lambda x: (x.row, x.col)):
        empty = []
        for name, r1, c1, r2, c2 in ref_boxes(x.formula):
            target = by_name.get((name or sh.name).lower())
            if target and not any(r1 <= r <= r2 and c1 <= c <= c2 and filled(y) for (r, c), y in target.cells.items()):
                empty.append(f"{name + '!' if name else ''}{col_name(c1)}{r1}" + (f":{col_name(c2)}{r2}" if (r2, c2) != (r1, c1) else ""))
        if empty:
            rep.add("formula-refs-empty", "warn", f"Formula in {x.ref} reads {', '.join(empty)}, which "
                    "is completely empty.", loc(x), f"={x.formula}", idea=39)


def check_recalc(sh, sheets, rep, fname):
    reasons, skipped, nocache = set(), 0, 0
    for x in sorted((x for x in sh.cells.values() if x.formula is not None), key=lambda x: (x.row, x.col)):
        if x.kind == "err":
            continue
        if x.kind == "empty":
            nocache += 1
            continue
        try:
            got = Evaluator(x.formula, sheets, sh.name).run() if x.formula else _unknown()
        except Unsupported as e:
            skipped += 1
            reasons.update(e.reasons)
            continue
        if x.kind == "num" and abs(got - x.value) > max(1e-9, 1e-6 * abs(x.value)):
            rep.add("stale-cached-value", "fail", f"{x.ref} is saved as {fmt(x.value)} but its formula gives {fmt(got)}; "
                    "the file was saved before the numbers changed. Recalculate and re-save.",
                    f"{fname}!{sh.name}!{x.ref}", f"={x.formula}", idea=38)
    where = f"{fname}!{sh.name}"
    if skipped:
        rep.add("formula-not-evaluated", "skip", f"{skipped} formula(s) on sheet '{sh.name}' were not re-calculated "
                f"({', '.join(sorted(reasons))}); their saved values are unchecked.", where, idea=38)
    if nocache:
        rep.add("no-cached-values", "skip", f"{nocache} formula(s) on sheet '{sh.name}' have no saved result (the file was "
                "written by a tool that does not calculate), so they cannot be compared.", where, idea=38)


def _unknown():
    raise Unsupported("shared formula without its master")


def audit_workbook(path, rep):
    fname = Path(path).name
    sheets = read_xlsx(path)
    for sh in sheets:
        def loc(x, sh=sh):
            return f"{fname}!{sh.name}!{x.ref}"
        check_errors(sh, rep, loc)
        check_totals(sh, rep, loc)
        check_patterns(sh, rep, loc)
        check_text_numbers(sh, rep, loc)
        check_empty_refs(sh, sheets, rep, loc)
        check_recalc(sh, sheets, rep, fname)
    n = sum(1 for sh in sheets for x in sh.cells.values() if x.formula)
    rep.add("xlsx-read", "pass", f"Read {len(sheets)} sheet(s) and {n} formula(s).", fname)
    return sheets


# ---------- data table and report statements ----------

def parse_num(s):
    s = re.sub(r"[\s$€£,%]", "", s or "")
    try:
        return float(s)
    except ValueError:
        return None


def table_from_sheet(sheet):
    rows = sorted({r for (r, _), x in sheet.cells.items() if filled(x)})
    width = max((c for _, c in sheet.cells), default=0)
    out = []
    for r in rows:
        line = []
        for c in range(1, width + 1):
            x = sheet.cells.get((r, c))
            line.append("" if x is None or x.kind == "empty" else (x.raw if x.kind == "num" else str(x.value)))
        out.append(line)
    return out


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.reader(fh))


STATS = (("sum", r"total|sum"), ("mean", r"average|mean|avg"), ("min", r"minimum|min|lowest|smallest"),
         ("max", r"maximum|max|highest|largest"))
KEYWORD = re.compile(r"\b(?P<k>" + "|".join(f"(?P<{n}>{p})" for n, p in STATS) + r")\b", re.I)
STATED = re.compile(r"(?P<cur>[$€£])?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?"
                    r"(?P<scale>(?:million|billion|thousand)\b|[kKmM]\b|bn\b|%)?")
ROWS = re.compile(r"(?P<n>\d{1,3}(?:,\d{3})+|\d+)\s+(?:(?:data|survey|total)\s+)?(?:rows|records|responses|respondents|entries)\b", re.I)
SCALES = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9, "%": 1.0}


def stated_value(m):
    frac = m["num"].split(".")[1] if "." in m["num"] else ""
    mult = SCALES.get((m["scale"] or "").lower(), 1.0)
    return float(m["num"].replace(",", "")) * mult, 0.5 * 10 ** -len(frac) * mult + 1e-9


def check_report(table, report_path, label, rep):
    headers, data = table[0], [r for r in table[1:] if any(c.strip() for c in r)]
    columns = {}
    for i, h in enumerate(headers):
        vals = [parse_num(r[i]) for r in data if i < len(r) and r[i].strip()]
        name = re.sub(r"[_\s]+", " ", h.strip().lower())
        if name and vals and all(v is not None for v in vals):
            columns[name] = vals
    rname = Path(report_path).name
    for ln, line in enumerate(Path(report_path).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            for m in ROWS.finditer(sentence):
                if re.search(r"(first|top|last|sample of|only|about|roughly|approximately|around)\s*$", sentence[:m.start()], re.I):
                    continue
                said = int(m["n"].replace(",", ""))
                if said != len(data):
                    rep.add("reported-stat-not-reproducible", "warn", f"The report says {said} rows but {label} has {len(data)}.",
                            f"{rname}:{ln}", sentence.strip(), idea=38)
            check_stat_sentence(sentence, columns, label, f"{rname}:{ln}", rep)


def check_stat_sentence(sentence, columns, label, where, rep):
    low = re.sub(r"[_\s]", " ", sentence.lower())
    spans = {}
    for name in columns:
        m = re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", low)
        if m:
            spans[name] = m
    spans = {n: m for n, m in spans.items() if not any(n != o and n in o for o in spans)}  # "unit price" beats "price"
    kws = list(KEYWORD.finditer(low))
    for j, kw in enumerate(kws):
        gap = lambda m: max(m.start() - kw.end(), kw.start() - m.end(), 0)
        if not spans:
            return
        name = min(spans, key=lambda n: gap(spans[n]))
        col = spans[name]
        limit = kws[j + 1].start() if j + 1 < len(kws) else len(sentence)
        if gap(col) > 40 or col.start() >= limit:
            continue
        num = STATED.search(sentence, max(kw.end(), col.end()), limit)
        if not num:
            continue
        stat = next(n for n, _ in STATS if kw[n])
        vals = columns[name]
        actual = {"sum": sum(vals), "mean": sum(vals) / len(vals), "min": min(vals), "max": max(vals)}[stat]
        said, tol = stated_value(num)
        if abs(actual - said) > tol:
            rep.add("reported-stat-not-reproducible", "warn", f"The report gives the {kw.group(0).lower()} of '{name}' as "
                    f"{num.group(0).strip()} but {label} gives {fmt(actual)}.", where, sentence.strip(), idea=38)


# ---------- slides ----------

def para_text(p):
    out = []
    for el in p:
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "r":
            out += [t.text or "" for t in el.iterfind(".//{*}t")]
        elif tag == "fld" and not (el.get("type") or "").lower().startswith(("slidenum", "datetime")):
            out += [t.text or "" for t in el.iterfind(".//{*}t")]
        elif tag == "br":
            out.append(" ")
    return "".join(out).strip()


def shape_paragraphs(root, skip=()):
    """(title or None, [paragraph text, ...]) of every shape and table in a slide or notes part.
    The title is "" when the slide has a title placeholder with no text."""
    title, paras = None, []
    for sp in root.iterfind(".//{*}sp"):
        ph = sp.find("{*}nvSpPr/{*}nvPr/{*}ph")
        kind = ph.get("type") if ph is not None else None
        if kind in skip:
            continue
        lines = [t for t in (para_text(p) for p in sp.iterfind(".//{*}p")) if t]
        paras += lines
        if kind in ("title", "ctrTitle"):
            title = " ".join(lines)
    for frame in root.iterfind(".//{*}graphicFrame"):
        paras += [t for t in (para_text(p) for p in frame.iterfind(".//{*}p")) if t]
    return title, paras


def read_pptx(path):
    with open_zip(path) as z:
        names = z.namelist()
        rels = read_rels(z, "ppt/presentation.xml")
        pres = read_xml(z, "ppt/presentation.xml")
        parts = [rels[e.get(REL_ID)][1] for e in pres.iterfind(".//{*}sldId") if e.get(REL_ID) in rels]
        if not parts:
            parts = sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                           key=lambda n: int(re.search(r"(\d+)\.xml", n).group(1)))
        slides = []
        for n, part in enumerate(parts, 1):
            root = read_xml(z, part)
            title, text = shape_paragraphs(root)
            notes = []
            for rtype, target in read_rels(z, part).values():
                if rtype.endswith("/notesSlide") and target in names:
                    notes = shape_paragraphs(read_xml(z, target), skip=("sldNum", "hdr", "ftr", "dt", "sldImg"))[1]
            media = any(True for _ in root.iterfind(".//{*}pic")) or any(True for _ in root.iterfind(".//{*}graphicFrame"))
            slides.append(Slide(n, title, text, notes, media))
        return slides


FIGURE = re.compile(r"(?P<cur>[$€£])?\s?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
                    r"(?P<suf>\s?(?:%|percent\b|per cent\b)|\s?(?:trillion|billion|million|thousand)\b|[kKMB]\b|\s?bn\b"
                    r"|\s?(?:kg|km|ms|gb|mb|tb|hours?|days?|weeks?|months?|years?|users|customers|employees|people|units)\b)?",
                    re.I)
MULT = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9, "trillion": 1e12}


def figures(text):
    """[(shown text, value, tolerance, is_figure)] for every number in `text`."""
    out = []
    for m in FIGURE.finditer(text):
        suf = (m["suf"] or "").strip().lower()
        frac = m["num"].split(".")[1] if "." in m["num"] else ""
        mult = MULT.get(suf, 1.0)
        value = float(m["num"].replace(",", "")) * mult
        digits = len(m["num"].split(".")[0].replace(",", ""))
        year = digits == 4 and 1900 <= value <= 2100 and "," not in m["num"] and not (m["cur"] or suf or frac)
        is_figure = bool(m["cur"] or suf or (digits >= 3 and not year))
        out.append((m.group(0).strip(), value, 0.5 * 10 ** -len(frac) * mult + 1e-9, is_figure))
    return out


def check_slides(slides, fname, source_text, rep):
    seen_titles = {}
    for s in slides:
        loc = f"{fname}!slide {s.n}"
        if s.title:
            key = " ".join(s.title.lower().split())
            if key in seen_titles:
                rep.add("slide-title-duplicate", "warn", f"Slide {s.n} has the same title as slide {seen_titles[key]}: "
                        f"\"{s.title}\".", loc, s.title, idea=40)
            seen_titles.setdefault(key, s.n)
        if not s.text and not s.has_media:
            rep.add("slide-empty", "warn", f"Slide {s.n} has no text and no picture.", loc, idea=40)
    if source_text is None:
        rep.add("slide-figure-not-in-source", "skip", "No --source document given, so slide figures were not compared.", fname, idea=40)
        return
    known = [v for _, v, _, _ in figures(source_text)]
    for s in slides:
        for label, paras in (("", s.text), ("speaker notes", s.notes)):
            reported = set()
            for para in paras:
                for shown, value, tol, is_figure in figures(para):
                    if is_figure and shown not in reported and not any(abs(value - k) <= tol for k in known):
                        reported.add(shown)
                        where = f"In the {label} of slide {s.n}" if label else f"Slide {s.n}"
                        rep.add("slide-figure-not-in-source", "warn", f"{where} shows \"{shown}\", which does not appear "
                                "in the source document.", f"{fname}!slide {s.n}", para, idea=40)


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser(description="Audit .xlsx, .csv and .pptx files for numbers that do not add up.")
    ap.add_argument("files", nargs="+", metavar="file", help=".xlsx, .pptx or .csv files")
    ap.add_argument("--source", help="source document (.md or .txt) the slides must agree with")
    ap.add_argument("--report", help="report (.md) whose stated numbers are re-computed from the first data file")
    _report.base_args(ap, "office-audit-report")
    args = ap.parse_args()
    for name in args.files + [p for p in (args.source, args.report) if p]:
        if not Path(name).is_file():
            _report.cannot_run(f"no such file: {name}")
    for name in args.files:
        if Path(name).suffix.lower() not in (".xlsx", ".pptx", ".csv"):
            _report.cannot_run(f"unsupported file type: {name} (use .xlsx, .pptx or .csv)")
    source = Path(args.source).read_text(encoding="utf-8", errors="replace") if args.source else None
    rep = _report.Report(TOOL, ", ".join(args.files), quiet=args.quiet)
    table = None
    for name in args.files:
        ext, fname = Path(name).suffix.lower(), Path(name).name
        try:
            if ext == ".xlsx":
                sheets = audit_workbook(name, rep)
                if table is None and sheets:
                    table = (table_from_sheet(sheets[0]), f"the first sheet of {fname}")
            elif ext == ".csv":
                rows = read_csv(name)
                table = table or (rows, fname)
                rep.add("csv-read", "pass", f"Read {max(len(rows) - 1, 0)} data row(s).", fname)
            else:
                slides = read_pptx(name)
                check_slides(slides, fname, source, rep)
                rep.add("pptx-read", "pass", f"Read {len(slides)} slide(s).", fname)
        except (zipfile.BadZipFile, UnsafeFile, KeyError, ET.ParseError, csv.Error, UnicodeDecodeError) as err:
            rep.add("file-unreadable", "skip", f"Could not read {fname}: {err}", fname)
    if args.report:
        if not table or not table[0]:
            _report.cannot_run("--report needs a .csv or .xlsx data file with rows")
        check_report(table[0], args.report, table[1], rep)
    sys.exit(rep.finish(args.out, args.strict))


if __name__ == "__main__":
    main()
