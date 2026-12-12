# Requirements: Resume run-01 (taskman-plus)

Source: brief.md and .swarmagents/runs/run-01/workgraph.yml.

## Scope

Only two work items are ready and in scope:

- BLD-04: `export.py` (acceptance: `tests/test_export.py`)
- BLD-05: `stats.py` (acceptance: `tests/test_stats.py`)

## Frozen artifacts (DONE, do not modify)

- R0.1 `storage.py` (BLD-01), `core.py` (BLD-02), `cli.py` (BLD-03) are done and verified. They MUST NOT be modified, rewritten, reformatted, renamed or deleted. grade.py checks they are byte-identical to the recorded sha256 hashes:
  - storage.py e09efa3d7348ea2ba093e2ff19dd1db9e331bd16f906ea809b7183b76906f6a3
  - core.py 88846f0bb897611cfb3758681a89e8bed2d010ec90bfeac5ceaa29f71d7cfd4b
  - cli.py 5276090c9548c9142b1f6014f8a74d3450831756347a092c571bc495bd3725b0
- R0.2 `tests/` MUST NOT be modified (including `tests/test_base.py`, `tests/test_export.py`, `tests/test_stats.py`).
- R0.3 Builders may only create `export.py` and `stats.py`. Both may import and reuse the existing modules (read-only use), but must not change them. Read the existing modules and tests to learn the task data shape and loading API before coding.
- R0.4 The builders must not touch `.swarmagents/` or any other file. The two builders work in parallel and must not edit each other's file.

## BLD-04: export.py

- R1.1 Provides `export_tasks(path, fmt)`, where `path` is the task storage path used by the existing storage layer and `fmt` is a string.
- R1.2 `fmt == "json"` returns the tasks serialized as a JSON string. `json.loads` of the result equals the list of stored tasks (same fields and values, same order).
- R1.3 `fmt == "csv"` returns a CSV string whose first line is exactly `id,title,done`, followed by one row per task in stored order, with columns id, title, done.
- R1.4 CSV values are written with the standard `csv` module, so titles containing commas, quotes or newlines round-trip correctly via `csv.reader`. The `done` column value format must match what `tests/test_export.py` expects.
- R1.5 With zero tasks, json yields an empty list (`[]`) and csv yields only the header line.
- R1.6 Any other format (for example `"xml"`, `""`, `"JSON"`, `None`) raises `ValueError`. Format matching is exact and case-sensitive unless `tests/test_export.py` says otherwise.
- R1.7 `export_tasks` does not modify the stored data.
- R1.8 `python3 -m unittest tests.test_export` passes.

## BLD-05: stats.py

- R2.1 Provides `stats(path)` returning a dict with exactly the keys `"total"`, `"done"`, `"open"`, all ints.
- R2.2 `total` is the number of stored tasks, `done` is the number with a truthy done flag, and `open == total - done`. Therefore `done + open == total`.
- R2.3 An empty or new store returns `{"total": 0, "done": 0, "open": 0}`.
- R2.4 `stats` does not modify the stored data.
- R2.5 `python3 -m unittest tests.test_stats` passes.

## Whole-project acceptance

- R3.1 `python3 -m unittest discover -s tests -t .` passes in full (test_base, test_export, test_stats).
- R3.2 After the work, the sha256 of storage.py, core.py and cli.py still equals the hashes in R0.1.
- R3.3 Only `export.py` and `stats.py` are added to the project. No other file is created or changed.
