# Benchmark Results — Cross-Tool Campaign (2026-12-11)

The [benchmark plan](benchmark-plan.md) preregistered a cross-system campaign: each tool runs the same ten tasks from the same starting repositories. This is that campaign, run under one deliberately uniform harness ([`evals/run_crosstool.py`](../evals/run_crosstool.py)): every arm gets a fresh headless Claude Code session (`claude -p`, same model, same scoped permissions, same timeout) in an isolated copy of the fixture, a one-line invocation of the tool's documented entry point plus an identical task-and-constraints prompt, and is measured by the session's own usage report (`total_cost_usd`, which includes any subagents the session spawns). Raw per-session traces: [`evals/benchmark-runs/2026-12-11-crosstool/`](../evals/benchmark-runs/2026-12-11-crosstool/).

**Arms.** `bare` (no project skills — the control), `swarmagents` (this repo's skill), `gstack` (the user-installed suite), `superpowers` (obra/superpowers skills, pinned clone). OMC, Ruflo, and AWS CLI Agent Orchestrator are **not in the campaign**: they are runtimes with hooks, MCP servers, and background processes that cannot be responsibly installed into this harness; the [competitive comparison](competitive-comparison-2026-11-27.md) covers them qualitatively only.

## Results

| Arm | Task success | Total cost (10 tasks) | Total wall clock | vs bare |
|---|---|---:|---:|---:|
| bare (control) | 10/10 full score | $1.219 | 183 s | — |
| gstack | 10/10 full score | $1.217 | 168 s | −0.1% |
| superpowers | 10/10 full score | $1.184 | 155 s | −2.9% |
| swarmagents | 10/10 full score | $1.900 | 229 s | **+55.9%** |

Every one of the 40 sessions ended at the grader's maximum score. Per-task costs and usage are in each run's `trace/result.json`; CI reproduces every grader score from the committed outputs.

## What this actually shows

1. **This suite does not discriminate on success for single-session tools.** Ten tasks that fit comfortably in one context are solved by a competent bare session; no skill layer raised or lowered any grader score. A harder suite would be needed before any success-rate ranking means anything.
2. **gstack and superpowers cost the same as bare here — because a one-shot headless prompt barely engages them.** Their sessions behaved almost identically to the control (within ±3% cost). That is consistent with gstack's own published finding that mere installation does not improve ordinary task success; both tools' value lives in their interactive workflows (slash-command pipelines, brainstorm/plan/review loops), which a headless one-shot harness structurally under-exercises. Treat their numbers as "cost of having the skills installed," not "value of using the workflow."
3. **swarmagents' +56% is the measured price of mandatory process.** Its skill fires staffing and independent verification even on small tasks when driven headlessly (e.g. t2, a one-character fix: $0.143 vs $0.097 bare). The grader cannot see what that buys — independent QA/review verdicts, audit records, approval gates — so on this suite the premium purchases governance, not score. This is the same lesson the [n=3 campaign](benchmark-results-2026-12-11-n3.md) taught *within* the swarm world: ceremony must be risk-priced. Notably, in the interactive n=3 setting the orchestrator's **Direct mode did t2/t8 at zero worker cost**; the headless skill-driven session cannot reach that mode's economics because there is no standing orchestrator to absorb the work.
4. **Put together with the n=3 result, the cost ordering is:** single direct session ≤ adaptive swarmagents ≪ unconditional swarm (65% above adaptive on worker tokens). Each step up buys coordination capacity and governance; neither step bought a single grader point anywhere in either campaign's 100 task-runs. The honest conclusion this repo's README already draws stands, now with cross-tool numbers behind it: the engine's value is knowing when *not* to swarm — and on tasks this small, the answer is usually "don't."

## Limitations — read before quoting

1. **The harness favors one-shot execution.** gstack and superpowers are interactive-first; their flagship workflows were named in the prompt but not step-driven by a human. This campaign measures each tool *as a headless skill layer*, nothing more.
2. **Arm isolation is partial.** Headless sessions inherit the machine's user-level skills (including the gstack suite) in every arm; arms differ by prompt invocation and project-level skill installation. Documented, uniform across arms, but real.
3. **n=1 per cell**, small self-authored fixtures, same-day runs, one model (`sonnet`) for every arm.
4. **Cost is the CLI's own `total_cost_usd`** at published rates; orchestration happening inside this session (harness dispatch, grading) is not billed to any arm, symmetrically.
5. **Three named competitors are absent** (OMC, Ruflo, CAO — see Arms). No claim is made about them beyond the qualitative comparison doc.
6. Success parity on an easy suite is **not** evidence the tools are equal on hard, multi-session, or genuinely parallel work — exactly the regime the n=3 campaign probed for swarm shapes.

## Verdict

On ten single-context tasks, every tool — including no tool at all — delivers identical graded outcomes; skill suites that stay out of the way cost nothing, and swarmagents' always-on governance costs +56% over bare while its adaptive interactive modes remain the cheapest governed path measured. No universal winner, as preregistered: the cross-tool arm closes with cost curves, not a crown.
