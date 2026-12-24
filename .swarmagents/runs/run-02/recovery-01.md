# REC-01: independent verification failed SBX-01 (2026-12-24)

Classification: implementation defects in the isolation and honesty of sandbox.py, found by the
independent verifier, who reproduced each one. Blast radius: sandbox.py, its fixture and tests,
sandbox-testing.md. No other artifact was invalidated.

Findings and repairs, all in one repair round:
1. `open` launched an app outside the sandbox -> `(deny lsopen)`, probe unchanged (profile test added).
2. Other processes' environments readable via KERN_PROCARGS2 -> deny process-info* (allow same-sandbox)
   and deny sysctl kern.procargs2; the pre-run probe now tries `ps -E` on its parent.
3. `-o` could overwrite foreign files, including the project's -> a non-empty --out is refused unless
   its results.json says tool "sandbox".
4. Documented lane 1 failed a healthy app -> after_restart is judged only when journeys ran.
5. An app killed mid-run still passed -> final `app-died` health check.
6. "Ran 0 tests" and an all-4xx burst counted as passes -> tests-none-found warn; load-errors warns
   when most answers are 4xx.
7. Preferences readable through cfprefsd; /dev/ttys writable -> deny user-preference-read and the
   cfprefsd lookup; ttys rule dropped. Probe tries `defaults read`.
8. A detached process survived unreported -> reap() hunts processes whose command line names the box,
   kills them, and reports left-behind-processes (best effort, documented).
9. cli_audit in "checks" ran project code outside the sandbox -> refused with the fix named.
10. --tests copied secrets and symlinks -> same filters as the project copy.
11. Low: --scale custom accepted with --only; SIGHUP cleans up like SIGTERM; fixture 404s unknown paths.

Stop condition: re-run test_sandbox.py (both Pythons), the full suite, the demo and npm sandbox runs,
and the verifier's own repro probes; then the verifier rechecks findings 1-3 before review.
