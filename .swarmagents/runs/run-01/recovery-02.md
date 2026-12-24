# Manager recovery record 02

- Trigger: code review gate verdict `changes-required` (review-report.md): R1, R2, R3 high; R4 to R13 medium; R14 to R19 low. The reviewer also did not reach seven tools.
- Propagation stopped: delivery stays blocked. The testing gate's pass is invalidated for every file this round touches and must be re-run for that scope.
- Root-cause classes:
  - Logic gaps in guarantees the docs present as firm (R1 approval audit ignores the verdict and reuses approvals; R2 the runner trusts a results file left by an earlier run; R5 scope check misses renames and ignored files; R6 short secrets printed whole).
  - A check acting outside its target (R3 form_audit submits to another origin; R16 deploy_verify follows non-http redirects).
  - Certain-status findings on ordinary input (R4, R8, R12): rules marked `fail` that a clean page or document can trigger.
  - Hostile-input robustness (R9 no size or entity limits; R13 a quadratic regex).
  - Contract inconsistency that the orchestrator's own packet left open (R10, R14): what a page check does when the browser or the first page is unavailable. Decision: every page check exits 2 through `cannot_run` when the browser cannot start or the first page cannot be opened; `deploy_verify`, whose job is to judge a live site, reports a down site as `fail`. checks.md is corrected to say this.
  - Overstated text (backlog rows 63 and 69, the README decision-log line, the example's fork note): orchestrator-owned wording, corrected after the code lands.
  - Process gap: the review packet covered more code than one owner could read. Fix: the review owner covers the unread tools while the repair runs, since the two scopes share no file.
- Plan change: three repair items with disjoint write scopes, each fix with a regression test that fails first.
  - REP-02A run tools and runner: R1, R2, R5, R6, R10, R11, R15, R16, R17, R18, R19.
  - REP-02B browser checks: R3, R4, R8, R14.
  - REP-02C document and API checks: R7, R9, R12, R13.
- Then: the review owner re-reviews the repaired scope and issues the final verdict; the QA owner re-runs the suites and its reproductions for the touched checks.
- Stop condition: this is repair round 2 of 2 allowed in Full mode. If either gate still fails afterwards, stop dispatching, report to the user with the evidence, and ask how to proceed.
