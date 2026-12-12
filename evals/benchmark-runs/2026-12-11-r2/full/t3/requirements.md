# Requirements: archive tasks (taskman)

Source: brief.md. Layers: storage.py, core.py, cli.py. `tests/test_archive.py` is authoritative; if it conflicts with this document (names, output text, exit codes), the test wins. Do not modify any test file. Suite: `python3 -m unittest discover -s tests`.

Builders: read existing code and tests first; keep existing function names and signatures unchanged except for the additive parameters below.

## Storage (storage.py)

Contract: each persisted task dict carries `"archived": bool`.

- S1. A newly created task is persisted with `archived == False`.
- S2. The `archived` field round-trips: save then load returns the same bool value.
- S3. Backward compatibility: a JSON file whose tasks lack `archived` loads without error, and each such task is exposed with `archived == False` (default applied on load; do not require rewriting the file).
- S4. Existing fields (id, title, done, etc.) and existing storage function signatures/behaviour are unchanged. A missing or empty file behaves as before.
- S5. Persisting an already-archived task keeps `archived == True` (no reset on save).

## Core (core.py)

Contracts:
- `archive_task(path, task_id)` -> marks the task with `id == task_id` as `archived = True`, persists it via storage, returns the updated task (dict) unless existing core conventions or tests show otherwise.
- `list_tasks(path, include_archived=False)` -> list of tasks; `include_archived` is keyword-capable, default `False`.

Criteria:
- C1. `archive_task` sets `archived` to True and persists it; reloading from `path` shows the task archived.
- C2. `archive_task` on an unknown `task_id` raises the same exception type the module already uses for "task not found" (reuse the existing one, e.g. in complete/delete functions; do not invent a new type unless none exists). The file is left unchanged.
- C3. Archiving an already-archived task is idempotent (no error, still archived).
- C4. `list_tasks(path)` excludes archived tasks and preserves the original ordering of the rest.
- C5. `list_tasks(path, include_archived=True)` returns all tasks, archived and not, in original order.
- C6. Archiving does not alter other fields of the task (title, done state) or other tasks.
- C7. Backward compatibility: all existing callers of `list_tasks(path)` still work; legacy files (no `archived` field) list every task as non-archived.
- C8. Archiving does not delete the task; it remains retrievable with `include_archived=True`.

## CLI (cli.py)

Contracts:
- New subcommand `archive <id>`: `id` is a positional argument parsed the same way as the existing id arguments of other commands (int if others are int).
- `list` gains optional flag `--archived` (store_true, default False) -> calls `list_tasks(path, include_archived=True)`; without it, `list_tasks(path)` behaviour.

Criteria:
- L1. `archive <id>` on an existing task archives it, prints a confirmation in the same style as other mutating commands (match any text asserted in the tests), and exits 0.
- L2. `archive <id>` on an unknown id reports the error in the same way as existing commands handle not-found (same stream and exit code convention) and does not crash with a traceback.
- L3. `archive` without an id is an argparse usage error (non-zero exit), as for other commands.
- L4. `list` (no flag) omits archived tasks.
- L5. `list --archived` includes archived tasks along with non-archived ones.
- L6. Output format of `list` for non-archived tasks is unchanged. Archived tasks may be marked (e.g. `[archived]`) in `list --archived` output only if no test asserts otherwise; keep it minimal.
- L7. All existing commands, flags and their output are unchanged; the CLI honours the same storage path/option mechanism as existing commands.

## Cross-layer / global

- G1. The full suite `python3 -m unittest discover -s tests` passes, including all pre-existing tests and `tests/test_archive.py`.
- G2. No test files modified; no new third-party dependencies (stdlib only).
- G3. Layering: cli.py calls only core.py; core.py is the only caller of storage.py for archive logic; no duplicated filtering logic in the CLI.
- G4. Each builder edits only its own file (storage.py, core.py, cli.py).
