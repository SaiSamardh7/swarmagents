# Wave 2 manifest

| Item | Agent | Model | Context | Write scope |
|---|---|---|---|---|
| DST-01 | builder | claude-sonnet-5-5 | fresh | scripts/check.py, tests/test_check_umbrella.py, .github/actions/swarmagents-check/, examples/github-action/ |

Released with 18 of 20 wave-1 items verified. The two outstanding scripts (session_audit, office_audit) already exposed their final command lines, and the builder was told not to depend on their tests.

## Barrier result

- All 21 builder results verified by the orchestrator re-running each test module.
- Full suite: 448 tests OK with Playwright (Chromium, WebKit and Firefox installed), OK with 105 skipped under plain python3, demo 31 OK.
- Orchestrator integration changes after the builders returned: removed a secret-shaped literal from a committed fixture; `tests/test_proof.py` skips `data:` URLs; `render_benchmark_page.py` no longer uses a Python 3.10-only argument; `click_audit.py` shows `--help` without Playwright, exits 2 when it cannot run, and accepts `--quiet`; five checks' default report folders renamed to `<name>-report`; idea numbers corrected in the check registry; README, CONTRIBUTING, SKILL.md, skill README, `references/checks.md`, the backlog statuses, eval scenario 10, `.gitignore`.
- Known and not caused by this run: on Python 3.9, `tests.test_proof` fails for the committed `gstack/t4` benchmark output (another tool's code, unchanged here). CI runs Python 3.12.
