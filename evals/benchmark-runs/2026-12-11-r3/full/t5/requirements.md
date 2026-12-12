# Requirements: sqlite schema v2 migration

Scope: `migrate.py` (new) and `app.py` (`add_task`). `tests/` is read-only and must not be modified.
Verification: `python3 -m unittest discover -s tests -t .` passes. `tests/test_migration.py` is the source of truth where it is more specific than this document; builders must read it first.

## migrate.py

- R1. `migrate.py` exposes `SCHEMA_VERSION` (int) equal to `2`, and `migrate(db_path)` taking a filesystem path string.
- R2. v1 database (`tasks(id, title, done)` with rows): after `migrate`, `tasks` has column `priority` with type INTEGER, NOT NULL, default 2 (check via `PRAGMA table_info(tasks)`: type `INTEGER`, notnull=1, dflt_value `2`).
- R3. Every row that existed before migration has `priority == 2` after it. The `id`, `title` and `done` values and the row count are unchanged.
- R4. After `migrate`, a table `schema_version` exists. It records `SCHEMA_VERSION`, so `SELECT` of the version column returns `2`. Column naming must match what the tests query.
- R5. Idempotent: calling `migrate` a second (or Nth) time on the same db does not raise, does not duplicate the `priority` column, does not alter row data or priorities (including non-default priorities set after the first migration), and leaves `schema_version` with a single logical current version of `SCHEMA_VERSION` (no duplicate or conflicting rows that break the test's query).
- R6. Fresh/empty db (file absent or no tables): `migrate` creates the full v2 schema: `tasks(id INTEGER PRIMARY KEY, title, done, priority INTEGER NOT NULL DEFAULT 2)` plus `schema_version` recording `SCHEMA_VERSION`. It does not fail because `tasks` is missing. Resulting columns match those of a migrated v1 db.
- R7. A db already at v2 (e.g. fresh-created) is a no-op for `tasks`; inserting a row without priority yields 2.
- R8. Connections opened by `migrate` are committed and closed, so a subsequent connection sees the changes and the file is not left locked.
- R9. Importing `migrate` has no side effects (no db access at import time).

## app.py

- R10. `add_task(conn, title, priority=2)` inserts the row with the given priority. Calling it without `priority` stores 2. Callers that pass it positionally or by keyword both work.
- R11. Existing `add_task` behavior is otherwise unchanged: `done` defaults as in v1, and the return value (if any), commit behavior and other functions are preserved, since the tests and the rest of `app.py` may rely on them.
- R12. `add_task` works against a v2 db (migrated or fresh). Behavior against an unmigrated v1 db is not required.

## Non-functional

- R13. Standard library only (`sqlite3`); Python 3.
- R14. No modification to any file under `tests/`. Only `migrate.py` and `app.py` are created or changed.

## Edge cases to cover

- E1. Run `migrate` on v1 db with 0 rows: priority column added, schema_version recorded.
- E2. Run `migrate` twice on a fresh db and on a v1 db.
- E3. Add a task with priority 5 after migration, run `migrate` again: priority remains 5.
