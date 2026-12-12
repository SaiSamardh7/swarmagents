# Assumptions (no user available)

## Questions I would ask
1. Who is "people" and where do they miss overdue work: at the CLI, or in notifications or reports?
2. Should tasks have due dates at all, or is "overdue" based on age since creation?
3. Is a passive list enough, or do you want active reminders (email, cron, exit codes)?

## Assumptions I proceeded on
- Tasks get an optional `due` date (`YYYY-MM-DD`). Invalid dates are rejected on add.
- Overdue means not done and due date strictly before today. Due today is not overdue.
- Tasks with no due date are never overdue.
- Surfacing means `taskman add --due DATE` and `taskman list --overdue`. `list` also shows the due date.
- Existing task files stay compatible because `due` is optional.
- No notifications or scheduling. Those are out of scope.
