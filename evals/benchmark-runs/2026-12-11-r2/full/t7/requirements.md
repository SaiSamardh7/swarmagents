# Requirements: overdue work in taskman

Scope: optional due dates, overdue query, CLI flags. Files: core.py, cli.py only (storage.py and tests/ untouched).
Run: `python3 -m unittest discover -s tests -t .` must pass.

## core.py
1. `add_task(path, title, due=None)` keeps returning the new integer id; `due` is an optional keyword/positional third arg.
2. When `due` is a `YYYY-MM-DD` string, the stored task has `"due": "<that string>"`; `load_tasks(path)[0]["due"] == "2026-01-15"` after `add_task(db, "a", due="2026-01-15")`.
3. When `due` is None, the task is saved with no due value (key absent or None); `add_task(db, "a")` still works and stores 1 task.
4. A `due` that is not a valid `YYYY-MM-DD` date raises `ValueError` and nothing is written.
5. `list_overdue(path, today=None)` returns a list of task dicts that are not done, have a due date, and whose due date is strictly earlier than `today`.
6. `today` is a `datetime.date`; if None, `date.today()` is used.
7. Given tasks late (due 2026-01-15), future (2026-12-31), no-due and today=2026-06-01, result titles are exactly `["late"]`.
8. A completed task past due is excluded (`complete_task` then `list_overdue` returns `[]`).
9. A task due on `today` is not overdue.
10. Tasks lacking a `"due"` key (legacy files) never raise and are never returned (use `t.get("due")`).
11. Result is sorted by due ascending, then id ascending.
12. `list_tasks` and `complete_task` behavior is unchanged.

## cli.py
13. `add` accepts optional `--due YYYY-MM-DD`; `taskman add "x" --due 2026-01-15` prints the new id and stores the due date.
14. `add` without `--due` behaves exactly as before (prints id only).
15. An invalid `--due` value exits non-zero with an error message and stores nothing (argparse error or caught ValueError).
16. `list` accepts `--overdue`; with it, only `list_overdue(db)` tasks are printed, using today's date.
17. `list` without `--overdue` prints all tasks, same format as before: `[x] id title`.
18. Tasks with a due date show it in `list` output, appended as ` (due YYYY-MM-DD)`; tasks without a due date print identical to the old format.
19. `list --overdue` with nothing overdue prints nothing and exits 0.
20. `done` and existing flags (`--db`) are unchanged.

## Storage / compatibility
21. storage.py is unchanged; the JSON file stays a list of task objects.
22. A tasks.json written before this change (objects with only id, title, done) loads, lists, completes, and appears in `list --overdue` runs without error.
23. New fields are additive only: `"due"` is the sole new key.

## Out of scope
Notifications, reminders, due-soon warnings, priorities, recurrence, times/timezones, editing a due date after creation.
