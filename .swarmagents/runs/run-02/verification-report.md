# Verification Report: SBX-01 (independent verifier, 2026-12-24)

Verdict after three rounds: PASS. All findings repaired and re-reproduced as blocked or correct.

- AC-1 pass (scale question enforced by script and skill text; agent behavior probed by eval
  scenario 12, not yet run live). AC-2 pass. AC-3 pass after rounds 1-2 (open/lsopen, procargs,
  preferences, ttys, cfprefsd all re-tested). AC-4 pass (phase-not-run, tests-none-found, 4xx burst,
  app-died, left-behind skip). AC-5 pass (lane 1 exits 0 on a healthy app). AC-6 pass.
- Tests: tests/test_sandbox.py 43 tests OK on Python 3.12 and 3.9; full suite OK; taskboard suite OK.
- Full-scale run on demo/taskboard with Playwright: 0 fail, 15 warn (real taskboard nits: tap
  targets, metadata, cache headers), reports in the eval scratchpad.
- Held when attacked: outside writes/reads/renames/hard links, /tmp and volume path aliases, TCP/UDP/
  IPv6/DNS, unix sockets, signals, launchctl, osascript, keychain, clipboard, open/lsopen, procargs,
  preferences, other terminals; innocent outside readers survive the stray hunt.
- Known limits (documented in the script and sandbox-testing.md): not a VM; no OS isolation off
  macOS; install phase has open network; checks run outside the sandbox; stray hunt is by working
  directory.
