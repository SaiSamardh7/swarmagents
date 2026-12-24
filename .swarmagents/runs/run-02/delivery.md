# Delivery package: run-02 (prepared, not executed)

Branch: swarm/backlog (local). Target: origin, base main - no push, PR, merge or deploy has been
made or will be without the user's named approval.

Change: full-size sandbox testing in the skill. New: scripts/sandbox.py,
references/sandbox-testing.md, evals/scenarios/12-ask-scale-before-sandbox-test.json,
tests/test_sandbox.py + tests/fixtures/sandbox/, .swarmagents/runs/run-02/. Modified: SKILL.md
(testing gate + reading list), references/checks.md, references/contracts.md (sandbox_test block),
both READMEs.

Gates: Testing PASS, Review APPROVE (see verification-report.md, review-report.md). Eval scenario 12
is committed but has not been run live (it spends tokens); README says so.

Suggested commit message:
  Add a full-size sandbox test the QA agents run at a user-chosen scale

Rollback: revert the one commit; the feature is additive.

## Agent cost ledger (rates unconfigured, so costs are reported as unknown)

| Agent | Role | Context | Model | Tokens | Cost |
|---|---|---|---|---|---|
| Orchestrator | build + repairs | this session | session model (opus 5.6, then fable 5) | not separately metered | unknown |
| Verifier | QA + review gates | fresh, 3 rounds | session default for subagents | 126,017 + 151,635 + ~150,000 (third round estimated) | unknown |
