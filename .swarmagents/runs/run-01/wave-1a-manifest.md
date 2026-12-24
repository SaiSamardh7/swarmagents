# Wave 1a manifest (run-01)

Dispatched 2026-12-18. Ten builders, fresh contexts, model `claude-sonnet-5-5`, one shared brief (`builder-brief.md`), contract `check-results v1`. Write scopes checked pairwise: no overlap. Orchestrator session model: `claude-fable-5-2` (the session switched from `claude-opus-5-5` after the config was recorded).

| Item | Deliverable | Ideas | Context | Status |
|---|---|---|---|---|
| WEB-01 | click_audit.py: browsers, reload, network | 2 4 5 | fresh | active |
| WEB-02 | a11y_audit.py | 7 8 9 | fresh | active |
| WEB-03 | layout_audit.py | 1 12 73 | fresh | active |
| WEB-04 | launch_audit.py | 13 14 15 16 65 74 | fresh | active |
| WEB-05 | visual_diff.py | 10 | fresh | active |
| DOC-01 | cite_audit.py | 33 34 41 | fresh | active |
| DOC-02 | doc_audit.py | 35 36 37 42 | fresh | active |
| API-01 | api_audit.py | 53 54 55 58 60 | fresh | active |
| SEC-01 | secret_scan.py, dep_audit.py | 63 64 66 | fresh | active |
| SWM-01 | plan_check.py, dashboard graph | 19 21 22 24 90 91 93 | fresh | active |

Held for wave 1b until this batch's results are checked (a flaw in the shared brief should cost ten launches, not twenty): WEB-06, WEB-07, WEB-08, DOC-03, API-02, DB-01, SEC-02, SWM-02, SWM-03, PUB-01.

Barrier: all ten results collected, each module's own tests run by the orchestrator, then the full suite.
