# REC-03: final small repairs after the second recheck (2026-12-24)

The verifier confirmed all four round-two items fixed and found two more in that round's diff:
1. (medium) With lsof missing and no /proc, strays went unseen and the check still passed ->
   _cwds() falls back to /usr/sbin/lsof and returns None when nothing answered; reap's finding is
   then a skip ("leftovers were not checked"), never a pass. Covered by
   test_no_process_listing_is_a_skip_not_a_pass.
2. (low) A process the user parked inside the sandbox directory would be stopped as a stray ->
   documented in reap() and sandbox-testing.md rather than special-cased: the directory is
   throwaway and owned by the run.

These were repaired inline by the orchestrator and verified deterministically by the test suite,
without a fourth verifier dispatch.
