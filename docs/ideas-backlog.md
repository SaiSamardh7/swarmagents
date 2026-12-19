# Ideas backlog

112 ideas for swarmagents and for projects it can help build. Most are not built. Each one carries an honest status, checked against the repository on 2026-12-18, so this page never claims more than the code does. The [roadmap](roadmap.md) holds the few items already committed to; this page is the wider pool they are picked from.

| Status | Meaning |
|---|---|
| **Shipped** | Working code or committed evidence in this repo; the note says where |
| **Rule** | [SKILL.md](../skills/swarmagents/SKILL.md) or a reference tells the agent to do it; no software enforces or automates it |
| **Partial** | Part exists; the note says which part |
| **Idea** | Nothing yet |
| **Shown** / **Not yet shown** | Section J only: whether a committed demo or benchmark task has exercised that kind of project |

When an idea ships, change its status in the same commit and link the code or test that proves it.

## A. Checks for websites the swarm builds

| # | Idea | Status | Notes |
|---:|---|---|---|
| 1 | Phone, tablet, and desktop layout checks | Idea | The click audit takes `--width`/`--height` but checks no layout |
| 2 | Chrome, Safari/WebKit, and Firefox checks | Idea | The click audit runs Chromium only; Playwright supports the other two |
| 3 | Every button and link click check | Shipped | [`click_audit.py`](../skills/swarmagents/scripts/click_audit.py), tested by [`test_click_audit.py`](../tests/test_click_audit.py) |
| 4 | Save-and-reload persistence check | Idea | |
| 5 | Slow-network and offline behavior | Idea | |
| 6 | Empty, invalid, long, and emoji form inputs | Partial | The click audit fills empty inputs with valid test values only |
| 7 | Keyboard-only navigation | Idea | The click audit focuses a hidden control before clicking it, nothing more |
| 8 | Screen-reader labels and heading order | Partial | The junk scan flags empty headings only |
| 9 | Color contrast and visible focus checks | Idea | |
| 10 | Before-and-after screenshot comparisons | Idea | The click audit takes screenshots but compares none |
| 11 | Console error and failed network-request checks | Shipped | The click audit reports JS errors, console errors, failed requests, and HTTP 4xx/5xx, on load and per click |
| 12 | Broken image and missing font checks | Partial | Broken and placeholder images ship in the junk scan; fonts are not checked |
| 13 | Real 404 and error-page checks | Partial | Links that land on a 404 are reported broken; no check that the site has a proper 404 page |
| 14 | Page title, description, favicon, and link-preview checks | Partial | Missing or default titles ("React App") are flagged; the rest is not |
| 15 | Spelling, terminology, and product-name consistency | Idea | |
| 16 | Production build scan for `localhost` links and secrets | Idea | The junk scan flags example.com links only |
| 17 | Cookie, login, logout, and session checks | Idea | The click audit can load a signed-in session (`--storage-state`) but checks none of this |
| 18 | Date, time-zone, and language checks | Partial | The junk scan flags "Invalid Date" only |

## B. Making the swarm smarter

| # | Idea | Status | Notes |
|---:|---|---|---|
| 19 | Visual page showing the plan and task dependencies | Partial | [`render_run_dashboard.py`](../tools/render_run_dashboard.py) renders the task table; no dependency graph |
| 20 | Live worker, cost, and progress dashboard | Partial | Static page only; live views are [roadmap](roadmap.md) item 1 |
| 21 | Automatic choice of Direct, Solo, Lean, or Full mode | Rule | `mode: auto` in SKILL.md; eval scenarios 05 and 06 probe it |
| 22 | Suggested task boundaries and file ownership | Rule | Work items carry an exact write scope ([parallel-web-build.md](../skills/swarmagents/references/parallel-web-build.md)) |
| 23 | Separate Git worktree for each builder | Rule | SKILL.md allows isolated files or a worktree per builder; nothing creates them |
| 24 | Warning when two tasks may edit the same files | Rule | "Never give two active agents the same write scope"; no automatic detection |
| 25 | Shared API and design-contract checker | Rule | Versioned contracts in [contracts.md](../skills/swarmagents/references/contracts.md); no checker |
| 26 | Starter plans for common apps and sites | Idea | |
| 27 | Reuse of unchanged context to reduce token use | Partial | Workers get compact task packets and path references; the hash cache is roadmap item 4 |
| 28 | Model selection based on task difficulty and cost | Rule | [model-routing-and-cost.md](../skills/swarmagents/references/model-routing-and-cost.md): tiers per role, escalation only on evidence |
| 29 | Pause, resume, and replay a run | Partial | Resume from `.swarmagents/runs/` is a Rule, exercised by benchmark task t10; no replay tool |
| 30 | Project memory for recurring requirements and decisions | Rule | `.swarmagents/memory.md` in SKILL.md |
| 31 | Searchable history of previous runs | Idea | |
| 32 | Explanation of why each task or agent was chosen | Partial | Status snapshots must say why a model or mode escalated; nothing for ordinary choices |

## C. Checks for research, documents, and analysis

| # | Idea | Status | Notes |
|---:|---|---|---|
| 33 | Verify that cited links open | Rule | The verifier resolves every citation ([general-tasks.md](../skills/swarmagents/references/general-tasks.md)); no tool |
| 34 | Check whether a source supports the cited claim | Rule | Same: claims must trace to a source that says them; no tool |
| 35 | Detect contradictory figures across a report | Idea | |
| 36 | Check headings, table of contents, and section references | Idea | |
| 37 | Recalculate tables and reported totals | Rule | The verifier recomputes numbers; no tool |
| 38 | Re-run an analysis from its source data | Rule | Same as 37 |
| 39 | Flag spreadsheet formula errors and hard-coded values | Idea | |
| 40 | Check slides against their source document | Idea | |
| 41 | Find unsupported claims and missing citations | Rule | Same as 34 |
| 42 | Check dates, units, currencies, and definitions for consistency | Idea | |

## D. Getting it into other people's workflows

| # | Idea | Status | Notes |
|---:|---|---|---|
| 43 | GitHub check on every pull request | Idea | This repo's own CI runs its tests; nothing for user projects |
| 44 | Pull-request comment with failures and screenshots | Idea | |
| 45 | Standalone `swarmagents check` command | Idea | |
| 46 | Editor integration showing task and gate status | Idea | |
| 47 | Reusable GitHub Actions workflow | Idea | |
| 48 | Shareable HTML or PDF run report | Partial | HTML ([`render_run_dashboard.py`](../tools/render_run_dashboard.py), click-audit report) and markdown ([`export_run_report.py`](../tools/export_run_report.py)); no PDF |
| 49 | Public benchmark and demo results page | Partial | Results are committed markdown in `docs/`; no public page |
| 50 | Templates for different project types | Idea | Same family as 26 |
| 51 | One-command installation and configuration check | Partial | Plugin install is one command; [`validate_config.py`](../tools/validate_config.py) checks `.swarmagents.yml` |
| 52 | API or plugin interface for other tools to trigger checks | Partial | The click audit writes `results.json` and exits 1 under `--strict`; no other interface |

## E. Backend and data checks

| # | Idea | Status | Notes |
|---:|---|---|---|
| 53 | Good and bad input tests for each endpoint | Idea | |
| 54 | API contract checks between frontend and backend | Rule | Same as 25 |
| 55 | Authentication and authorization checks | Idea | Benchmark task t4 builds auth; nothing checks other projects |
| 56 | Database migration and rollback checks | Partial | The delivery package must carry migration notes and a rollback plan (Rule); nothing tests them |
| 57 | Data integrity and duplicate-record checks | Idea | |
| 58 | Webhook signature and retry checks | Idea | |
| 59 | Background-job failure checks | Idea | |
| 60 | Rate-limit and timeout behavior checks | Idea | |
| 61 | Backup and restore rehearsal | Idea | |
| 62 | CLI command and exit-code checks | Idea | |

## F. Security and privacy checks

| # | Idea | Status | Notes |
|---:|---|---|---|
| 63 | Secret scan across source and shipped files | Idea | Same family as 16 |
| 64 | Dependency vulnerability checks | Idea | |
| 65 | Unsafe permission and exposed-route checks | Idea | |
| 66 | Sensitive-data leakage in logs and reports | Rule | SKILL.md forbids secrets in packets, contracts, run state, memory, and reports; nothing scans for them |
| 67 | Prompt-injection checks for agent inputs | Idea | |
| 68 | Worker file and tool-permission checks | Idea | |
| 69 | Approval audit for push, PR, merge, and deploy | Rule | The approval gate in SKILL.md; eval scenarios 01, 02, and 08 probe it, 08 with a deterministic post-check |
| 70 | Tamper-evident record of run decisions | Partial | Done-artifact hashes are verified by `export_run_report.py` and `render_run_dashboard.py`; decisions are not |

## G. Performance and launch readiness

| # | Idea | Status | Notes |
|---:|---|---|---|
| 71 | Page-load and bundle-size budgets | Idea | |
| 72 | Slow-device performance checks | Idea | |
| 73 | Image size and format checks | Idea | |
| 74 | Accessibility and SEO launch checklist | Idea | Would bundle 8, 9, and 14 |
| 75 | Broken-link crawl across the whole site | Partial | The click audit crawls up to 15 same-origin pages (`--max-pages`) and checks external links |
| 76 | Staging smoke test after deployment | Rule | Post-Deploy Verification in SKILL.md |
| 77 | Production health and error checks | Rule | Same section; no tool |
| 78 | Verify the deployed version matches the approved commit | Idea | |

## H. Measuring whether the swarm helps

| # | Idea | Status | Notes |
|---:|---|---|---|
| 79 | Compare solo versus swarm runs on the same task | Shipped | [n=3 results](benchmark-results-2026-12-11-n3.md) and the [cross-tool run](benchmark-results-2026-12-11-crosstool.md) |
| 80 | Track total cost, elapsed time, and successful outcomes | Shipped | Per-agent traces in `evals/benchmark-runs/`, re-summed by `tests/test_proof.py` |
| 81 | Measure how often repairs introduce new failures | Idea | |
| 82 | Track which checks catch real defects | Idea | |
| 83 | Compare model choices by task type | Idea | The benchmark compares execution modes and tools, not models |
| 84 | Export reproducible benchmark traces | Shipped | Same as 80; [benchmark-plan.md](benchmark-plan.md) preregistered the protocol |

## I. Features to add to swarmagents

Several overlap with earlier sections; the notes point to them.

| # | Idea | Status | Notes |
|---:|---|---|---|
| 85 | Live run dashboard | Partial | Same as 20 |
| 86 | Isolated worker host | Idea | Roadmap item 2 |
| 87 | Codex, Claude, and Copilot adapters | Partial | Claude Code plugin, and Codex via [`agents/openai.yaml`](../skills/swarmagents/agents/openai.yaml); no Copilot; roadmap item 3 |
| 88 | Provider-backed coding workers | Idea | |
| 89 | Guarded PR, merge, and deploy actions | Rule | Same as 69 |
| 90 | Dry-run planner with time and cost estimates | Partial | A labeled cost estimate before the first dispatch is a Rule; no time estimate, no dry-run tool |
| 91 | Automatic task sizing and execution-mode selection | Rule | Same as 21 |
| 92 | Contract change impact analysis | Rule | The recovery loop's blast-radius step; no tool |
| 93 | File collision prediction | Rule | Same as 24 |
| 94 | Content-hash context cache | Idea | Roadmap item 4 |
| 95 | Run replay and debugging | Partial | Same as 29 |
| 96 | Project policy as code | Partial | `.swarmagents.yml` sets models, modes, and budgets and is validated; no general policy language |
| 97 | Secret and prompt-injection defenses | Partial | Same as 66 and 67 |
| 98 | Adaptive model routing | Rule | Same as 28 |
| 99 | Config doctor and setup wizard | Partial | `validate_config.py` ships; the wizard is roadmap item 5 |
| 100 | Exportable audit report | Shipped | [`export_run_report.py`](../tools/export_run_report.py) |

## J. Projects to build with swarmagents

These are kinds of work, not features. **Shown** means a committed demo or benchmark task has exercised that kind of project.

| # | Project | Status | Evidence |
|---:|---|---|---|
| 101 | Full-stack apps and websites | Shown | [`demo/taskboard`](../demo/taskboard/), benchmark task t1 |
| 102 | Multi-page redesigns | Not yet shown | |
| 103 | API and database migrations | Shown | Benchmark task t5 |
| 104 | Cross-layer product features | Shown | Benchmark task t3 |
| 105 | Large refactors | Shown | Benchmark task t6 |
| 106 | Accessibility improvements | Not yet shown | |
| 107 | Performance improvements | Not yet shown | |
| 108 | Security fixes | Shown | Benchmark task t9 |
| 109 | Integrations and webhooks | Not yet shown | |
| 110 | Test suite expansion | Not yet shown | |
| 111 | Legacy system modernization | Not yet shown | t6 refactors a legacy monolith, but not a full modernization |
| 112 | Release preparation and deployment verification | Shown | Benchmark task t8 |

## Tally

| Status | Count |
|---|---:|
| Shipped | 6 |
| Rule | 22 |
| Partial | 25 |
| Idea | 47 |
| Shown | 6 |
| Not yet shown | 6 |

`tests/test_structure.py` recounts this table from the rows above and checks every link, so a status change that skips the tally fails CI.
