# Manager recovery record 01

- Trigger: testing gate verdict `fail` (verification-report.md), 2 high and 2 medium defects.
- Propagation stopped: review gate and delivery stay blocked.
- Root causes, all implementation defects in single files; no contract or plan change needed:
  - D1 click_audit: the unusable-target path still used `sys.exit(message)` (exit 1) from before the shared contract existed; WEB-01 added the contract keys but not this exit path.
  - D2 form_audit: the empty-submission attempts were generated only from fields carrying `required`, so a form with server-side or script-only validation never got an empty submission. The task packet said "(a) everything empty", so the builder narrowed the packet.
  - D3 doc_audit: the mixed-date-format message prints canonical example strings for each format instead of the dates found in the document.
  - D4 launch_audit: `/` and `/index.html` are counted as two pages by the duplicate-title rule.
  - N2 dep_audit: a version range such as `>=2.0` with no lockfile is not reported, while checks.md says "unpinned versions".
  - N4 contract_check: a message prints `None` when an artifact has no task id.
  - N6 visual_diff: a page with a ticking clock compared identical without `--ignore`; not yet root-caused.
- Blast radius: the six scripts and their tests; checks.md and backlog rows 6, 13, 63, 64 (orchestrator-owned wording). No other item's artifacts are invalidated.
- Plan change: one repair item, REP-01, one fresh builder, each fix carrying a regression test that fails before the fix. The orchestrator corrects the documentation wording. Then the QA owner re-verifies the affected scope.
- Stop condition: repair round 1 of 2 allowed in Full mode. If the re-check fails again on the same defects, stop dispatching and re-plan.
