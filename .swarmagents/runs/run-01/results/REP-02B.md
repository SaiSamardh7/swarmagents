# Worker result: REP-02B (repair round 2)

- R3 fixed: `form_audit.py` skips a form whose action is another origin (`form-skipped`), and a route on every context aborts cross-origin non-GET requests (`cross-origin-blocked`, skip). Test with two local servers: the second received zero non-GET requests (about a dozen POSTs before the fix).
- R4 fixed: `a11y_audit.py` walks through focus inside a frame and counts scrollable regions as ordinary Tab stops; frames get one `frames-not-audited` skip. New fixtures `iframe.html`, `scrollers.html`; the defect page keeps its exact fail set.
- R8 fixed: `session_audit.py` excludes `csrf`/`xsrf` cookie names and judges logout only on cookies the login set or changed. Gap: the pre-login-cookie test was not seen failing first.
- R14 fixed: `click_audit`, `form_audit`, `a11y_audit`, `perf_audit` and `visual_diff` now exit 2 when the start page cannot be opened; `layout_audit`, `launch_audit` and `session_audit` already did. A table test runs all eight against a dead address.
- Not covered: `visual_diff compare` on a dead address (tested through `snapshot` only).
