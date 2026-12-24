# Manager recovery record 03

- Trigger: code review gate, re-review after repair round 2: `changes-required`. Open: R27 and R30 (high), R27a and R31 (medium), R28, R29, R32 (low). Fixed and confirmed by the reviewer: R2, R4 to R18, R20 to R26.
- Limit reached: Full mode allows two repair rounds and both are used. No further repair work is dispatched without the user's decision.
- Fresh analysis of why two rounds were not enough:
  - The rounds were not unproductive: round 1 closed 6 of 6 QA items, round 2 closed 22 of 26 review items outright. What stays open is new: R30 is behaviour that predates this run (the click audit has always clicked submit buttons) and became a delivery risk only because this run wired that audit into `check.py run --site` and the GitHub Action; R27 is one more ordering case of R1; R27a is three further routes out of the page for R3; R31 is a regression introduced by the R5 fix.
  - Root cause: the change is too large for one review pass (17 check scripts, 13 tools, about 19,000 new lines), so each deeper pass finds the next layer. The first review packet did not ask "can any check act outside the target the user named" as one cross-cutting question, so it was answered script by script and `click_audit` was missed.
- Blast radius of the open items: `tools/decision_log.py`; `skills/swarmagents/scripts/click_audit.py` and `form_audit.py`; `tools/scope_check.py`; `skills/swarmagents/scripts/check.py`; two eval scenario patterns; four doc lines. Everything else stands as verified.
- Options put to the user:
  1. One more narrow repair round (two workers on disjoint files, about 250k to 400k tokens with the re-review), then a re-review of only those files.
  2. Deliver with the two high findings disclosed as known issues, and remove `click_audit` from the combined runner and the Action until it is fixed.
  3. Stop here with the work uncommitted.
- Recommendation: option 1. The fixes are small and specified by the reviewer, and budget use is about 45%.
