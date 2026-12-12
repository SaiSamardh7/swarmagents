# ASSUMPTIONS

## Clarifying questions I would ask
1. What does "overdue" mean: a task with a due date that has passed? Do tasks have due dates today (no, they do not)?
2. Who is missing work: CLI users who never look, or is a reminder/notification needed (email, push)?
3. Should "due today" count as overdue?
4. Should overdue tasks surface automatically (e.g. in plain `list`) or only on request?
5. Date format, time-of-day, and timezone needs?
6. Must existing task files keep working?
7. Recurring tasks, priorities, snoozing: in scope?

## Assumptions proceeded on
- A1. Overdue = not done AND has a due date strictly before today. Due today is NOT overdue (test_due_today_is_not_overdue).
- A2. Due dates are optional, calendar dates only, ISO `YYYY-MM-DD`, stored as the string field `due`. No time or timezone.
- A3. Tasks without a due date are never overdue.
- A4. Surfacing is pull-based: `list --overdue` flag. No notifications, no change to default `list` output.
- A5. `today` is injectable (`today=` param, a datetime.date) for testability; defaults to `date.today()`.
- A6. Existing JSON files (tasks lacking `due`) must load and work unchanged; no migration.
- A7. Out of scope: recurrence, priorities, editing due dates, notifications.
- A8. Invalid due date input is rejected (ValueError in core; CLI prints an error and exits non-zero) rather than stored.
