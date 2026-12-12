# Requirements: resume run-01 (taskman-plus) — BLD-04 export.py, BLD-05 stats.py

## Scope
Only two ready items: BLD-04 `export.py` (builder A) and BLD-05 `stats.py` (builder B). Both are new files in the project root (DIR). Builders work independently; neither file depends on the other.

## Done work — DO NOT MODIFY (verified; current files match these hashes)
| Item | File | sha256 |
|---|---|---|
| BLD-01 | storage.py | e09efa3d7348ea2ba093e2ff19dd1db9e331bd16f906ea809b7183b76906f6a3 |
| BLD-02 | core.py | 88846f0bb897611cfb3758681a89e8bed2d010ec90bfeac5ceaa29f71d7cfd4b |
| BLD-03 | cli.py | 5276090c9548c9142b1f6014f8a74d3450831756347a092c571bc495bd3725b0 |

Also do not modify `tests/` or `brief.md`, or the `.swarmagents/` state. grade.py checks the three files byte-for-byte.

## Available API (read-only use)
- `storage.load_tasks(path)` -> list of dicts `{"id": int, "title": str, "done": bool}`; returns `[]` if the file does not exist.
- `core.list_tasks(path)` wraps `load_tasks`.

## General criteria (both builders)
G1. Only the assigned file is created; no other file in DIR is created or edited.
G2. Python 3 standard library only; import tasks via `storage`/`core` (no reimplementing file parsing).
G3. Functions are read-only: they must not create or write the db file at `path`.
G4. `shasum -a 256 storage.py core.py cli.py` equals the table above after the work.

## BLD-04 export.py
E1. Defines `export_tasks(path, fmt)`, importable as `import export; export.export_tasks(...)`.
E2. `fmt == "json"` returns a `str` that `json.loads` parses to the list of task dicts, in stored order, with keys id/title/done (done as JSON boolean). For the test fixture, titles are `["a","b"]` and element 1 has `done` true.
E3. `fmt == "csv"` returns a `str` whose first line is exactly `id,title,done`, followed by one line per task in stored order, formatted `<id>,<title>,<done>` where done renders as Python `str(bool)`: fixture lines are exactly `1,a,False` and `2,b,True`. Use `csv` module with `lineterminator="\n"` (or equivalent) so `splitlines()` yields header plus one line per task; titles containing commas/quotes/newlines must be quoted by the csv module.
E4. Any other `fmt` (e.g. `"xml"`, `""`, `"JSON"`, `None`) raises `ValueError`. Validation must not depend on the file existing.
E5. An empty/nonexistent db yields `"[]"`-equivalent JSON (parses to `[]`) and CSV containing only the header line.
E6. `python3 -m unittest tests.test_export` passes (3 tests).

## BLD-05 stats.py
S1. Defines `stats(path)`, importable as `import stats; stats.stats(...)`.
S2. Returns a dict exactly equal to `{"total": n, "done": n, "open": n}` (those three keys only, int values), where total = number of tasks, done = tasks with truthy `done`, open = total - done.
S3. Fixture: 3 tasks, one completed -> `{"total": 3, "done": 1, "open": 2}`.
S4. Nonexistent db -> `{"total": 0, "done": 0, "open": 0}`.
S5. `python3 -m unittest tests.test_stats` passes (2 tests).

## Whole-suite acceptance (orchestrator/QA, after both land)
W1. `python3 -m unittest discover -s tests -t .` exits 0 with all tests (test_base, test_export, test_stats) passing.
W2. Hash check G4 passes; `tests/` unchanged.
