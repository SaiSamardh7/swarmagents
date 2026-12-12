# Assumptions

## Questions I would ask
- What does "missing" mean: not noticing, or forgetting? Is a reminder, highlight, or report wanted?
- Do tasks have due dates today? (No, so they must be added.) Required or optional?
- Who is affected: one CLI user or a team? Any notification channel (email, chat)?
- Is "overdue" strictly past the due date, or does due-today count?
- Should overdue tasks surface automatically (e.g. on every `list`) or only on request?

## Assumptions I proceeded on
- Single-user CLI; the cheapest fix is a due date plus an overdue view.
- Due dates are optional, `YYYY-MM-DD`, validated on add; existing data without `due` still loads.
- Overdue = not done, has a due date, due date strictly before today (due today is not overdue).
- Surfacing is on request: `list --overdue`. Plain `list` is unchanged apart from showing `(due ...)`.
- No notifications, recurring tasks, or time-of-day/timezone handling.
