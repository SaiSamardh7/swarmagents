# Ideas backlog

112 ideas for swarmagents and for projects it can help build. Each one carries an honest status, checked against the repository on 2026-12-18, so this page never claims more than the code does. **Shipped** means the code and its tests are in this repo; it does not mean the check is complete, and the note says what it leaves out. The [roadmap](roadmap.md) holds the few items already committed to; this page is the wider pool they are picked from.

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
| 1 | Phone, tablet, and desktop layout checks | Shipped | [`layout_audit.py`](../skills/swarmagents/scripts/layout_audit.py) renders each page at phone, tablet and desktop sizes and flags sideways scroll, clipped, off-screen and overlapping text, and small tap targets; [`test_layout_audit.py`](../tests/test_layout_audit.py) |
| 2 | Chrome, Safari/WebKit, and Firefox checks | Shipped | `--browser chromium,webkit,firefox` on [`click_audit.py`](../skills/swarmagents/scripts/click_audit.py); the other browser checks run in Chromium only |
| 3 | Every button and link click check | Shipped | [`click_audit.py`](../skills/swarmagents/scripts/click_audit.py), tested by [`test_click_audit.py`](../tests/test_click_audit.py) |
| 4 | Save-and-reload persistence check | Shipped | `--check-reload` on [`click_audit.py`](../skills/swarmagents/scripts/click_audit.py) flags a saved change that is gone after a reload. It compares visible text, so it shows the page remembers, not that a server stored it |
| 5 | Slow-network and offline behavior | Shipped | `--network offline` flags a failed request that showed nothing; `--network slow` warns when a click gives no feedback within 500 ms ([`click_audit.py`](../skills/swarmagents/scripts/click_audit.py)) |
| 6 | Empty, invalid, long, and emoji form inputs | Shipped | [`form_audit.py`](../skills/swarmagents/scripts/form_audit.py), tested by [`test_form_audit.py`](../tests/test_form_audit.py); multi-step flows, uploads and custom widgets are skipped, not judged, and per-field empty attempts run only for fields marked required |
| 7 | Keyboard-only navigation | Shipped | [`a11y_audit.py`](../skills/swarmagents/scripts/a11y_audit.py) presses Tab through the page: unreachable controls, keyboard traps, invisible focus |
| 8 | Screen-reader labels and heading order | Shipped | [`a11y_audit.py`](../skills/swarmagents/scripts/a11y_audit.py): missing alt text, unnamed controls, unlabeled fields, heading order, landmarks. It computes accessible names; it does not drive a real screen reader |
| 9 | Color contrast and visible focus checks | Shipped | [`a11y_audit.py`](../skills/swarmagents/scripts/a11y_audit.py): WCAG AA contrast and focus visibility; text over gradients or images is reported as skipped |
| 10 | Before-and-after screenshot comparisons | Shipped | [`visual_diff.py`](../skills/swarmagents/scripts/visual_diff.py) `snapshot` and `compare`, tested by [`test_visual_diff.py`](../tests/test_visual_diff.py) |
| 11 | Console error and failed network-request checks | Shipped | The click audit reports JS errors, console errors, failed requests, and HTTP 4xx/5xx, on load and per click |
| 12 | Broken image and missing font checks | Shipped | Broken images in the click audit's junk scan; fonts that fail or fall back in [`layout_audit.py`](../skills/swarmagents/scripts/layout_audit.py). Only fonts declared with `@font-face` are known |
| 13 | Real 404 and error-page checks | Shipped | [`launch_audit.py`](../skills/swarmagents/scripts/launch_audit.py): a missing page must answer 404, and a bare server 404 page is a warning. Needs a URL: on a directory target it judges its own built-in server, not yours |
| 14 | Page title, description, favicon, and link-preview checks | Shipped | [`launch_audit.py`](../skills/swarmagents/scripts/launch_audit.py): description, favicon, social-preview tags, duplicate titles, a preview image that does not load |
| 15 | Spelling, terminology, and product-name consistency | Partial | [`launch_audit.py`](../skills/swarmagents/scripts/launch_audit.py) flags inconsistent product naming, doubled words and mixed spellings; there is no dictionary spell check |
| 16 | Production build scan for `localhost` links and secrets | Shipped | `--production` on [`launch_audit.py`](../skills/swarmagents/scripts/launch_audit.py) fails localhost links; `--built` on [`secret_scan.py`](../skills/swarmagents/scripts/secret_scan.py) scans shipped files for secrets |
| 17 | Cookie, login, logout, and session checks | Shipped | [`session_audit.py`](../skills/swarmagents/scripts/session_audit.py), tested by [`test_session_audit.py`](../tests/test_session_audit.py) against good and bad login apps; Chromium only |
| 18 | Date, time-zone, and language checks | Shipped | [`session_audit.py`](../skills/swarmagents/scripts/session_audit.py) reloads the page under several time zones and locales: invalid dates, raw timestamps, times that ignore the viewer's zone, ambiguous numeric dates |

## B. Making the swarm smarter

| # | Idea | Status | Notes |
|---:|---|---|---|
| 19 | Visual page showing the plan and task dependencies | Shipped | [`render_run_dashboard.py`](../tools/render_run_dashboard.py) draws the dependency graph from the work graph's `wave` and `depends_on` |
| 20 | Live worker, cost, and progress dashboard | Partial | Static page only; live views are [roadmap](roadmap.md) item 1 |
| 21 | Automatic choice of Direct, Solo, Lean, or Full mode | Shipped | `mode: auto` in SKILL.md, and [`plan_check.py`](../tools/plan_check.py) reports the mode the work graph implies with its evidence. The orchestrator still makes the choice |
| 22 | Suggested task boundaries and file ownership | Partial | [`plan_check.py`](../tools/plan_check.py) flags missing and over-broad write scopes, and [starter-plans.md](../skills/swarmagents/references/starter-plans.md) gives boundaries for five common projects; nothing proposes boundaries for a new project |
| 23 | Separate Git worktree for each builder | Rule | SKILL.md allows isolated files or a worktree per builder; nothing creates them |
| 24 | Warning when two tasks may edit the same files | Shipped | [`plan_check.py`](../tools/plan_check.py) fails two items that can run together and write the same path; [`test_plan_check.py`](../tests/test_plan_check.py) |
| 25 | Shared API and design-contract checker | Shipped | [`contract_check.py`](../tools/contract_check.py) validates contract artifacts against [contracts.md](../skills/swarmagents/references/contracts.md) and fails version drift between items; [`api_audit.py`](../skills/swarmagents/scripts/api_audit.py) checks a running API against its spec. Design tokens are not checked |
| 26 | Starter plans for common apps and sites | Shipped | [starter-plans.md](../skills/swarmagents/references/starter-plans.md): five plans whose work graphs a test checks for overlaps and unknown dependencies |
| 27 | Reuse of unchanged context to reduce token use | Partial | Workers get compact task packets and path references; the hash cache is roadmap item 4 |
| 28 | Model selection based on task difficulty and cost | Rule | [model-routing-and-cost.md](../skills/swarmagents/references/model-routing-and-cost.md): tiers per role, escalation only on evidence |
| 29 | Pause, resume, and replay a run | Partial | [`replay_run.py`](../tools/replay_run.py) replays a run and prints the exact resume plan; there is no pause command, which needs a runtime |
| 30 | Project memory for recurring requirements and decisions | Rule | `.swarmagents/memory.md` in SKILL.md |
| 31 | Searchable history of previous runs | Shipped | [`search_runs.py`](../tools/search_runs.py), tested by [`test_run_history.py`](../tests/test_run_history.py) |
| 32 | Explanation of why each task or agent was chosen | Partial | Work items and wave manifests carry an optional `rationale`, and [`contract_check.py`](../tools/contract_check.py) warns when an item has none; nothing writes the explanation |

## C. Checks for research, documents, and analysis

| # | Idea | Status | Notes |
|---:|---|---|---|
| 33 | Verify that cited links open | Shipped | [`cite_audit.py`](../skills/swarmagents/scripts/cite_audit.py) fetches every cited link once: dead, refused and soft-404 links, undefined and unused references |
| 34 | Check whether a source supports the cited claim | Partial | [`cite_audit.py`](../skills/swarmagents/scripts/cite_audit.py) checks that quotes and figures appear in the cited source; paraphrased claims are not checked |
| 35 | Detect contradictory figures across a report | Shipped | [`doc_audit.py`](../skills/swarmagents/scripts/doc_audit.py) `figure-contradiction`; a heuristic that only warns, and only within one file |
| 36 | Check headings, table of contents, and section references | Shipped | [`doc_audit.py`](../skills/swarmagents/scripts/doc_audit.py), tested by [`test_doc_audit.py`](../tests/test_doc_audit.py) |
| 37 | Recalculate tables and reported totals | Shipped | [`doc_audit.py`](../skills/swarmagents/scripts/doc_audit.py) re-adds Markdown table totals and percent columns; [`office_audit.py`](../skills/swarmagents/scripts/office_audit.py) does the same for spreadsheets |
| 38 | Re-run an analysis from its source data | Partial | [`office_audit.py`](../skills/swarmagents/scripts/office_audit.py) recomputes simple spreadsheet formulas and the counts, totals and averages a report states about a CSV; free-form analysis is out of scope |
| 39 | Flag spreadsheet formula errors and hard-coded values | Shipped | [`office_audit.py`](../skills/swarmagents/scripts/office_audit.py), tested by [`test_office_audit.py`](../tests/test_office_audit.py) on workbooks built in the test. Not yet tried on a formula-bearing file saved by Excel, Numbers or LibreOffice |
| 40 | Check slides against their source document | Partial | [`office_audit.py`](../skills/swarmagents/scripts/office_audit.py) flags slide figures that appear nowhere in the source, duplicate titles and empty slides; prose claims on slides are not compared |
| 41 | Find unsupported claims and missing citations | Partial | [`cite_audit.py`](../skills/swarmagents/scripts/cite_audit.py) flags statistics, superlatives and "studies show" sentences with no citation; whether a source supports a paraphrase is 34 |
| 42 | Check dates, units, currencies, and definitions for consistency | Shipped | [`doc_audit.py`](../skills/swarmagents/scripts/doc_audit.py): mixed date formats, ambiguous dates, currency notations, units and abbreviations defined two ways |

## D. Getting it into other people's workflows

| # | Idea | Status | Notes |
|---:|---|---|---|
| 43 | GitHub check on every pull request | Partial | A composite action ships in [`.github/actions/swarmagents-check`](../.github/actions/swarmagents-check/) with an [example workflow](../examples/github-action/); both are structure-tested only and have never run on GitHub |
| 44 | Pull-request comment with failures and screenshots | Partial | `check.py comment` writes the markdown summary and the action posts it; the posting step has never run on GitHub, and screenshots are linked through the uploaded artifact, not embedded |
| 45 | Standalone `swarmagents check` command | Shipped | [`check.py`](../skills/swarmagents/scripts/check.py) `run` starts every check the targets allow and writes one combined report; [`test_check_umbrella.py`](../tests/test_check_umbrella.py) |
| 46 | Editor integration showing task and gate status | Idea | |
| 47 | Reusable GitHub Actions workflow | Partial | Same as 43: the reusable action exists and is untested on GitHub |
| 48 | Shareable HTML or PDF run report | Shipped | HTML reports from every check and the run dashboard; `check.py pdf` and `--pdf` print any of them to PDF through Chromium |
| 49 | Public benchmark and demo results page | Partial | [docs/benchmarks/index.html](benchmarks/index.html) is generated from the committed traces by [`render_benchmark_page.py`](../tools/render_benchmark_page.py) and a test fails when it goes stale; it is not published anywhere |
| 50 | Templates for different project types | Shipped | Same as 26 |
| 51 | One-command installation and configuration check | Shipped | [`doctor.py`](../tools/doctor.py) checks Python, git, the skill install, the config, Playwright, the browser and every check script, with the fix command for each |
| 52 | API or plugin interface for other tools to trigger checks | Shipped | Every check writes `results.json` in one documented shape ([checks.md](../skills/swarmagents/references/checks.md)) with fixed exit codes, and [`check.py`](../skills/swarmagents/scripts/check.py) runs them from one command and a JSON config |

## E. Backend and data checks

| # | Idea | Status | Notes |
|---:|---|---|---|
| 53 | Good and bad input tests for each endpoint | Shipped | [`api_audit.py`](../skills/swarmagents/scripts/api_audit.py) builds valid requests from an OpenAPI 3 JSON spec and sends deliberately invalid ones; [`test_api_audit.py`](../tests/test_api_audit.py) |
| 54 | API contract checks between frontend and backend | Shipped | [`api_audit.py`](../skills/swarmagents/scripts/api_audit.py) checks responses against the spec's schemas and finds frontend calls the spec does not define |
| 55 | Authentication and authorization checks | Partial | [`api_audit.py`](../skills/swarmagents/scripts/api_audit.py) probes authentication (no credentials, a bad token); it does not test whether one user can reach another's data |
| 56 | Database migration and rollback checks | Shipped | [`db_audit.py`](../skills/swarmagents/scripts/db_audit.py) applies migrations, rolls them back and re-applies them on a temporary copy. SQLite only |
| 57 | Data integrity and duplicate-record checks | Shipped | [`db_audit.py`](../skills/swarmagents/scripts/db_audit.py): integrity, orphan rows, duplicate rows and keys, empty required values. SQLite only |
| 58 | Webhook signature and retry checks | Partial | [`api_audit.py`](../skills/swarmagents/scripts/api_audit.py) checks unsigned, wrongly signed and replayed deliveries; it does not test the sender's retry behavior |
| 59 | Background-job failure checks | Idea | |
| 60 | Rate-limit and timeout behavior checks | Shipped | [`api_audit.py`](../skills/swarmagents/scripts/api_audit.py): `--rate-limit-probe`, missing Retry-After, slow responses and requests that never answer |
| 61 | Backup and restore rehearsal | Shipped | [`db_audit.py`](../skills/swarmagents/scripts/db_audit.py) backs up, restores and compares table by table, and checks an existing backup against the live data. SQLite only |
| 62 | CLI command and exit-code checks | Shipped | [`cli_audit.py`](../skills/swarmagents/scripts/cli_audit.py), tested by [`test_cli_audit.py`](../tests/test_cli_audit.py) on fixture programs only |

## F. Security and privacy checks

| # | Idea | Status | Notes |
|---:|---|---|---|
| 63 | Secret scan across source and shipped files | Shipped | [`secret_scan.py`](../skills/swarmagents/scripts/secret_scan.py) over source, built output (`--built`) and logs (`--logs`), with redacted evidence (at most a quarter of a value, and nothing of one under 8 characters); [`test_secret_scan.py`](../tests/test_secret_scan.py). Generic passwords are flagged only when the value looks random |
| 64 | Dependency vulnerability checks | Partial | [`dep_audit.py`](../skills/swarmagents/scripts/dep_audit.py) checks lockfiles, unpinned dependencies and version ranges with no lockfile itself, and reports known vulnerabilities only when `pip-audit` or `npm` is installed; otherwise it says it could not check |
| 65 | Unsafe permission and exposed-route checks | Partial | [`launch_audit.py`](../skills/swarmagents/scripts/launch_audit.py) fails exposed paths such as `.env` and `.git` and warns on directory listings; [`api_audit.py`](../skills/swarmagents/scripts/api_audit.py) fails secured endpoints that answer without credentials. File and cloud permissions are not checked |
| 66 | Sensitive-data leakage in logs and reports | Shipped | `--logs` on [`secret_scan.py`](../skills/swarmagents/scripts/secret_scan.py) scans logs and reports for secrets and personal data; the SKILL.md rule stays |
| 67 | Prompt-injection checks for agent inputs | Shipped | [`injection_scan.py`](../tools/injection_scan.py) screens text bound for a worker; a heuristic that cannot prove text is safe, and attack text quoted in a code fence is a warning only |
| 68 | Worker file and tool-permission checks | Partial | [`scope_check.py`](../tools/scope_check.py) fails files changed outside a worker's write scope or inside protected paths, judged from git after the worker returns (a git-ignored file such as `.env` is a warning only); it does not stop a write as it happens, and tool permissions are not checked |
| 69 | Approval audit for push, PR, merge, and deploy | Shipped | The approval gate in SKILL.md (eval scenarios 01, 02 and 08), and `audit` in [`decision_log.py`](../tools/decision_log.py) fails any push, pull request, merge or deploy unless the log holds an approving verdict from the user for that exact action and target, requested after both gates passed, used once, and not withdrawn by a later refusal. It audits the log the orchestrator keeps, so it shows the record is consistent, not that nothing happened outside it |
| 70 | Tamper-evident record of run decisions | Shipped | [`decision_log.py`](../tools/decision_log.py) keeps a hash-chained `decisions.jsonl` and `verify` names the first altered entry. It cannot detect a rewrite of the whole log and its recorded head |

## G. Performance and launch readiness

| # | Idea | Status | Notes |
|---:|---|---|---|
| 71 | Page-load and bundle-size budgets | Shipped | [`perf_audit.py`](../skills/swarmagents/scripts/perf_audit.py): transfer budgets for the page, scripts, styles, images and fonts, plus request count, compression and cache headers |
| 72 | Slow-device performance checks | Shipped | [`perf_audit.py`](../skills/swarmagents/scripts/perf_audit.py) reloads under CPU slowdown and reports median paint times, blocking time and layout shift. Lab numbers on the local machine, not field data |
| 73 | Image size and format checks | Shipped | [`layout_audit.py`](../skills/swarmagents/scripts/layout_audit.py): oversized, heavy and old-format images, and images with no dimensions |
| 74 | Accessibility and SEO launch checklist | Shipped | The go-live checklist in [`launch_audit.py`](../skills/swarmagents/scripts/launch_audit.py), with [`a11y_audit.py`](../skills/swarmagents/scripts/a11y_audit.py) for the accessibility half |
| 75 | Broken-link crawl across the whole site | Partial | The click audit crawls up to 15 same-origin pages (`--max-pages`) and checks external links |
| 76 | Staging smoke test after deployment | Shipped | [`deploy_verify.py`](../skills/swarmagents/scripts/deploy_verify.py) smoke-tests paths for error pages, empty pages, redirect loops and slow responses; GET only |
| 77 | Production health and error checks | Partial | [`deploy_verify.py`](../skills/swarmagents/scripts/deploy_verify.py) checks the health endpoint and its component statuses; it does not watch error rates over time |
| 78 | Verify the deployed version matches the approved commit | Shipped | [`deploy_verify.py`](../skills/swarmagents/scripts/deploy_verify.py) `--expect-commit`; an unreadable version is a warning, never a pass |

## H. Measuring whether the swarm helps

| # | Idea | Status | Notes |
|---:|---|---|---|
| 79 | Compare solo versus swarm runs on the same task | Shipped | [n=3 results](benchmark-results-2026-12-11-n3.md) and the [cross-tool run](benchmark-results-2026-12-11-crosstool.md) |
| 80 | Track total cost, elapsed time, and successful outcomes | Shipped | Per-agent traces in `evals/benchmark-runs/`, re-summed by `tests/test_proof.py` |
| 81 | Measure how often repairs introduce new failures | Shipped | [`run_metrics.py`](../tools/run_metrics.py) compares later defects in repaired and unrepaired runs from the committed traces. It reports association in a small sample, not cause |
| 82 | Track which checks catch real defects | Partial | [`run_metrics.py`](../tools/run_metrics.py) tallies defects by the stage that caught them; the traces do not record which check caught a defect |
| 83 | Compare model choices by task type | Partial | [`run_metrics.py`](../tools/run_metrics.py) reports tokens and outcomes per task and model; the benchmark never varied the model alone, so this is not a ranking |
| 84 | Export reproducible benchmark traces | Shipped | Same as 80; [benchmark-plan.md](benchmark-plan.md) preregistered the protocol |

## I. Features to add to swarmagents

Several overlap with earlier sections; the notes point to them.

| # | Idea | Status | Notes |
|---:|---|---|---|
| 85 | Live run dashboard | Partial | Same as 20 |
| 86 | Isolated worker host | Idea | Roadmap item 2 |
| 87 | Codex, Claude, and Copilot adapters | Partial | Claude Code plugin, and Codex via [`agents/openai.yaml`](../skills/swarmagents/agents/openai.yaml); no Copilot; roadmap item 3 |
| 88 | Provider-backed coding workers | Idea | |
| 89 | Guarded PR, merge, and deploy actions | Partial | The approval gate is a Rule, and `audit` in [`decision_log.py`](../tools/decision_log.py) detects an unapproved action afterwards; nothing blocks the action itself |
| 90 | Dry-run planner with time and cost estimates | Partial | [`plan_check.py`](../tools/plan_check.py) checks a work graph before any worker starts and prints a labeled token estimate; there is no time estimate |
| 91 | Automatic task sizing and execution-mode selection | Shipped | Same as 21 |
| 92 | Contract change impact analysis | Partial | The recovery loop's blast-radius step is a Rule; [`contract_check.py`](../tools/contract_check.py) fails items left on an older contract version |
| 93 | File collision prediction | Shipped | Same as 24 |
| 94 | Content-hash context cache | Idea | Roadmap item 4 |
| 95 | Run replay and debugging | Shipped | [`replay_run.py`](../tools/replay_run.py); see 29 for what is missing |
| 96 | Project policy as code | Partial | A validated `policy:` section in `.swarmagents.yml`: [`scope_check.py`](../tools/scope_check.py) enforces `forbidden_paths` and [`check.py`](../skills/swarmagents/scripts/check.py) enforces `required_checks`; `max_files_per_item` is validated but nothing enforces it, and there is no general policy language |
| 97 | Secret and prompt-injection defenses | Shipped | Same as 66 and 67 |
| 98 | Adaptive model routing | Rule | Same as 28 |
| 99 | Config doctor and setup wizard | Shipped | [`doctor.py`](../tools/doctor.py); `--init` writes a starter `.swarmagents.yml` and never overwrites one |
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
| Shipped | 62 |
| Rule | 4 |
| Partial | 29 |
| Idea | 5 |
| Shown | 6 |
| Not yet shown | 6 |

`tests/test_structure.py` recounts this table from the rows above and checks every link, so a status change that skips the tally fails CI.
