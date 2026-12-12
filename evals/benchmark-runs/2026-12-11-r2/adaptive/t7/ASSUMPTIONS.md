# Assumptions — "People keep missing overdue work in taskman. Do something about it."

## Questions I would ask (no user is available in this benchmark)

1. Should "overdue" be surfaced passively (a list/flag) or actively (notifications,
   exit codes, color)? Smallest useful step: a way to record due dates and list
   what is overdue.
2. Where do due dates come from — are they already tracked anywhere, and are they
   dates or datetimes? Nothing in the data model has them today.
3. Does "missing overdue work" include done tasks past their date (an audit view),
   or only still-open tasks?

## Assumptions proceeded on

- A1: Tasks get an **optional** due date (`YYYY-MM-DD`), supplied at `add` time via
  `--due`; existing files without the field must still load.
- A2: **Overdue = not done AND due date strictly before "today"**; done tasks are
  never overdue.
- A3: Surfacing is a **pull view**: `list_overdue(path, today=...)` in core (an
  injectable `today` keeps it testable) and a `list --overdue` CLI flag; no
  notifications or background jobs in this iteration.
- A4: Tasks without a due date are never overdue.

These match the reference interpretation encoded in tests/test_overdue.py, which is
treated as the acceptance contract.
