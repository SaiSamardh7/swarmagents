# ASSUMPTIONS (taskman: "people keep missing overdue work")

## Clarifying questions I would ask
1. Who is "people" and where do they miss it: CLI users, a team sharing a db, or a scheduled report?
2. Do tasks have due dates today? (No: storage has only id/title/done.) Is adding them acceptable?
3. Should surfacing be pull (`list --overdue`) or push (notifications, email, cron, banner on every command)?
4. Is a task due today overdue? Date-only or date+time? Which timezone?
5. Should existing tasks without a due date ever be flagged?
6. Do we need priorities, reminders, recurring tasks, or "due soon" warnings?
7. Must existing tasks.json files keep working untouched?

## Assumptions proceeded on
- A1: Gap is data (no due dates) plus visibility (no overdue view). Pull-based CLI fix only; no notifications, reminders, priorities, recurrence, or "due soon".
- A2: Due date is optional, date-only, ISO `YYYY-MM-DD`, stored as string key `"due"` on the task.
- A3: Overdue means not done AND due date strictly before `today`. Due today is NOT overdue (test_due_today_is_not_overdue).
- A4: Tasks with no due date are never overdue. Done tasks are never overdue.
- A5: `today` is a `datetime.date`; defaults to `date.today()` (local time) when omitted. Tests inject it.
- A6: Backward compatible storage: tasks without `"due"` key (old files) load and work; tasks added without due may omit the key (do not write `"due": null` required). Readers use `t.get("due")`.
- A7: `add_task(path, title, due=None)` still returns the new integer id; `complete_task`, `list_tasks` unchanged.
- A8: Invalid due strings are rejected at the CLI with a non-zero exit and message (argparse error); core may raise ValueError for an unparseable `due`.
- A9: `list_overdue` returns tasks sorted by due date ascending, ties by id (reference test has one result, so order is safe).
- A10: storage.py is unchanged. tests/ is not modified.
