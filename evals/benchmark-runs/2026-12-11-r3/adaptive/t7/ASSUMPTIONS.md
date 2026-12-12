# Assumptions — "People keep missing overdue work in taskman. Do something about it."

## Questions I would ask (no user is available in this benchmark)

1. Passive surfacing (a list/flag) or active (notifications, exit codes, color)?
   The smallest useful step is recording due dates and listing what is late.
2. Are due dates dates or datetimes, and who sets them? Nothing tracks them today.
3. Should done tasks past their date appear in an overdue view (audit) or not?

## Assumptions proceeded on

- A1: Tasks get an **optional** `YYYY-MM-DD` due date supplied at `add` time via
  `--due`; files written before this change must still load.
- A2: **Overdue = not done AND due strictly before "today"**; done tasks never
  appear; tasks without a due date are never overdue.
- A3: Surfacing is a pull view: core gains `list_overdue(path, today=...)` with an
  injectable `today` for testability, the CLI gains `list --overdue`; no
  notifications in this iteration.

These match the reference interpretation in tests/test_overdue.py, treated as the
acceptance contract.
