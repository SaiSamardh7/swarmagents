# Worker result: WEB-06 (done)

- Files: `skills/swarmagents/scripts/session_audit.py` (451 lines), `tests/test_session_audit.py`, `tests/fixtures/session-audit/`.
- Rules: cookie-not-httponly, protected-open, session-not-persisted, logout-keeps-session (17, fail); cookie-not-secure (17, fail, warn on local http); cookie-no-samesite, token-in-web-storage, back-button-shows-private (17, warn); login-failed (17, skip); invalid-date (18, fail); raw-timestamp, time-ignores-timezone, ambiguous-date, locale-ignored (18, warn). Cookie values, tokens and passwords never appear in output (asserted).
- Orchestrator verification: `pwenv/bin/python -m unittest tests.test_session_audit` (result in the ledger note and the barrier run).
- Gaps the builder reported: a deliberately script-readable CSRF cookie gets a false cookie-not-httponly fail; an app that issues a fresh anonymous session cookie after logout gets a false logout-keeps-session fail; "same content" is a 0.9 text-similarity cutoff; a cookie set only by `document.cookie` with no SameSite goes unnoticed; self-signed https untested; Chromium only.
