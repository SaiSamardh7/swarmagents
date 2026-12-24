# Worker result: SWM-02 (done)

- Files: `tools/replay_run.py` (287 lines), `tools/search_runs.py` (156), `tools/run_metrics.py` (365), `tests/test_run_history.py`, `tests/fixtures/run-history/`.
- replay_run (29, 95): timeline from `decisions.jsonl` or wave order plus file times; resume plan with artifact-missing and hash-mismatch (fail), stalled-item (warn), resume-plan (pass). No pause command, stated in the docstring.
- search_runs (31): text, regex, item and status search across saved runs; `--list`, `--json`.
- run_metrics (81, 82, 83): per campaign, arm, task and model; "not recorded" where a trace lacks a field.
- Orchestrator verification: `python3 -m unittest tests.test_run_history` -> 31 tests OK (within the combined run). Token total over the 60 committed traces: 12,268,322, the same figure PUB-01's page computes independently.
- Findings from the committed traces: 0 of 9 repaired runs had a later defect, 1 of 51 unrepaired runs did (association in a small sample, not cause); the traces hold no structured field for which check caught a defect, so idea 82 is stage-level only.
- Gaps the builder reported: without a decision log the `--until` state is approximate and file times are weak evidence after a checkout; model comparison is confounded with campaign and arm; decision-log verbs matched by keyword.
