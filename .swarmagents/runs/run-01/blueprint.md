# Blueprint: build the buildable backlog (run-01)

**Goal.** Turn every idea in `docs/ideas-backlog.md` that can be a tool in this repo into working, tested code, and flip its status with a link to the proof. User-approved scope, 2026-12-18.

**Mode.** Persistent (Full staffing, durable state in this directory). Evidence: 19 independent, non-overlapping deliverables across web, document, API, data, security, and run-state layers; work spans sessions.

**Decisions (user).**
- D1 Scope: the ~80 buildable ideas. Out: ideas needing software outside this repo (#20/#85 live dashboard, #27/#94 context cache, #28/#98 runtime routing, #46 editor plugin, #59 background jobs, #86 worker host, #87 Copilot adapter, #88 provider workers) and the project types #101–112.
- D2 Packages: standard library plus Playwright only. Optional external CLIs (pip-audit, npm) are used only if already installed, and the tool says so when they are missing.
- D3 Models: orchestrator + code reviewer claude-opus-5-5; builders, QA owner claude-sonnet-5-5; QA helpers claude-haiku-5-5. Budget 8,000,000 tokens, ask at 100%.

**Assumptions (orchestrator).**
- A1 Checks that run in users' projects ship inside the skill (`skills/swarmagents/scripts/`); run-state tools stay in `tools/`.
- A2 Every check follows contract `check-results v1` (`skills/swarmagents/scripts/_report.py`): same results.json, same flags, same exit codes.
- A3 Heuristic checks report `warn`, not `fail`, when a false alarm is plausible; the backlog note for each says what it does not cover.
- A4 Builders never edit shared files (README, SKILL.md, contracts.md unless assigned, docs/, CI, `_report.py`, `tests/_helpers.py`); they return a doc blurb and the orchestrator integrates.

**Acceptance criteria.**
- AC-1 Each implemented idea has a rule in a script, a planted-defect fixture that the rule catches, and a look-alike the rule leaves alone, all asserted by a test.
- AC-2 Every new script emits `check-results v1` and honours `--strict` exit codes (0/1/2).
- AC-3 `python3 -m unittest discover -s tests` passes with Playwright installed, and passes with browser tests skipped when it is not.
- AC-4 No new package dependency; nothing imports outside the standard library except Playwright via `_report.require_playwright()`.
- AC-5 `docs/ideas-backlog.md` statuses and tally match what shipped; every Shipped/Partial note links the proof; README and SKILL.md describe the new checks.
- AC-6 `check.py` runs any subset of the checks and merges their verdicts (wave 2).
- AC-7 Nothing is pushed, published, or deployed without the named-action approval.

**Waves.** 0: contract + helpers (orchestrator). 1: 18 builders, independent write scopes. 2: `check.py`, GitHub Action, PDF export (depends on wave 1). Then QA gate, review gate, delivery package.

**Estimate (not a quote).** 3–7M tokens, from ~55k tokens/worker measured in `evals/benchmark-runs`, scaled for larger tools. Rates not configured: cost unknown.
