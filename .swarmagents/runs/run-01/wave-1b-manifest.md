# Wave 1b manifest

Released early: the first three wave-1a results all followed the shared brief and the check-results contract, so there was no reason to hold the second half back. No item in this wave depends on any other item or on an unfinished wave-1a item.

| Item | Agent | Model | Context | Write scope |
|---|---|---|---|---|
| WEB-06 | builder | claude-sonnet-5-5 | fresh | scripts/session_audit.py, tests/test_session_audit.py, tests/fixtures/session-audit/ |
| WEB-07 | builder | claude-sonnet-5-5 | fresh | scripts/form_audit.py, tests/test_form_audit.py, tests/fixtures/form-audit/ |
| WEB-08 | builder | claude-sonnet-5-5 | fresh | scripts/perf_audit.py, tests/test_perf_audit.py, tests/fixtures/perf-audit/ |
| DOC-03 | builder | claude-sonnet-5-5 | fresh | scripts/office_audit.py, tests/test_office_audit.py, tests/fixtures/office-audit/ |
| API-02 | builder | claude-sonnet-5-5 | fresh | scripts/cli_audit.py, scripts/deploy_verify.py, their tests, tests/fixtures/cli-audit/ |
| DB-01 | builder | claude-sonnet-5-5 | fresh | scripts/db_audit.py, tests/test_db_audit.py, tests/fixtures/db-audit/ |
| SEC-02 | builder | claude-sonnet-5-5 | fresh | tools/injection_scan.py, tools/scope_check.py, tools/decision_log.py, tests/test_swarm_safety.py, tests/fixtures/swarm-safety/ |
| SWM-02 | builder | claude-sonnet-5-5 | fresh | tools/replay_run.py, tools/search_runs.py, tools/run_metrics.py, tests/test_run_history.py, tests/fixtures/run-history/ |
| SWM-03 | builder | claude-sonnet-5-5 | fresh | tools/contract_check.py, tools/doctor.py, tools/validate_config.py, .swarmagents.example.yml, references/contracts.md, references/starter-plans.md, tests/test_contract_doctor.py, tests/fixtures/contract-check/ |
| PUB-01 | builder | claude-sonnet-5-5 | fresh | tools/render_benchmark_page.py, tests/test_benchmark_page.py, docs/benchmarks/index.html |

Shared interfaces fixed before dispatch: check-results v1 (`_report.py`), `tests/_helpers.py`, the inline work-graph format, the `decisions.jsonl` line shape (SEC-02 writes it, SWM-02 reads it), and the `policy.forbidden_paths` config key (SWM-03 defines it, SEC-02 reads it).

Overlap check: no two items share a write path. `contracts.md` was edited earlier by WEB-01's click-audit work on the previous branch; in this run only SWM-03 writes it.
