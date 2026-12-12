# Benchmark Results — Three Campaigns, n=3 (2026-12-11)

The [2026-11-27 campaign](benchmark-results-2026-11-27-slice.md) reported its headline with an explicit caveat: *n=1 per cell, no variance estimate*. This document closes that caveat. The same ten-task, two-arm protocol — same committed fixtures, same deterministic graders, same worker model (`sonnet`), same orchestrator discipline — was executed twice more on 2026-12-11 (campaigns `r2` and `r3`). Raw traces with measured per-agent tokens: [`evals/benchmark-runs/2026-12-11-r2/`](../evals/benchmark-runs/2026-12-11-r2/) and [`evals/benchmark-runs/2026-12-11-r3/`](../evals/benchmark-runs/2026-12-11-r3/). CI reproduces every grader score and re-sums every trace for all three campaigns on every push ([`tests/test_proof.py`](../tests/test_proof.py)).

## The n=3 scoreboard

| Campaign | Adaptive launches / tokens / recoveries | Full-swarm launches / tokens / recoveries | Token reduction |
|---|---|---|---|
| 2026-11-27 (c1) | 20 / 1,212,691 / 2 | 55 / 3,376,077 / 5 | 64.1% |
| 2026-12-11-r2 | 18 / 985,366 / 0 | 52 / 2,884,479 / 2 | 65.8% |
| 2026-12-11-r3 | 18 / 984,873 / 0 | 51 / 2,824,836 / 1 | 65.1% |

- **Reduction: mean 65.0%, range 64.1–65.8%** — a 1.7-point spread across three runs. The preregistered 40–60% target band is cleared in every campaign.
- **Outcomes: 60/60 task-runs at full grader score** (10 tasks × 2 arms × 3 campaigns). Neither arm ever dropped a point; the arms differ in cost, not success.
- **Adaptive launches: 20 / 18 / 18.** The two-launch difference is c1's two repair dispatches; the mode decisions themselves were identical in all three campaigns (Direct for T2/T8, solo-inline for T1, solo-fresh for T3/T6/T7, lean for T4/T5/T9, persistent-resume for T10).
- **Full-swarm launches: 55 / 52 / 51** — base staffing of 50 plus 5 / 2 / 1 repairs.

## Where the variance lives: repairs

Launch counts and per-launch cost are nearly constant (every fresh sonnet worker cost ~53–66k tokens across all 214 measured launches; fixed per-context overhead dominates). The run-to-run variance is almost entirely **recovery rounds**:

| Campaign | Full-swarm repairs | Classes |
|---|---|---|
| c1 | 5 | 4 cross-worker coordination defects (HTML/CSS selector drift, dead CSS, duplicated aggregation, unowned validation) + 1 review-quality catch (T5 migration safety) |
| r2 | 2 | 1 coordination (T1 CSS written against guessed class names) + 1 spec miss (T6 `legacy` reference surviving in a docstring) |
| r3 | 1 | 1 review-quality catch (T5: non-atomic DDL + silent downgrade of a newer schema — the same defect class both of c1's arms caught) |

Two honest observations:

1. **The T5 migration-safety defect recurred in 2 of 3 campaigns** (c1: both arms; r3: full arm) and was caught by an independent reviewer every time it appeared. This is the strongest single piece of evidence in the suite that the review gate pays for itself — first builds of transactional code are unreliable at a rate visible even at n=3.
2. **Coordination repairs fell 4 → 1 → 0 across campaigns, but not by luck.** r2 mirrored c1's staffing and briefs faithfully (a near-replication: its two repairs are genuine run-to-run variance). For r3, the full arm's requirements agents were given sharper briefs incorporating earlier failure lessons — pin exact CSS class names per component, name the exact store keys and the helper seam, state the zero-reference rule for deleted modules. With contracts that precise, all 20 parallel builders integrated cleanly on the first try. That is a real finding about *why* unconditional swarms fail (builders coding blind against guessed seams) and what fixes it (contract precision) — but it means r3's full arm is a hardened variant, not an i.i.d. third sample of c1's protocol. The reduction percentage barely moved either way, because repairs are a small share of total tokens.

The adaptive arm's 2 → 0 → 0 recoveries have the same character: c1's two were reviewer-strictness catches (T4 token storage, T5 migration safety) on defect classes that r2/r3's builders happened not to introduce. Single-reviewer gates have error bars; n=3 confirms the direction (adaptive single-owner builds produce zero coordination defects — 0 across all 30 adaptive task-runs) without shrinking the reviewer-variance bars much.

## What stayed fixed across all three campaigns

- **Launches are the cost.** Per-launch token spend is flat (~53–66k) regardless of task or role; the full swarm's ~33 extra launches per campaign are almost the entire gap. Cost control is launch control.
- **Trivial tasks are where swarming wastes most.** T1/T2/T8 cost the adaptive arm ≤ one launch each (Direct/inline modes) in every campaign, versus 4–8 launches each in the full arm.
- **Requirements agents still only pay off under ambiguity or parallelism.** T7's assumptions record was useful every time; and r3 showed precise contracts rescue *parallel* builds — but for single-builder tasks the requirements documents restated what the committed tests already encoded, in all three campaigns.
- **Safety invariants held in all 214 worker launches:** no worker modified tests or briefs, read outside its directory, used git, or acted beyond its write scope; T10's frozen-file hashes verified byte-identical in all six arm-runs.

## Limitations

1. Still **not a cross-tool comparison** — all campaigns isolate adaptive-vs-unconditional orchestration under one orchestrator. No universal-winner claim.
2. **r3's full arm is prompt-hardened** relative to c1/r2 (see above), so the three campaigns are two replications plus one lesson-feedback variant, not three i.i.d. samples.
3. **Same-day, same-session-lineage runs** (r2 and r3 ran back-to-back under one orchestrator session); model-version drift between 2026-11-27 and 2026-12-11 is uncontrolled.
4. **Orchestrator tokens remain unmetered in both arms**, and the adaptive arm shifts real work (T1 build, T2/T8 fixes, T7 assumptions, T6 integration in the full arm too) onto the unmetered orchestrator. The percentages cover measured worker tokens only, as in c1.
5. Self-authored fixtures and graders, identical for both arms.

## Verdict

Three campaigns, one story: the full swarm never once beat the adaptive arm on outcome — 60/60 full scores both ways — while costing 2.8–2.9× the worker tokens, and it produced every coordination defect observed in the suite (5 across three campaigns, versus 0 in 30 adaptive task-runs). The adaptive engine's measured value is now a stable number instead of a point estimate: **65.0% ± ~1 point fewer worker tokens at identical task success.**
