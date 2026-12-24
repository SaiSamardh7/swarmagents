# Worker result: SWM-01 (done)

- Files: `tools/plan_check.py` (new, 381 lines), `tests/test_plan_check.py`, `tests/fixtures/plan-check/` (10 graphs); edits to `tools/export_run_report.py` (`parse_items` also returns `wave`, `depends_on`, `writes` when present) and `tools/render_run_dashboard.py` (inline SVG dependency graph).
- Rules: write-scope-overlap (24, fail), shared-file-unowned (93, warn), missing-write-scope / broad-write-scope (22, warn), unknown-dependency / dependency-cycle / wave-order / duplicate-id (22, fail), recommended-mode (21), mode-oversized / mode-undersized (91, warn), run-estimate (90).
- Orchestrator verification: `python3 -m unittest tests.test_plan_check tests.test_tools` -> 22 tests OK. Live run on run-01: 0 fail, 0 warn, recommends full, estimates 23 workers and 1.26-1.39M tokens.
- Gaps the builder reported: writes are declarations, not enforced (scope_check, SEC-02, covers the diff side); glob overlap is conservative; layers are inferred from path words; the estimate ignores repair rounds and comes from small benchmark builds; no time estimate because traces record no wall-clock time.
- Note for the backlog: idea 90 stays Partial (cost estimate yes, time estimate no).
