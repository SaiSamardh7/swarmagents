# Agent cost ledger (run-01)

Token counts are measured (the runtime reports `subagent_tokens` per worker). No rates are configured, so cost is unknown and not estimated. Orchestrator usage is not exposed by the runtime: unknown.

| Item | Agent | Model | Context | Tokens (measured) | Tool uses | Duration | Result |
|---|---|---|---|---:|---:|---:|---|
| SWM-01 | builder | claude-sonnet-5-5 | fresh | 100,813 | 13 | 204 s | done; 16 own tests + test_tools pass (orchestrator re-ran) |
| SEC-01 | builder | claude-sonnet-5-5 | fresh | 92,099 | 10 | 210 s | done; 27 own tests pass (orchestrator re-ran) |
| WEB-04 | builder | claude-sonnet-5-5 | fresh | 94,703 | 7 | 235 s | done; 9 own tests pass (orchestrator re-ran) |
| WEB-02 | builder | claude-sonnet-5-5 | fresh | 101,510 | 8 | 257 s | done; 8 own tests pass (orchestrator re-ran) |
| WEB-05 | builder | claude-sonnet-5-5 | fresh | 86,571 | 6 | 267 s | done; 8 own tests pass (orchestrator re-ran); suite is slow |
| DOC-02 | builder | claude-sonnet-5-5 | fresh | 106,630 | 7 | 316 s | done; 6 own tests pass (orchestrator re-ran) |
| DOC-01 | builder | claude-sonnet-5-5 | fresh | 107,580 | 11 | 336 s | done; 14 own tests pass (orchestrator re-ran) |
| WEB-03 | builder | claude-sonnet-5-5 | fresh | 121,910 | 13 | 457 s | done; 15 own tests pass (orchestrator re-ran) |
| API-01 | builder | claude-sonnet-5-5 | fresh | 126,074 | 14 | 474 s | done; 12 own tests pass (orchestrator re-ran); 813 lines, over the size aim |
| PUB-01 | builder | claude-sonnet-5-5 | fresh | 106,834 | 13 | 180 s | done; 11 own tests pass (orchestrator re-ran); page not yet viewed in a browser |
| DB-01 | builder | claude-sonnet-5-5 | fresh | 96,337 | 11 | 221 s | done; 26 own tests pass (orchestrator re-ran) |
| WEB-01 | builder | claude-sonnet-5-5 | fresh | 128,867 | 19 | 576 s | done; 24 own tests (orchestrator re-ran, see results) |
| API-02 | builder | claude-sonnet-5-5 | fresh | 104,048 | 11 | 288 s | done; 31 own tests pass (orchestrator re-ran) |
| WEB-08 | builder | claude-sonnet-5-5 | fresh | 93,686 | 11 | 317 s | done; 29 own tests pass (orchestrator re-ran) |
| SWM-03 | builder | claude-sonnet-5-5 | fresh | 129,481 | 16 | 320 s | done; 25 own tests pass (orchestrator re-ran) |
| SWM-02 | builder | claude-sonnet-5-5 | fresh | 141,179 | 25 | 351 s | done; 31 own tests pass (orchestrator re-ran) |
| SEC-02 | builder | claude-sonnet-5-5 | fresh | 123,598 | 13 | 353 s | done; 52 own tests pass (orchestrator re-ran) |
| WEB-07 | builder | claude-sonnet-5-5 | fresh | 107,189 | 7 | 470 s | done; 10 own tests pass (orchestrator re-ran and ran it by hand) |
| DOC-03 | builder | claude-sonnet-5-5 | fresh | 150,854 | 28 | 713 s | done; 21 own tests pass (orchestrator re-ran); 845 lines, over the size aim |
| WEB-06 | builder | claude-sonnet-5-5 | fresh | 110,755 | 17 | 681 s | done; 15 own tests (orchestrator re-ran, see results) |
| DST-01 | builder | claude-sonnet-5-5 | fresh | 108,841 | 16 | 310 s | done; 29 own tests (verified at the barrier run) |
| REP-01 | builder | claude-sonnet-5-5 | fresh | 127,875 | 42 | 827 s | done; 6 fixes each with a regression test; N6 not a bug (documented) |
| REP-02C | builder | claude-sonnet-5-5 | fresh | 116,121 | 26 | 279 s | done: R7, R9, R12, R13 each with regression tests (verified by re-run on 3.12 and 3.9) |
| REP-02A | builder | claude-sonnet-5-5 | fresh | 160,008 | 58 | 443 s | done: R1 R2 R5 R6 R10 R11 R15 R16 R17 R18 R19 R20; R1/R15/R11 tests not seen failing first (orchestrator reproduced R1 by hand) |
| REP-02D | builder | claude-sonnet-5-5 | fresh | 121,899 | 35 | 266 s | done: R21 to R26, each test seen failing first (verified by re-run on 3.12 and 3.9; benchmark page --check passes) |
| REP-02B | builder | claude-sonnet-5-5 | fresh | 140,478 | 34 | 867 s | done: R3 R4 R8 R14 with regression tests; one R8 test not seen failing first |
| REP-03A | builder | claude-sonnet-5-5 | fresh | 104,971 | 26 | 190 s | done: R27 R28 R29 R31; orchestrator reproduced R27/R28 and fixed one gate-naming gap found on the way |
| REP-03B | builder | claude-sonnet-5-5 | fresh | 167,689 | 56 | 1760 s | done: R30 and R27a via one shared guard; webkit/firefox checked by hand only |
| QA-01 | qa-owner | claude-sonnet-5-5 | fresh | 274,218 | 129 | 4322 s | four passes: FAIL (2 high, 2 medium), then pass-with-exceptions after rounds 1, 2 and 3. 274,218 is the runtime's figure after the fourth pass, taken as cumulative; two haiku helpers not metered separately (unknown) |
| RV-01 | review-owner | claude-opus-5-5 | fresh | 458,926 | 152 | 16089 s | five passes, final verdict approve. Lower bound: the runtime reported 366,995 after the fourth pass and 91,931 for the fifth, so its figure is not a running total; the two are added here, and earlier passes may be undercounted. Two sonnet helpers not metered separately (unknown) |

Budget: 8,000,000 tokens. Used (workers, measured): 4,011,744 (50.1%).
