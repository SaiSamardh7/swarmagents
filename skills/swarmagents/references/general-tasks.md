# General Tasks — Research, Analysis, Writing, and Other Non-Software Work

Everything structural in SKILL.md is domain-agnostic: execution modes and their limits, the work graph, parallel waves, the managerial recovery loop, both quality gates, the external-action approval gate, run state, project memory, and cost reporting. For a task whose deliverable is not software — a research report, a competitive or literature analysis, a large document, a plan, a dataset audit — apply the mappings below and follow every other rule in SKILL.md unchanged.

## Role mapping

| SKILL.md role | General-task role | Work is partitioned by |
|---|---|---|
| Frontend / Backend / Database builders | Domain workers: researchers, analysts, writers | Sub-question, source set, document section, dataset slice, or hypothesis |
| Product/Requirements | Scoping: audience, the questions the deliverable must answer, depth, format | Unchanged |
| Tester/QA | Verifier: resolves every citation, traces claims to sources, recomputes numbers, checks the deliverable against each acceptance criterion | Unchanged |
| Code Reviewer | Critic: rigor, coverage, balance, internal consistency, clarity, fitness for the stated audience | Unchanged |
| Deployment | Delivery: formatting, packaging, sending, posting, publishing | Unchanged |

Mode selection is identical: count independent, non-overlapping work items, never ambition. One question answerable in a single pass is Direct or Solo work however grand it sounds; a survey across many genuinely independent sub-questions or sections earns Lean or Full on that evidence.

## Artifact mapping

- **Blueprint → brief.** Goal, audience, the questions the deliverable must answer, known sources and constraints, deliverable format, and acceptance criteria. Keep the Blueprint Contract's execution section as-is.
- **Acceptance criteria stay checkable.** Phrase each as a statement a verifier can pass or fail without the author: "every statistic carries a source that states it", "all five named competitors are covered", "the summary fits one page". "Be thorough" is not a criterion.
- **File ownership → section/topic ownership.** Two workers never own the same section or the same question. The integrator (Orchestrator) owns the merged document's voice and transitions.
- **Verification commands → verification procedures.** Name the concrete check in each task packet: which citations to resolve, which numbers to recompute, which criteria to test. A worker's own confidence is never evidence.
- **Worker results are unchanged.** Artifacts (notes, drafts, source lists with locators), the checks run, and blockers — paths and findings, not pasted walls of source text.

## Gates

The QA gate verifies the integrated deliverable: every claim traces to a cited source that actually says it, numbers recompute, criteria pass. The review gate critiques it: gaps, overreach, bias, structure, clarity. Both verdicts come from contexts that did not write the content under review — Solo's single independent verifier issuing two artifacts included.

The approval gate does not move: sending, posting, publishing, emailing, or filing the deliverable anywhere external is a named-action question asked after the gates, exactly as for a push or PR.

## Worked example

"Research the top five vector databases and recommend one" in Lean mode: the Orchestrator writes the brief (criteria: all five covered on the same dimensions; every performance or pricing claim cited; one recommendation with explicit tradeoffs), dispatches 2–3 researchers each owning distinct products, integrates the comparison, sends one verifier to resolve citations and recompute any derived numbers, one critic to attack coverage and balance, repairs through the recovery loop if a gate fails, and presents the report — asking for approval only if the user wants it sent or published somewhere.
