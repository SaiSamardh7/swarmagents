"""office_audit: every rule fires at the exact cell, slide or line of its planted defect, and the
look-alikes (correct totals, rounding, seed formulas, "4,200" vs "4200", unreferenced empty
ranges) stay clean. The .xlsx and .pptx files are built with zipfile at test time, so no binary
fixtures are committed."""
import tempfile
import time
import unittest
import zipfile
from collections import namedtuple
from pathlib import Path
from xml.sax.saxutils import escape

from tests._helpers import FIXTURES, SCRIPTS, by_check, run_check

AUDIT = SCRIPTS / "office_audit.py"
FX = FIXTURES / "office-audit"

F = namedtuple("F", "formula cached si ref", defaults=(None, None, None))  # a formula cell (cached None = never calculated)
NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
REL_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def _key(ref):
    letters = "".join(ch for ch in ref if ch.isalpha())
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return int(ref[len(letters):]), n


def build_xlsx(path, sheets):
    """sheets: {name: {"A1": value}}; value is str, number, or F(formula, cached, si, ref)."""
    strings = []

    def sst(text):
        if text not in strings:
            strings.append(text)
        return strings.index(text)

    def cell(ref, v):
        if isinstance(v, F):
            if v.si is None:
                f = f"<f>{escape(v.formula)}</f>"
            else:
                f = (f'<f t="shared" si="{v.si}"' + (f' ref="{v.ref}">{escape(v.formula)}</f>' if v.ref else "/>"))
            if v.cached is None:
                return f'<c r="{ref}">{f}</c>'
            if isinstance(v.cached, str):
                t = "e" if v.cached.startswith("#") else "str"
                return f'<c r="{ref}" t="{t}">{f}<v>{escape(v.cached)}</v></c>'
            return f'<c r="{ref}">{f}<v>{v.cached!r}</v></c>'
        if isinstance(v, str):
            return f'<c r="{ref}" t="s"><v>{sst(v)}</v></c>'
        return f'<c r="{ref}"><v>{v!r}</v></c>'

    parts = {}
    for i, cells in enumerate(sheets.values(), 1):
        rows = {}
        for ref in sorted(cells, key=_key):
            rows.setdefault(_key(ref)[0], []).append(cell(ref, cells[ref]))
        body = "".join(f'<row r="{r}">{"".join(cs)}</row>' for r, cs in rows.items())
        parts[f"xl/worksheets/sheet{i}.xml"] = f'<worksheet xmlns="{NS_MAIN}"><sheetData>{body}</sheetData></worksheet>'
    wb = "".join(f'<sheet name="{n}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(sheets, 1))
    rels = "".join(f'<Relationship Id="rId{i}" Type="{NS_REL}/worksheet" Target="worksheets/sheet{i}.xml"/>'
                   for i in range(1, len(sheets) + 1))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        z.writestr("xl/workbook.xml", f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_REL}"><sheets>{wb}</sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{REL_PKG}">{rels}</Relationships>')
        z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{NS_MAIN}">' + "".join(
            f'<si><r><t>{escape(s)}</t></r></si>' for s in strings) + "</sst>")
        for name, xml in parts.items():
            z.writestr(name, xml)


def build_pptx(path, slides):
    """slides: list of dicts with optional title (None = no title shape, "" = empty one), body, pic, notes."""
    def shape(i, ph, paras):
        ps = "".join(f"<a:p><a:r><a:t>{escape(t)}</a:t></a:r></a:p>" for t in paras) or "<a:p/>"
        return (f'<p:sp><p:nvSpPr><p:cNvPr id="{i}" name="s{i}"/><p:cNvSpPr/><p:nvPr><p:ph type="{ph}"/></p:nvPr></p:nvSpPr>'
                f"<p:spPr/><p:txBody><a:bodyPr/>{ps}</p:txBody></p:sp>")

    wrap = (f'<{{0}} xmlns:a="{NS_A}" xmlns:p="{NS_P}" xmlns:r="{NS_REL}"><p:cSld><p:spTree>{{1}}</p:spTree></p:cSld></{{0}}>')
    pic = '<p:pic><p:nvPicPr><p:cNvPr id="9" name="Pic"/><p:cNvPicPr/><p:nvPr/></p:nvPicPr><p:blipFill><a:blip/></p:blipFill><p:spPr/></p:pic>'
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        ids = "".join(f'<p:sldId id="{255 + n}" r:id="rId{n}"/>' for n in range(1, len(slides) + 1))
        z.writestr("ppt/presentation.xml", f'<p:presentation xmlns:p="{NS_P}" xmlns:r="{NS_REL}"><p:sldIdLst>{ids}</p:sldIdLst></p:presentation>')
        z.writestr("ppt/_rels/presentation.xml.rels", f'<Relationships xmlns="{REL_PKG}">' + "".join(
            f'<Relationship Id="rId{n}" Type="{NS_REL}/slide" Target="slides/slide{n}.xml"/>' for n in range(1, len(slides) + 1)) + "</Relationships>")
        for n, s in enumerate(slides, 1):
            tree = ""
            if s.get("title") is not None:
                tree += shape(2, "title", [s["title"]] if s["title"] else [])
            if s.get("body"):
                tree += shape(3, "body", s["body"])
            tree += pic if s.get("pic") else ""
            z.writestr(f"ppt/slides/slide{n}.xml", wrap.format("p:sld", tree))
            if s.get("notes"):
                z.writestr(f"ppt/slides/_rels/slide{n}.xml.rels", f'<Relationships xmlns="{REL_PKG}"><Relationship Id="rId1" '
                           f'Type="{NS_REL}/notesSlide" Target="../notesSlides/notesSlide{n}.xml"/></Relationships>')
                number = f'<p:sp><p:nvSpPr><p:cNvPr id="5" name="n"/><p:cNvSpPr/><p:nvPr><p:ph type="sldNum"/></p:nvPr></p:nvSpPr><p:spPr/><p:txBody><a:p><a:fld type="slidenum"><a:t>{n}9999</a:t></a:fld></a:p></p:txBody></p:sp>'
                z.writestr(f"ppt/notesSlides/notesSlide{n}.xml", wrap.format("p:notes", shape(4, "body", [s["notes"]]) + number))


def defects_workbook():
    return {
        "Sales": {  # D5 breaks the pattern of D2:D6; totals row is all formulas and correct
            "A1": "Region", "B1": "Q1", "C1": "Q2", "D1": "Total",
            "A2": "North", "B2": 100, "C2": 200, "D2": F("B2+C2", 300.0),
            "A3": "South", "B3": 150, "C3": 250, "D3": F("B3+C3", 400.0),
            "A4": "East", "B4": 120, "C4": 80, "D4": F("B4+C4", 200.0),
            "A5": "West", "B5": 90, "C5": 110, "D5": F("B5+C5+10", 210.0),
            "A6": "Central", "B6": 60, "C6": 40, "D6": F("B6+C6", 100.0),
            "A7": "Total", "B7": F("SUM(B2:B6)", 520.0), "C7": F("SUM(C2:C6)", 680.0), "D7": F("SUM(D2:D6)", 1210.0),
        },
        "Totals": {  # B5 typed but right; D5 typed and wrong; C5 is a formula
            "A1": "Item", "B1": "Amount", "C1": "Other", "D1": "Extra",
            "A2": "Rent", "B2": 1000, "C2": 200, "D2": 10,
            "A3": "Food", "B3": 500.25, "C3": 150.1, "D3": 20,
            "A4": "Fun", "B4": 250.5, "C4": 80, "D4": 30,
            "A5": "Total", "B5": 1750.75, "C5": F("SUM(C2:C4)", 430.1), "D5": 65,
        },
        "Mismatch": {"A1": "Item", "B1": "Cost", "A2": "a", "B2": 10, "A3": "b", "B3": 20, "A4": "c", "B4": 30,
                     "A5": "Subtotal", "B5": 70},
        "Errors": {"A1": 10, "B1": 0, "C1": F("A1/B1", "#DIV/0!"), "C2": F("#REF!+1", "#REF!")},
        "Text": {"A1": "Amount", "A2": 10, "A3": 20, "A4": "30", "A5": 40, "A6": "007",
                 "B1": "2024", "B2": 5, "B3": 6, "B4": 7},
        "Refs": {"A1": "x", "A2": 5, "A3": 7, "B1": F("SUM(D1:D5)", 0.0), "C1": F("SUM(A1:A3)", 12.0)},
        "Stale": {
            "A1": 5, "A2": 7, "A3": F("SUM(A1:A2)", 99.0), "A4": 1,
            "B1": F("A1*2", 10.0), "B2": F("ROUND(A2/3,2)", 2.33), "B3": F("AVERAGE(A1:A2)", 6.0),
            "B4": F("VLOOKUP(A1,A1:A2,1,FALSE)", 5.0), "B5": F('TEXT(A1,"0")', "5"),
            "C1": F("Sales!B7+Sales!C7", 1200.0), "C2": F("Sales!B7*2", 1000.0),
            "D1": F("A1+A2", 12.0, 0, "D1:D3"), "D2": F("", 107.0, 0), "D3": F("", 100.0, 0),
        },
        "NoCache": {"A1": 2, "A2": F("A1*2", None)},
    }


def clean_workbook():
    return {
        "CleanSum": {  # seed formula under a text header, running balance, SUM total, shared formula column
            "A1": "Month", "B1": "Amt", "C1": "Balance", "D1": "Double",
            "A2": "Jan", "B2": 10, "C2": F("B2", 10.0), "D2": F("B2*2", 20.0, 0, "D2:D6"),
            "A3": "Feb", "B3": 20, "C3": F("C2+B3", 30.0), "D3": F("", 40.0, 0),
            "A4": "Mar", "B4": 30, "C4": F("C3+B4", 60.0), "D4": F("", 60.0, 0),
            "A5": "Apr", "B5": 40, "C5": F("C4+B5", 100.0), "D5": F("", 80.0, 0),
            "A6": "May", "B6": 50, "C6": F("C5+B6", 150.0), "D6": F("", 100.0, 0),
            "A7": "Total", "B7": F("SUM(B2:B6)", 150.0),
        },
        "CleanRound": {  # typed total equals the sum once rounded to the digits typed
            "A1": "Item", "B1": "Cost", "A2": "x", "B2": 10.1, "A3": "y", "B3": 20.2, "A4": "z", "B4": 30.3333,
            "A5": "Total", "B5": 60.63,
        },
        "Notes": {"A1": "Data", "A2": 1, "A3": 2, "A4": "see tab", "F20": F("SUM(A2:A3)", 3.0)},
    }


def at(findings):
    return sorted(f["location"] for f in findings)


class TestSpreadsheet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        build_xlsx(d / "defects.xlsx", defects_workbook())
        build_xlsx(d / "clean.xlsx", clean_workbook())
        cls.proc, cls.res, _ = run_check(AUDIT, d / "defects.xlsx", "--quiet")
        cls.cproc, cls.cres, _ = run_check(AUDIT, d / "clean.xlsx", "--quiet", "--strict")
        cls.found = by_check(cls.res)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def where(self, check):
        return at(self.found.get(check, []))

    def test_formula_error(self):
        self.assertEqual(self.where("formula-error"), ["defects.xlsx!Errors!C1", "defects.xlsx!Errors!C2"])
        self.assertTrue(all(f["status"] == "fail" and f["idea"] == 39 for f in self.found["formula-error"]))

    def test_hardcoded_total_and_mismatch(self):
        self.assertEqual(self.where("hardcoded-total"), ["defects.xlsx!Totals!B5", "defects.xlsx!Totals!D5"])
        self.assertEqual(self.where("total-mismatch"), ["defects.xlsx!Mismatch!B5", "defects.xlsx!Totals!D5"])
        self.assertEqual({f["status"] for f in self.found["hardcoded-total"]}, {"warn"})
        self.assertEqual({f["status"] for f in self.found["total-mismatch"]}, {"fail"})

    def test_inconsistent_formula(self):
        self.assertEqual(self.where("inconsistent-formula"), ["defects.xlsx!Sales!D5"])
        self.assertEqual(self.found["inconsistent-formula"][0]["status"], "warn")

    def test_number_stored_as_text(self):
        self.assertEqual(self.where("number-stored-as-text"), ["defects.xlsx!Text!A4"])

    def test_formula_refs_empty(self):
        self.assertEqual(self.where("formula-refs-empty"), ["defects.xlsx!Refs!B1"])

    def test_stale_cached_value(self):
        self.assertEqual(self.where("stale-cached-value"),
                         ["defects.xlsx!Stale!A3", "defects.xlsx!Stale!C2", "defects.xlsx!Stale!D2"])
        self.assertEqual({f["status"] for f in self.found["stale-cached-value"]}, {"fail"})

    def test_unevaluable_formulas_are_skipped_not_passed(self):
        skip = self.found["formula-not-evaluated"]
        self.assertEqual(at(skip), ["defects.xlsx!Stale"])
        self.assertIn("2 formula(s)", skip[0]["message"])
        self.assertIn("TEXT", skip[0]["message"])
        self.assertIn("VLOOKUP", skip[0]["message"])
        self.assertEqual(at(self.found["no-cached-values"]), ["defects.xlsx!NoCache"])

    def test_nothing_unexpected(self):
        expected = {"formula-error", "hardcoded-total", "total-mismatch", "inconsistent-formula", "number-stored-as-text",
                    "formula-refs-empty", "stale-cached-value", "formula-not-evaluated", "no-cached-values", "xlsx-read"}
        self.assertEqual(set(self.found), expected)

    def test_clean_workbook_has_no_findings(self):
        self.assertEqual(self.cproc.returncode, 0, self.cproc.stdout)
        bad = [f for f in self.cres["findings"] if f["status"] in ("fail", "warn")]
        self.assertEqual(bad, [])

    def test_strict_exit_codes(self):
        self.assertEqual(self.proc.returncode, 0)
        proc, _, _ = run_check(AUDIT, Path(self.tmp.name) / "defects.xlsx", "--quiet", "--strict")
        self.assertEqual(proc.returncode, 1)

    def test_bad_inputs_exit_2(self):
        self.assertEqual(run_check(AUDIT, Path(self.tmp.name) / "missing.xlsx")[0].returncode, 2)
        self.assertEqual(run_check(AUDIT, FX / "report.md")[0].returncode, 2)

    def test_unreadable_file_is_a_skip(self):
        bad = Path(self.tmp.name) / "broken.xlsx"
        bad.write_bytes(b"not a zip")
        _, res, _ = run_check(AUDIT, bad, "--quiet")
        self.assertEqual(at(by_check(res, "skip")["file-unreadable"]), ["broken.xlsx"])


class TestReportStats(unittest.TestCase):
    def test_csv_against_report(self):
        proc, res, _ = run_check(AUDIT, FX / "data.csv", "--report", FX / "report.md", "--quiet")
        found = by_check(res)["reported-stat-not-reproducible"]
        self.assertEqual(at(found), ["report.md:3", "report.md:5", "report.md:7"])
        self.assertEqual({f["status"] for f in found}, {"warn"})
        self.assertIn("5 rows", found[0]["message"])
        self.assertIn("'price'", found[1]["message"])
        self.assertIn("'units'", found[2]["message"])

    def test_correct_statements_stay_clean(self):
        proc, res, _ = run_check(AUDIT, FX / "data.csv", "--report", FX / "report-clean.md", "--quiet", "--strict")
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertEqual([f for f in res["findings"] if f["status"] in ("fail", "warn")], [])

    def test_first_sheet_of_xlsx_is_the_data(self):
        rows = [line.split(",") for line in (FX / "data.csv").read_text().splitlines()]
        sheet = {f"{'ABCD'[c]}{r + 1}": (v if r == 0 or c == 0 else float(v)) for r, row in enumerate(rows) for c, v in enumerate(row)}
        with tempfile.TemporaryDirectory() as tmp:
            build_xlsx(Path(tmp) / "data.xlsx", {"Data": sheet})
            _, res, _ = run_check(AUDIT, Path(tmp) / "data.xlsx", "--report", FX / "report.md", "--quiet")
        self.assertEqual(at(by_check(res)["reported-stat-not-reproducible"]), ["report.md:3", "report.md:5", "report.md:7"])


DECK = [
    {"title": "Q3 Review", "body": ["Revenue $4,200", "Growth 12%", "Reach 4.2M users", "Customers 3,500"]},
    {"title": "Risks", "body": ["Churn 7.5%"]},
    {"title": "risks", "body": ["Nothing new"], "notes": "Margin 38% in the notes"},
    {"title": "", "body": []},
    {"pic": True},
    {"title": "Roadmap", "body": ["Plan for 2025", "Team of 12"]},
]


class TestSlides(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.deck = Path(cls.tmp.name) / "deck.pptx"
        build_pptx(cls.deck, DECK)
        cls.proc, cls.res, _ = run_check(AUDIT, cls.deck, "--source", FX / "source.md", "--quiet")
        cls.found = by_check(cls.res)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_figures_not_in_source(self):
        found = self.found["slide-figure-not-in-source"]
        self.assertEqual(at(found), ["deck.pptx!slide 2", "deck.pptx!slide 3"])
        self.assertEqual({f["status"] for f in found}, {"warn"})
        self.assertIn('"7.5%"', found[0]["message"])
        self.assertIn("speaker notes", found[1]["message"])
        self.assertIn('"38%"', found[1]["message"])

    def test_figures_written_differently_match(self):
        text = " ".join(f["message"] for f in self.found["slide-figure-not-in-source"])
        for ok in ("4,200", "12%", "4.2M", "3,500", "2025"):
            self.assertNotIn(f'"{ok}"', text)

    def test_duplicate_title_is_reported_on_the_later_slide(self):
        self.assertEqual(at(self.found["slide-title-duplicate"]), ["deck.pptx!slide 3"])
        self.assertIn("slide 2", self.found["slide-title-duplicate"][0]["message"])

    def test_empty_slide_but_not_picture_only(self):
        self.assertEqual(at(self.found["slide-empty"]), ["deck.pptx!slide 4"])

    def test_without_source_the_figure_check_is_a_skip(self):
        _, res, _ = run_check(AUDIT, self.deck, "--quiet")
        skip = by_check(res, "skip")["slide-figure-not-in-source"]
        self.assertIn("--source", skip[0]["message"])
        self.assertNotIn("slide-figure-not-in-source", by_check(res, "warn"))

    def test_clean_deck(self):
        deck = Path(self.tmp.name) / "clean.pptx"
        build_pptx(deck, [DECK[0], DECK[5], {"title": "Appendix", "pic": True}])
        proc, res, _ = run_check(AUDIT, deck, "--source", FX / "source.md", "--quiet", "--strict")
        self.assertEqual(proc.returncode, 0)
        self.assertEqual([f for f in res["findings"] if f["status"] in ("fail", "warn")], [])


class TestHostileFiles(unittest.TestCase):
    """Untrusted archives are refused with a skip, quickly, and nothing is extracted to disk."""
    MB = 1024 * 1024
    SHEET = b'<worksheet xmlns="%s"><sheetData/></worksheet>' % NS_MAIN.encode()

    def run_zip(self, members, name="hostile.xlsx"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / name
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                for member, data in members:
                    z.writestr(member, data)
            t0 = time.perf_counter()
            proc, res, _ = run_check(AUDIT, path, "--quiet", timeout=60)
            elapsed = time.perf_counter() - t0
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), [name])  # nothing extracted beside it
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertLess(elapsed, 20)
        return res

    def assert_refused(self, res, reason):
        hits = by_check(res).get("file-unreadable", [])
        self.assertEqual([h["status"] for h in hits], ["skip"], res["findings"])
        self.assertIn(reason, hits[0]["message"])
        self.assertEqual([f for f in res["findings"] if f["status"] in ("fail", "pass")], [])

    def test_member_bigger_than_the_cap_is_refused_from_the_directory(self):
        big = b"<worksheet>" + b" " * (51 * self.MB) + b"</worksheet>"
        self.assert_refused(self.run_zip([("xl/worksheets/sheet1.xml", big)]), "too large")

    def test_total_size_over_the_cap_is_refused(self):
        chunk = b" " * (40 * self.MB)
        members = [(f"xl/worksheets/sheet{i}.xml", chunk) for i in range(1, 7)]
        self.assert_refused(self.run_zip(members), "too large")

    def test_too_many_members_is_refused(self):
        members = [(f"junk/{i}.txt", b"x") for i in range(2100)]
        self.assert_refused(self.run_zip(members), "too many")

    def test_entity_declaration_is_refused_before_parsing(self):
        xml = (b'<?xml version="1.0"?><!DOCTYPE worksheet [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
               b'<worksheet xmlns="%s"><sheetData/></worksheet>' % NS_MAIN.encode())
        self.assert_refused(self.run_zip([("xl/worksheets/sheet1.xml", xml)]), "DOCTYPE")
        self.assert_refused(self.run_zip([("xl/worksheets/sheet1.xml", xml.decode().encode("utf-16"))]), "DOCTYPE")

    def test_enforced_while_reading_not_only_from_declared_size(self):
        import importlib
        import sys
        from unittest import mock
        sys.path.insert(0, str(SCRIPTS))
        try:
            mod = importlib.import_module("office_audit")
        finally:
            sys.path.remove(str(SCRIPTS))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "x.xlsx"
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("a.xml", b"0" * 1000)
            with zipfile.ZipFile(path) as z, mock.patch.object(mod, "MAX_MEMBER", 100):
                with self.assertRaises(mod.UnsafeFile):
                    mod.read_part(z, "a.xml")  # no directory check ran: the read itself stops

    def test_clean_file_still_reads(self):
        res = self.run_zip([("xl/worksheets/sheet1.xml", self.SHEET)])
        self.assertEqual(by_check(res).get("file-unreadable"), None)


if __name__ == "__main__":
    unittest.main()
