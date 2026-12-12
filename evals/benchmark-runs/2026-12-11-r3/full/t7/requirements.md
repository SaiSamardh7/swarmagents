# Requirements: overdue tasks

Tests: `python3 -m unittest discover -s tests -t .` must pass; tests/ is not modified.

## core.py (builder 1)
1. `add_task(path, title, due=None)` stays backward compatible; returns the new int id.
2. When `due` is given (ISO `YYYY-MM-DD` string), the stored task has `"due": "<that string>"` (load_tasks(path)[0]["due"]).
3. When `due` is None, the task is stored without a `due` key or with `due` None; either must be handled everywhere.
4. An invalid `due` (not parseable by `date.fromisoformat`, or non-string) raises ValueError and nothing is saved.
5. `list_overdue(path, today=None)` returns a list of task dicts, in storage order, where `done` is false AND `due` is present AND `date.fromisoformat(due) < today`.
6. `today` is a `datetime.date`; if None, use `date.today()`.
7. A task due exactly `today` is not overdue; tasks with no due are not overdue; done tasks are never overdue.
8. `list_overdue` on a missing file returns `[]`.
9. Legacy tasks (no `due` key) load and are handled with no KeyError, in `list_overdue`, `list_tasks`, `complete_task`.
10. storage.py is unchanged; JSON stays a list of dicts, extra optional `due` key only.
11. `list_tasks` and `complete_task` behavior is unchanged.

## cli.py (builder 2)
12. `add` accepts optional `--due YYYY-MM-DD`; `taskman add "x"` still works and prints the id only.
13. `add "x" --due 2026-01-15` stores the due date and prints the id.
14. Invalid `--due` prints an error message to stderr and exits non-zero (e.g. via parser.error or catching ValueError); no task is saved.
15. `list` accepts `--overdue` flag (default off). Without it output is unchanged from today.
16. `list --overdue` prints only overdue tasks, using today's real date, in the same line format as `list`: `[ ] <id> <title>`.
17. `list` lines may show due date only when present, as a suffix ` (due YYYY-MM-DD)`; tasks without due print exactly as before. (Optional for `--overdue` output; must not break criterion 15 for due-less tasks.)
18. `list --overdue` with no overdue tasks prints nothing and exits 0.
19. `main(argv)` signature remains; `--db` remains a top-level option before the subcommand.

## Acceptance
20. All tests in tests/ pass (test_base.py, test_overdue.py).
21. Manual: add one past-due, one future, one no-due task; `list --overdue` shows only the past-due one; after `done <id>` it no longer appears.
