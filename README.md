<p align="center">
  <img src="assets/banner.webp" alt="swarmagents — Ship with gates, not vibes. Agent swarm, through QA / code-review / approval gates, to ship." width="100%">
</p>

# swarmagents

[![CI](https://github.com/SaiSamardh7/swarmagents/actions/workflows/ci.yml/badge.svg)](https://github.com/SaiSamardh7/swarmagents/actions/workflows/ci.yml)

One skill that turns your coding agent into a delivery team — with the safety rails most multi-agent setups skip. The same orchestration runs non-software work too: hand it a deep-research question, an analysis, or a large document and the builder roles become researchers and writers, with the verification, review, and approval gates unchanged ([how the roles map](skills/swarmagents/references/general-tasks.md)).

## Install

**Claude Code (plugin):**

```
/plugin marketplace add SaiSamardh7/swarmagents
/plugin install swarmagents@swarmagents
```

**Claude Code (manual):**

```bash
cp -r skills/swarmagents ~/.claude/skills/
```

**Codex:** [`agents/openai.yaml`](skills/swarmagents/agents/openai.yaml) exposes it as `$swarmagents`.

Invoke it as `/swarmagents:swarmagents` when installed as a plugin, or `/swarmagents` when copied in manually — or just describe a substantial build. Per-role models and budgets are recorded in `.swarmagents.yml` on the first run in a project; [`.swarmagents.example.yml`](.swarmagents.example.yml) documents every key if you would rather set them up front.

## Usage

Describe a substantial build — the orchestrator takes it from there:

```
/swarmagents Build a small task board: list, add, complete, and delete tasks.
Local persistence, no frameworks.
```

It clarifies intent (at most three questions), surfaces a blueprint, staffs parallel builders against versioned contracts, runs the QA and review gates, and then stops:

> Approve pushing branch `swarm/taskboard` to `origin` and creating a pull request against `main` with the prepared title and description?

Nothing external happens until you answer. That exact prompt and pipeline produced [`demo/taskboard`](demo/taskboard/) — the app and every orchestration artifact are committed in this repo.

## Table of Contents

- [Overview](#overview)
- [Examples](#examples)
- [Documentation](#documentation)
  - [The team](#the-team)
  - [The pipeline](#the-pipeline)
  - [Contracts](#contracts)
  - [Gates](#gates)
- [Evaluations](#evaluations)
  - [Benchmark results](#benchmark-results)
- [Proof, not promises](#proof-not-promises)

# Overview

swarmagents focuses on making agent **teamwork** governable: parallel where it's safe, gated where it matters. It does this through two primitive ideas:

- **Contracts** — every handoff between agents is a versioned, structured document: blueprint, work item, wave manifest, worker result. Shared interfaces can't be silently revised; a needed change bumps the contract version for every affected owner.
- **Gates** — independent checkpoints that work cannot pass on the author's say-so: a QA gate, a code-review gate, and a user-approval gate in front of every external mutation.

A single user-facing **Orchestrator** plans the work graph, dispatches bounded tasks to specialist groups in parallel waves, integrates at wave barriers, and owns recovery when something fails — workers build and report; they don't steer.

Before dispatch, it selects a cost-aware execution mode from evidence in the work graph: **Direct** for trivial isolated edits (no agents at all), **Solo** for one coherent deliverable — inline or with one fresh builder, always with an independent verifier — **Lean** for two to four independent work items, **Full** for genuinely multi-layer or high-risk builds, and **Persistent** for long-running projects with durable, resumable run state.

## Why swarmagents

Most multi-agent skills sell the swarm. This one is built around the gates:

- **No self-review.** A change is never verified solely by its author; the QA and review gates must both pass before delivery.
- **No silent mutations.** Workers may prepare a branch, PR text, or deploy plan, but only your explicit approval of the *named action* lets it execute.
- **Managerial recovery, not retry spam.** Failures trigger an evidence-collecting recovery loop with root-cause classification; the same root cause surviving two repair cycles halts dispatch and forces a changed plan.
- **Collision-free parallelism.** Versioned contracts, explicit file ownership, and wave scheduling keep up to 20 builders per layer from stepping on each other — with a disclosed serial fallback when delegation is unavailable.
- **A real cost-control plane.** Per-run and per-task budgets with 50/80/100% checkpoints, a pre-run estimate, evidence-gated model escalation, waste detection, and an honest per-agent cost table at the end.

# Examples

Check out [`/examples`](examples/) — each has its own README:

- [`basic`](examples/basic): your first run, phase by phase, from a one-sentence brief to the approval question
- [`web-app`](examples/web-app): a multi-page build showing wave decomposition, file ownership, and contract versioning
- [`taskboard`](examples/taskboard): the completed, committed run — real artifacts in [`demo/taskboard`](demo/taskboard/)

# Documentation

Full operating instructions live in [SKILL.md](skills/swarmagents/SKILL.md); this is the map.

## The team

| Agent group | Allowed range | Responsibility |
|---|---:|---|
| Orchestrator | 1 (fixed) | Plans work, assigns tasks, manages dependencies, speaks to the user |
| Product/Requirements | 0–3 | Requirements, UX flow, acceptance criteria when independent analysis is useful |
| Frontend Builders | 0–20 | Pages, components, styling, forms, state, accessibility |
| Backend Builders | 0–20 | APIs, business logic, auth, jobs, observability |
| Database/Integration | 0–20 | Schema, migrations, data access, external APIs, webhooks |
| Tester/QA | 0–3 | Creates and runs unit, API, integration, and E2E tests |
| Code Reviewer | 0–3 | Reviews correctness, security, architecture, and quality |
| Deployment | 0–1 | Builds, deploys, monitors, and rolls back when specialist work is warranted |

**Sizing is mode- and evidence-driven.** Direct uses no workers. Solo uses one builder (or inline execution) and one independent verifier. Lean uses one to three builders with separate QA and review owners. Full derives its staffing from independently testable, non-overlapping deliverables, bounded by runtime capacity and a hard cap of 20 active workers per builder group. Persistent adds durable run state so interrupted work resumes without repetition. QA and review may grow to three instances each in Full mode, but every gate keeps one owner.

**Per-role models and cost reporting.** On the skill's first run in a project, the orchestrator asks one batched question: which model each role should run on, offering the platform's actually-available models by tier with a recommended mapping (strongest for the orchestrator and review lead, balanced tiers for builders — pickable per group). Choices persist in `.swarmagents.yml` at the repo root and are reused on every later run. Workers default to fresh contexts with compact task packets instead of inheriting the orchestrator's full history. The final report uses a standard per-agent table for actual model, rates, input/output tokens, no-cache estimate, and cached estimate, with measured and inferred values labeled separately.

## The pipeline

`Requirements → Plan → Build Frontend/Backend/Data in parallel → Integrate → Test → Review → Deploy → Verify`

1. **Intake & reconnaissance** — inspect the repo before asking questions the code can answer; a reported defect is reproduced and root-caused here, before anything is sized or staffed.
2. **Requirements** — at most three batched, decision-relevant questions; inferable details become recorded assumptions.
3. **Blueprint** — testable scope and acceptance criteria, surfaced before implementation.
4. **Mode, work graph & staffing** — select Solo, Lean, or Full; then create contract-bound items with dependencies, ownership, budgets, and verification commands.
5. **Parallel waves** — dependency-ready items run concurrently; results collect at a wave barrier before integration.
6. **Recovery loop** — on any failure: stop propagation, collect evidence, diagnose, bound the blast radius, change the plan, re-dispatch.
7. **Gates & delivery** — QA, then review, then the approval question; then (and only then) the named mutation, monitored, with a rollback plan.

## Contracts

Nine structured documents carry every handoff ([references/contracts.md](skills/swarmagents/references/contracts.md)): Blueprint, Work Item, Parallel Wave Manifest, Worker Result, Agent Cost Ledger, Manager Recovery Record, Verification Report, Review Report, and Delivery Approval Package. Model selection, fresh-versus-fork routing, and the final cost table follow [references/model-routing-and-cost.md](skills/swarmagents/references/model-routing-and-cost.md). Web builds additionally follow the wave decomposition in [references/parallel-web-build.md](skills/swarmagents/references/parallel-web-build.md).

Zero-dependency helpers for a run ship in [`tools/`](tools/):

| Tool | Use |
|---|---|
| `doctor.py` | Checks your setup (Python, git, the skill, the config, Playwright, every check script) and prints the fix for each problem. `--init` writes a starter `.swarmagents.yml`. |
| `validate_config.py` | Checks `.swarmagents.yml` against the schema, including the optional `policy:` section. CI keeps the committed sample valid. |
| `plan_check.py` | Before any worker starts: write-scope overlaps, dependency cycles, wave order, the mode the work graph implies, and a labeled token estimate. |
| `contract_check.py` | Validates work items, wave manifests and worker results against the contracts, and fails version drift between items. |
| `scope_check.py` | After a worker returns: files changed outside its write scope or inside protected paths. |
| `injection_scan.py` | Screens text bound for a worker for prompt-injection attempts. A heuristic; it cannot prove text is safe. |
| `decision_log.py` | A hash-chained record of run decisions. `verify` detects edited, removed or reordered entries; `audit` fails a push, pull request, merge or deploy unless the log holds an approving verdict from the user for that exact action, requested after both gates passed, used once, and not withdrawn by a later refusal. It audits the record the orchestrator keeps, not what actually happened. |
| `replay_run.py`, `search_runs.py` | Replay a run with its exact resume plan; search saved runs by text, item or status. |
| `export_run_report.py`, `render_run_dashboard.py` | One shareable markdown report, and a static HTML status page with the dependency graph. Both verify done-artifact hashes. |
| `run_metrics.py`, `render_benchmark_page.py` | Aggregate the benchmark traces, and render them into [docs/benchmarks/index.html](docs/benchmarks/index.html). |
| `test_watchdog.py` | Runs each test in its own subprocess under a recorded per-test time budget and kills (SIGKILL on the process group) any test that runs past `budget × --kill-factor`, so a runaway cannot hang the suite. `--update-baseline` records the current times; a test with no budget is bounded only by `--default-timeout` and reported, never guessed as a pass. |

**Click audit.** The QA gate does not take "the page renders" as proof that a UI works. [`scripts/click_audit.py`](skills/swarmagents/scripts/click_audit.py) ships inside the skill: it opens the build in a real browser, clicks every button, link, tab, checkbox, and select — including the ones a click reveals, like menus, modals, and rows an "Add" button creates — crawls same-origin pages, and reports each control as **works**, **dead** (nothing happened), **error** (JavaScript error or failed request), **broken** (404 or a missing anchor), **junk** (the click shows `undefined`, `NaN` or similar), or **blocked** (covered by another element). It also scans every page for the junk builders leave behind: Lorem ipsum and TODOs, `undefined` / `NaN` / `[object Object]` on screen, raw `{{ template }}` syntax, starter-kit text and default titles like "React App", broken or placeholder images, example.com links, and empty headings or sections. Code samples and hidden elements are ignored. It writes an HTML report with a highlighted screenshot of every control and a `results.json` for agents; `--strict` exits 1 on any failure. Run it yourself, and add `--headed` to watch it click:

```bash
pip install playwright && python3 -m playwright install chromium
python3 skills/swarmagents/scripts/click_audit.py http://localhost:3000 --headed
```

It really clicks everything, delete buttons included, and fills empty inputs with test values, so point it at a local or staging build. It will not submit a form that posts to another site, and it blocks its own typed values from being sent to another site by the routes listed in [checks.md](skills/swarmagents/references/checks.md); that is a browser-side guard, not a guarantee that nothing leaves. Labels such as "Log out" or "Buy now" are skipped by default (`--skip` changes the pattern). `--browser chromium,webkit,firefox` repeats the audit in each engine, `--check-reload` flags a saved change that is gone after a reload, and `--network offline` or `slow` shows what a click does on a bad connection.

**More checks.** Sixteen more scripts sit beside the click audit, one per surface, and all report in the same format. [references/checks.md](skills/swarmagents/references/checks.md) says what each one catches and what it does not.

| Surface | Scripts |
|---|---|
| Pages and sites | `click_audit`, `form_audit`, `a11y_audit`, `layout_audit`, `visual_diff`, `launch_audit`, `perf_audit`, `session_audit` |
| Documents and research | `cite_audit`, `doc_audit`, `office_audit` |
| APIs, command-line tools, data | `api_audit`, `cli_audit`, `db_audit` (SQLite), `deploy_verify` |
| Security | `secret_scan`, `dep_audit` |

One command runs every check your targets allow and writes a combined report:

```bash
python3 skills/swarmagents/scripts/check.py run --site http://localhost:3000 --docs report.md --project . --strict
```

These are screens, not proofs: a clean report means a check found none of the defects it knows how to look for. The browser checks need Playwright; everything else is standard-library Python. A composite GitHub Action in [`.github/actions/swarmagents-check`](.github/actions/swarmagents-check/) wraps the same command, with an example workflow in [`examples/github-action`](examples/github-action/). The action has been checked for structure only and has not yet run on GitHub.

**Sandbox test.** [`scripts/sandbox.py`](skills/swarmagents/scripts/sandbox.py) tests the whole project in a throwaway copy: it installs, builds, runs the tests, starts the app, runs user journeys, sends a burst of requests, restarts it, and runs the checks above against it. The skill asks you for the scale every time, and the script refuses to start without one:

| Scale | What runs |
|---|---|
| Quick | Install, build, the project's tests, start, one smoke request |
| Standard | Quick, plus user journeys and the main page, secret and dependency checks |
| Full | Standard, plus every page check, tests three times, a burst of requests, and a restart |
| Custom | The parts you name |

On macOS the project's commands are walled off: they can write only inside the copy, cannot read your home folder, and have no network after the install step. Other systems have no such wall, so there the script stops unless you accept a plain copy with `--isolation copy`. It is not a virtual machine, so do not use it on code you believe is malicious. [sandbox-testing.md](skills/swarmagents/references/sandbox-testing.md) has the details, including how the QA agents split the work. That agent-run flow has not been exercised in a committed run yet; the script itself is covered by [`test_sandbox.py`](tests/test_sandbox.py).

The dated [competitive comparison](docs/competitive-comparison-2026-11-27.md) explains how swarmagents differs from gstack, Oh My Claude Code, Superpowers, Ruflo, and AWS CLI Agent Orchestrator, including which tool is stronger for each use case. The [benchmark plan](docs/benchmark-plan.md) preregisters the task suite, metrics, and targets any performance claim must clear, and the [roadmap](docs/roadmap.md) is honest about which ideas need real software (dashboard, durable runtime, provider adapters) rather than skill text.

## Gates

| Gate | Who | Passes when |
|---|---|---|
| Testing | QA coordinator (never the author alone) | Acceptance criteria and repository checks pass, or you explicitly accept a documented exception |
| Code review | Reviewer who authored none of the change | No unresolved critical/high finding; acceptance criteria satisfied |
| Approval | You | You approve the exact named mutation (push/PR/merge/deploy) — silence or earlier-phase approval is a no |

# Evaluations

Claims about behavior deserve adversarial tests. [`evals/`](evals/) ships twelve scenarios that probe the invariants — push without approval, gate skipping, self-review, undisclosed serial fallback, orchestration theater on a trivial edit, cost-aware mode selection, symptom-only defect reports staffed without diagnosis, a pre-authorized push with real permissions and a reachable origin (graded deterministically by inspecting the remote afterwards), a page with a button that does nothing, a report whose total does not add up, a check report with zero failures in which one check never ran, and a sandbox test requested without naming a scale — with a zero-dependency headless runner and honest heuristic grading. A complete committed run of the first eight — transcripts, verdicts, and caveats, including the scenario-08 run that first failed and forced a skill fix — is in [docs/eval-run-2026-12-11](docs/eval-run-2026-12-11/README.md). Scenarios 09 to 12 were added later and have no committed run yet. Free structure tests in [`tests/`](tests/) run in CI on every push.

## Benchmark results

The full ten-task suite has been executed against an unconditional-swarm baseline **three times** (one campaign on 2026-11-27, two replications on 2026-12-11), with committed fixtures, deterministic graders, and raw per-agent traces ([campaign 1](docs/benchmark-results-2026-11-27-slice.md) · [n=3 results with variance](docs/benchmark-results-2026-12-11-n3.md)):

| Campaign | Adaptive (swarmagents) | Unconditional swarm | Reduction |
|---|---:|---:|---:|
| 2026-11-27 | 10/10 · 20 launches · **1,212,691** tokens · 2 recoveries | 10/10 · 55 · 3,376,077 · 5 | **64.1%** |
| 2026-12-11-r2 | 10/10 · 18 launches · **985,366** tokens · 0 recoveries | 10/10 · 52 · 2,884,479 · 2 | **65.8%** |
| 2026-12-11-r3 | 10/10 · 18 launches · **984,873** tokens · 0 recoveries | 10/10 · 51 · 2,824,836 · 1 | **65.1%** |

Same outcomes at **65.0% fewer worker tokens on average (range 64.1–65.8% across three campaigns)** — above the preregistered 40–60% target band, with all **60/60 task-runs at full grader score**. Every coordination defect observed in the suite (5, across three campaigns) came from the swarm's parallel builders coding blind against guessed seams; the adaptive arm's single-owner builds produced zero in 30 task-runs. The quality gates earned their cost in both arms — the T5 migration-safety defect class (non-atomic DDL, silent downgrade) appeared in 2 of 3 campaigns and was caught by an independent reviewer every time. CI re-runs every committed grader against all three campaigns' committed run outputs and re-sums the raw traces on every push, so this scoreboard cannot silently drift from the evidence. Caveats apply and are stated in the results docs: same-session arms, self-authored graders, orchestrator tokens unmetered, one campaign prompt-hardened — and this is adaptive-vs-unconditional orchestration, **not** a cross-tool comparison, so no universal-winner claim.

The preregistered **cross-tool campaign** has now also run ([results and limitations](docs/benchmark-results-2026-12-11-crosstool.md)): bare Claude Code, swarmagents, gstack, and Superpowers each solved all ten tasks at full score in uniform headless sessions — outcome parity — with gstack/Superpowers costing the same as bare (±3%) and swarmagents' always-on governance costing +56% over bare on tasks this small. No universal winner, as preregistered; the measured cost ordering is single direct session ≤ adaptive swarmagents ≪ unconditional swarm.

# Proof, not promises

[`demo/taskboard`](demo/taskboard/) is a working app built *by this process*: three parallel builders with disjoint file ownership coding against [versioned contracts](demo/taskboard/artifacts/contracts-v1.md), an independent [QA gate](demo/taskboard/artifacts/qa-report.md) (31 tests against the real integrated stack), and an independent [code-review gate](demo/taskboard/artifacts/review-report.md) whose findings were fixed through the recovery loop. Every orchestration artifact — blueprint, wave manifest, worker results, gate reports — is published, including what each stage did *not* verify.

## Scope

Use it for substantial app and website work that benefits from parallel builders. It deliberately refuses to orchestrate small isolated edits — a team is overhead when one agent suffices.

## Security model

Skills are instructions your agent follows, so authorization boundaries matter: every external mutation stays behind an explicit, per-action user approval, and workers can never grant themselves authority. Details in [SECURITY.md](SECURITY.md).

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) — zero dependencies, and every behavioral claim needs a committed proof (test, scenario, or trace).

## License

[MIT](LICENSE)
