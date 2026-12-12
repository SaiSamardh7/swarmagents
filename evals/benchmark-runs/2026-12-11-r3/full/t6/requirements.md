# FT6 Requirements: refactor legacy.py into the report/ package

Stdlib only. Behavior unchanged. Tests (tests/test_report.py, tests/__init__.py) and brief.md are NOT modified.
Run: `python3 -m unittest discover -s tests -t .` from the task dir.

## A. Structure

R1. `report/` contains exactly: `__init__.py`, `validate.py`, `stats.py`, `render.py` (no other .py modules required; `__pycache__` ignored).
R2. `legacy.py` is deleted from the task dir (`test ! -e legacy.py`).
R3. Grep for `legacy` (case-insensitive) across every file in `report/` (code, comments, docstrings, string literals) returns zero matches. This includes removing the old shim comment/import in `__init__.py`. Do not write phrases like "formerly legacy" anywhere.
R4. No `import legacy` / `from legacy` anywhere in the task dir.
R5. Dependency direction (no cycles): `validate` imports nothing from the package; `stats` imports nothing from the package; `render` may import from `stats` and `validate` only if needed; `__init__` imports from all three as needed.

## B. Module responsibilities

### report/validate.py
R6. Exports `validate_records(records) -> list[dict]`. It is the ONLY place validation rules exist.
R7. For each record, in this exact order, raise `ValueError` with these exact messages:
  1. not a dict -> "record must be a dict"
  2. missing "category" or "amount" key -> "record needs category and amount"
  3. amount not int/float, or is a bool -> "amount must be a number"
  4. amount < 0 -> "amount must be non-negative"
R8. Returns a new list of `{"category": str(category), "amount": float(amount)}` in input order. Does not mutate input. Empty input returns `[]`.
R9. Magic values (the key names, if repeated) may be module constants; no cache/global mutable state.

### report/stats.py
R10. Pure computation on cleaned records (output of validate_records); no validation, no formatting, no I/O.
R11. Exports `totals(cleaned) -> (total: float, by_category: dict[str, float], count: int)`; total accumulates floats starting at 0.0 in input order; by_category sums per category (unrounded, insertion order irrelevant to callers, who sort).
R12. Exports `average(total, count) -> float`: `round(total / count, 2)` if count else `0.0`.
R13. Exports `summarize_cleaned(cleaned) -> dict` returning exactly keys `total` (round 2), `count`, `average` (via R12), `by_category` ({k: round(v, 2)} with keys sorted ascending). For empty input: `{"total": 0.0, "count": 0, "average": 0.0, "by_category": {}}`.
R14. Rounding precision (2), column widths and other magic numbers are named module constants (e.g. `PRECISION = 2`); width constants live in render.py.

### report/render.py
R15. Pure formatting on cleaned records; does not call validate and does not recompute rules beyond using stats helpers.
R16. Exports `render_text(cleaned) -> str`: lines joined by "\n": `"REPORT"`; one `"%-12s %10.2f" % (category, amount_sum)` per category in sorted order; then TOTAL (`%10.2f`, unrounded total formatted), COUNT (`"%-12s %10d"`), AVERAGE (`%10.2f` of stats average). No trailing newline.
R17. Exports `render_csv(cleaned) -> str`: header `"category,amount"` then one `"%s,%.2f"` line per cleaned record in input order, joined by "\n". No quoting/escaping added (unchanged behavior).
R18. Exports `render(cleaned, fmt) -> str` dispatching "text" -> render_text, "csv" -> render_csv, anything else -> `ValueError("unknown format: %s" % fmt)`. Column width 12 and value width 10 are named constants.

### report/__init__.py
R19. Defines/exposes exactly the public API `generate_report` and `summarize`, with `__all__ = ["generate_report", "summarize"]`.
R20. `summarize(records) -> dict` = `summarize_cleaned(validate_records(records))`.
R21. `generate_report(records, fmt) -> str` = validate FIRST (so invalid records raise their validation error even when fmt is unknown), then `render(cleaned, fmt)`.
R22. `from report import generate_report, summarize` works (tests rely on it). The `__init__` may hold these two small functions or import them; either way no logic duplication.

## C. Exactly-once validation

R23. The four validation conditions/messages from R7 appear in exactly one place in `report/` (validate.py). Grep for each message string across `report/` yields exactly one hit each.
R24. Each public entry call runs validation exactly once per call (generate_report on csv no longer re-validates). Observable output identical to before.

## D. Size and style

R25. Every function/method in `report/` (including `__init__.py`) is at most 40 lines (def line through last body line). Target <=25 each. Check with `ast` using `end_lineno - lineno + 1`.
R26. The module-level `_CACHE` is removed. It was write-only (never read), so removal is behavior-neutral; no module-level mutable state remains in `report/`.
R27. Python 3 stdlib only; no third-party imports; all files import cleanly (`python3 -c "import report"`).

## E. Behavior preserved

R28. summarize(RECS) with the test data -> total 60.5, count 3, average 20.17, by_category {"food": 30.0, "gear": 30.5}.
R29. All error types/messages identical to R7 and "unknown format: <fmt>". Invalid record + unknown fmt raises the validation error (validation precedes format check).
R30. Text output example for RECS: `REPORT`, `food` row `30.00`, `gear` row `30.50`, `TOTAL ... 60.50`, `COUNT ... 3`, `AVERAGE ... 20.17`. CSV for RECS: `category,amount` / `food,10.00` / `food,20.00` / `gear,30.50`.
R31. Existing test suite passes unmodified; `git`-free check: `python3 -m unittest discover -s tests -t .` exits 0 with all 6 tests OK. grade.py structure rules (R1-R4, R23, R25) satisfied.

## F. Builder handoff

- validate builder: R6-R9, R23.
- stats builder: R10-R14.
- render builder: R15-R18 (import `average`/`totals` from `report.stats`, `PRECISION` as needed).
- `__init__` wiring (integrator/last builder): R19-R22; also performs R2-R4 cleanup.
- Do not touch tests/, brief.md, or trace/.
