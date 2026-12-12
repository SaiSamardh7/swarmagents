# Assumptions

## Questions I would ask
- Who misses overdue work: the task owner, or a manager? Is there more than one user?
- Is "missing" a visibility problem (surfacing in lists) or a notification problem (email/push/reminders)?
- Do tasks already have due dates? (No: the data model has none.)
- Should due dates carry a time of day or time zone, or just a date?
- Should overdue work be highlighted by default in `list`, or only on request?

## Assumptions I proceeded on
- Single-user CLI; a visibility fix is enough, with no notifications.
- Due dates are optional, date-only (`YYYY-MM-DD`), stored in the task JSON as `due`.
- Overdue means not done, with a due date strictly before today. Due today is not overdue.
- Tasks without a due date are never overdue. Existing data files stay valid.
- `add --due DATE` sets the date. `list --overdue` filters to overdue tasks. Plain `list` also shows the due date but is otherwise unchanged.
- An invalid date is rejected: `add_task` raises `ValueError`, and the CLI reports a usage error.
