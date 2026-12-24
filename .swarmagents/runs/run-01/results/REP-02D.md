# Worker result: REP-02D (repair round 2)

- R21 fixed: `plan_check` mode advice counts only builder items and follows the widest wave of builders; a test extracts all five starter plans from `starter-plans.md` and asserts the advised mode equals the documented one. Three plan labels reworded to "Lean as drawn"; the CRUD plan's paths narrowed so the documented plan no longer warns.
- R23 fixed: a pair with a `done` item is not a write-scope collision.
- R22 fixed: the benchmark page shows "not recorded" for the 5 runs whose traces have no token figure and counts them; totals unchanged (12,268,322); page regenerated, `--check` passes, output byte-identical on a second run.
- R24 fixed: example config comment says `max_files_per_item` is not yet enforced.
- R25 fixed: `replay_run.py` reports an item with no id as a skip and continues. `search_runs.py` and `run_metrics.py` did not crash on the same input.
- R26 fixed: `doctor --init` refuses any existing path including a dangling symlink and creates the file exclusively.
- Orchestrator verification: 123 tests on 3.12, 97 on 3.9, `render_benchmark_page.py --check` exit 0, `plan_check` on run-01 0 fail.
