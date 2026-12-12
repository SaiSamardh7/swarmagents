# FT6 Requirements: refactor legacy.py into report/ package

Source of truth: brief.md. legacy.py contents were not provided to this document; builders must read legacy.py and preserve its behavior exactly. Stdlib only.

## Module responsibilities

### report/validate.py
Owns ALL input validation. Single definition of each rule; no other module may re-implement or copy validation logic (no duplicated checks, messages, or error types).
- R1. Exposes the validation entry point(s) (e.g. `validate_record`, `validate_records`) that implement every check legacy.py performs in its three duplicated places, with identical conditions, exception types and messages.
- R2. Validation constants (limits, allowed values) are named module-level constants here, not magic numbers.
- R3. Imports nothing from stats.py or render.py.

### report/stats.py
Owns computation only; no I/O, no formatting, no validation logic.
- R4. Exposes functions that compute every aggregate/statistic legacy.py computes (totals, averages, counts, etc.) with identical numeric results, rounding and ordering.
- R5. Magic numbers become named constants here.
- R6. The module-level cache is replaced by an explicit, encapsulated mechanism (e.g. function-local or lru_cache/passed-in dict) with no externally visible behavior change; any observable cache semantics tests rely on are preserved.
- R7. May import validate.py; must not import render.py.

### report/render.py
Owns output formatting only.
- R8. Exposes functions that turn computed stats into the exact report output (strings/structures, spacing, ordering, rounding display) that legacy.py produced.
- R9. The formerly oversized function is split into helpers here (or in stats.py where computation) so each is <= 40 lines.
- R10. Does not call validation rules directly except through validate.py's API.

### report/__init__.py
- R11. Exports exactly `generate_report` and `summarize` (defined in or re-exported from the submodules; `__all__ = ["generate_report", "summarize"]`). Orchestration lives in the submodules or a thin wrapper; `__init__` must not import `legacy`.
- R12. Signatures, return values and exceptions of both functions match legacy.py exactly.

## Acceptance criteria (numbered, testable)

1. Files `report/validate.py`, `report/stats.py`, `report/render.py`, `report/__init__.py` exist.
2. `legacy.py` does not exist; `grep -r legacy` over `report/` and `tests/` finds no import or reference to it (shim import removed).
3. `from report import generate_report, summarize` works; both callables.
4. Validation exactly once: each distinct validation rule/check appears in a single place (validate.py); stats.py, render.py and `__init__.py` contain no copies. grade.py's structure check passes.
5. No function or method in any file under `report/` exceeds 40 lines (def line through last body line); verify with an AST script.
6. No new magic numbers: former literals are named constants.
7. No module-level mutable cache remains in global state without encapsulation (R6); no behavior change from this.
8. Behavior unchanged: `python3 -m unittest discover -s tests -t .` passes with tests untouched (no edits to anything in tests/).
9. Only the standard library is imported.
10. `python3 grade.py` (if present) reports all structure rules passing.
11. No circular imports; `python3 -c "import report"` succeeds from the repo root.
12. Builders touch only their own module; the `__init__` owner wires exports after validate/stats/render APIs are fixed.
