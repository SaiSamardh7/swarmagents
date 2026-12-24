# Worker result: REP-03B (repair round 3, user-approved)

- One shared guard in `_report.py` (`Guard`, `guard()`, `origin_of()`), installed by `click_audit.py` and `form_audit.py` on every context.
- R30 fixed: `click_audit` skips a submit control whose form posts to another origin (`click-offsite-form`) and reports a click whose request the guard blocked as `click-request-blocked` (skip). Before the fix the second local server received `POST /collect-click` with the typed email.
- R27a fixed for the three routes, each asserted on what the second server received: a POST redirected (307) to another origin delivers no body; typed values in a cross-origin GET are blocked while static assets still load; a cross-origin WebSocket is refused before the handshake. Blocked requests are recorded by host only.
- Stated limits (in both docstrings): data forwarded by the audited site's own server, service workers, requests after a page closes, typed values hashed or encoded by the page, values under 6 characters, a redirect that becomes a body-less GET.
- Behaviour changes: after a POST answered with 307/308 the page keeps the submitting address (all engines); in WebKit this holds for every same-origin redirect after a submission; a control that navigates to another site after the first load is now a skip, not "works".
- Not done by the worker: no permanent webkit/firefox tests for the guard (checked by hand); Python 3.9 not run (covered by the orchestrator's barrier run).
