# Requirements: archive tasks (storage / core / cli)

Scope: edit only `storage.py`, `core.py`, `cli.py`. Do not modify anything under `tests/`.
Suite gate: `python3 -m unittest discover -s tests` passes (test_core.py and test_archive.py).
Modules import each other as top-level (`from storage import ...`); keep that style.

## Cross-layer ownership decision

- **Storage owns the `archived` default.** `load_tasks` guarantees every returned task dict has an `archived` key (bool, `False` if absent in the file). Core and CLI must not re-implement the default and may rely on `t["archived"]` existing for tasks that came from `load_tasks`.
- `save_tasks` stays a raw writer (no normalization, no mutation of its input). Test `test_legacy_file_without_archived_field_loads` writes a legacy dict via `save_tasks` and expects it to be accepted as is.

## Storage (`storage.py`)

Signatures (unchanged): `load_tasks(path) -> list[dict]`, `save_tasks(path, tasks) -> None`.

- S1. `load_tasks` returns `[]` when the file does not exist (existing behavior preserved).
- S2. For each loaded task lacking `archived`, `load_tasks` sets `archived = False` before returning. Tasks that already have `archived` keep their stored value untouched.
- S3. Backward compatibility: a legacy file with entries `{"id","title","done"}` loads without error and each entry gains `"archived": False`; other keys/values are unchanged.
- S4. `save_tasks` writes the given list as JSON exactly as today (indent=2, utf-8). The `archived` field persists on disk when present in a task dict (round trip `save_tasks` -> `load_tasks` preserves `archived: True`).
- S5. No new required parameters; existing callers keep working.

## Core (`core.py`)

Signatures:
- `add_task(path, title) -> int` (unchanged return: new id)
- `complete_task(path, task_id) -> bool` (unchanged)
- `archive_task(path, task_id) -> bool` (new)
- `list_tasks(path, include_archived=False) -> list[dict]` (new keyword param, default `False`)

Criteria:
- C1. `add_task` creates new tasks with `"archived": False` explicitly, alongside `id`, `title`, `done: False`. Id assignment (max id + 1) unchanged.
- C2. `archive_task(path, task_id)`: if a task with `id == task_id` exists, sets its `archived` to `True`, saves via `save_tasks`, returns `True`. If none exists, returns `False` and does not write the file (a missing DB file must not be created by a failed archive).
- C3. `archive_task` is idempotent: archiving an already-archived task returns `True` and leaves it archived.
- C4. `archive_task` does not change `done` or any other field; completed tasks can be archived, archived tasks can still be completed via `complete_task`.
- C5. Persistence: after `archive_task`, `load_tasks(path)[i]["archived"] is True` for that task and other tasks stay `False`.
- C6. `list_tasks(path)` returns only tasks whose `archived` is falsy, in stored order.
- C7. `list_tasks(path, include_archived=True)` returns all tasks (archived and not), in stored order.
- C8. `list_tasks` on a nonexistent file returns `[]` for both modes.
- C9. Legacy file (no `archived` key): `list_tasks(path)` returns all its tasks; after `archive_task(path, 1)` returns `True`, `list_tasks(path)` returns `[]`.
- C10. `complete_task`, existing `list_tasks(path)` positional call, and `tests/test_core.py` behavior remain unchanged (`test_add_and_list`, `test_complete`, `test_complete_missing`).
- C11. Core does not set the default for legacy tasks itself; it relies on storage (S2). Using `t.get("archived")` defensively in the filter is permitted but not required.

## CLI (`cli.py`)

Entry point: `main(argv=None)`, invoked as `cli.main(["--db", db, <cmd>, ...])`. Imports `archive_task` from `core`.

- L1. New subcommand `archive` with one positional `id` (`type=int`). Calls `archive_task(args.db, args.id)` and prints `ok` on success, `not found` on failure (same wording as `done`).
- L2. `list` gains an optional flag `--archived` (`action="store_true"`, default `False`). When set, calls `list_tasks(args.db, include_archived=True)`; otherwise `list_tasks(args.db)` (archived hidden).
- L3. Output line format for `list` is unchanged: `[x] <id> <title>` / `[ ] <id> <title>`. The title must remain the last whitespace-separated token's source of truth; do not append suffixes or markers (e.g. no "(archived)") after the title, because tests parse `line.split()[-1]`. A marker, if desired, may only go before the id and is not required; prefer none.
- L4. `--archived` is a flag on the `list` subparser (usage: `list --archived`), not a global option. `--db` remains a global option before the subcommand.
- L5. Existing commands `add`, `done`, bare `list` behave exactly as before; `sub` stays `required=True`.
- L6. Specified scenario: add "a","b"; `archive 1`; `list` shows only `b`; `list --archived` shows both `a` and `b`.

## Test mapping

| Test | Criteria |
|---|---|
| test_archive_marks_and_persists | C2, C5, S4 |
| test_archive_missing_returns_false | C2 |
| test_list_excludes_archived_by_default | C6 |
| test_list_include_archived | C7 |
| test_legacy_file_without_archived_field_loads | S2, S3, C9 |
| test_cli_archive_and_list_flag | L1, L2, L3, L6 |
| tests/test_core.py (3 tests) | C10 |

## Non-goals

No unarchive command, no delete, no changes to file format beyond the added `archived` boolean, no new dependencies, no test edits.
