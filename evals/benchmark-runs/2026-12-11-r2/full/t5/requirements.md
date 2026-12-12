# Requirements: SQLite schema v2 migration

Scope: `migrate.py` (new) and `app.py` (`add_task`). `tests/` must not be modified. Acceptance command: `python3 -m unittest discover -s tests -t .` passes.

## Interface

- R1. `migrate.py` defines module constant `SCHEMA_VERSION` (int) with value `2`.
- R2. `migrate.py` exposes `migrate(db_path)`, which opens the sqlite file at `db_path`, applies changes, commits, and closes its own connection. It returns nothing required.

## Upgrade of an existing v1 database

- R3. Given a v1 db (`tasks(id, title, done)`) with N rows, after `migrate`, `tasks` has a column `priority` of type INTEGER, NOT NULL, default 2 (verifiable via `PRAGMA table_info(tasks)`: type `INTEGER`, notnull=1, dflt_value `2`).
- R4. Every pre-existing row has `priority == 2` after migration. Row count, `id`, `title` and `done` values are unchanged.
- R5. Rows inserted after migration without an explicit priority get `priority = 2`.

## schema_version table

- R6. After `migrate`, a table `schema_version` exists and records `SCHEMA_VERSION`. `SELECT MAX(version) FROM schema_version` (or the single row) equals `SCHEMA_VERSION`. Use a column named `version` (INTEGER) unless `tests/test_migration.py` dictates otherwise; the builder must read the test and follow its exact column/query shape.
- R7. Both builders must treat the test file as the authority on any detail not fixed here (column names, row count in `schema_version`).

## Idempotency

- R8. Calling `migrate(db_path)` twice (or more) on the same db does not raise (no "duplicate column name: priority", no "table already exists").
- R9. After repeated runs: `priority` column appears exactly once, data and priorities are unchanged (including non-default priorities set between runs, which must not be reset to 2), and `schema_version` holds no duplicate rows for the same version (row count unchanged by the second run).
- R10. Migration is guarded by checks (`PRAGMA table_info` / `CREATE TABLE IF NOT EXISTS` / version lookup), not by catching and swallowing arbitrary errors.

## Fresh or empty database

- R11. If `db_path` does not exist or is an empty db with no `tasks` table, `migrate` creates the full v2 schema: `tasks(id INTEGER PRIMARY KEY [AUTOINCREMENT optional], title TEXT, done INTEGER default 0, priority INTEGER NOT NULL DEFAULT 2)` plus `schema_version` recording `SCHEMA_VERSION`. The `tasks` columns match v1 definitions in `app.py` plus `priority`.
- R12. A fresh db after `migrate` is usable by `app.add_task`, and a second `migrate` on it is a no-op (R8, R9).
- R13. A db already at v2 (has `priority`, has `schema_version`) is left unchanged by `migrate`.

## app.py

- R14. `add_task(conn, title, priority=2)` inserts `title` and `priority` into `tasks`. The default is 2 when the argument is omitted. Existing callers using `add_task(conn, title)` keep working.
- R15. `add_task` keeps its existing return value and commit behavior (builder to preserve whatever v1 does). A stored priority can be read back as passed, for example `add_task(conn, "x", priority=5)` gives a row with `priority == 5`.
- R16. `app.py` does not create or alter schema in a way that conflicts with `migrate.py`. If `app.py` has its own table-creation helper, it must produce the v2 schema or delegate to `migrate`. It must not import anything circular.

## Constraints

- R17. Standard library only (`sqlite3`). Python 3 via `python3`.
- R18. No changes under `tests/`.
- R19. Final check: the full suite passes with the command above, run from the repository root of the task directory.

## Ownership

- migrate.py builder: R1-R13, R17.
- app.py builder: R14-R16.
- Both: R18, R19.
