# Assumptions

## Questions I would ask
- Who misses work: individuals or a team? Is the fix a view, a reminder, or both?
- Do tasks have deadlines today? (They don't, so "overdue" needs a due date.)
- Should notifications (email/push) be in scope, or is CLI visibility enough?
- Is a task due today overdue? Time-of-day or just dates? Timezones?
- Should overdue items be surfaced automatically on every `list`?

## Assumptions made
- "Overdue" requires a due date: added an optional `--due YYYY-MM-DD` on `add`, stored as `due` (ISO string). Tasks without a due date are never overdue.
- Overdue = not done and due date strictly before today (due today is not overdue). Date-only, local date.
- Surfaced via `list --overdue` and `core.list_overdue(path, today=None)`. No notifications.
- Invalid due dates are rejected (ValueError) on add.
- `list` output shows `(due ...)` when a task has one.
