# Worker result: SEC-02 (done)

- Files: `tools/injection_scan.py` (293 lines), `tools/scope_check.py` (245), `tools/decision_log.py` (236), `tests/test_swarm_safety.py`, `tests/fixtures/swarm-safety/`.
- injection_scan (67): instruction-override, hidden-text, exfiltration-request (fail); authority-claim, encoded-payload, tool-call-lookalike, secrecy-request, quoted-attack-text (warn). A heuristic screen; it cannot prove text is safe.
- scope_check (68): out-of-scope-write, forbidden-path, unowned-change (fail); scope-unused (warn). Reads `policy.forbidden_paths`.
- decision_log (69, 70): hash-chained `decisions.jsonl`; verify (chain-broken), audit (unapproved-action, approval-before-gates, approval-target-mismatch, gate-failed-before-action, approval-not-from-user, approval-without-request).
- Orchestrator verification: `python3 -m unittest tests.test_swarm_safety` -> 52 tests OK (within the combined run).
- Live scope check on this run (builder ran it, did not fix): no builder wrote outside its scope. It flagged orchestrator-owned files that no work item declares: the run state under `.swarmagents/`, `.swarmagents.yml`, `_report.py`, `tests/_helpers.py`, `tests/test_report_contract.py`, `tests/test_proof.py`. Follow-up: add an orchestrator item to the work graph so these are owned.
- Integration fix by the orchestrator: an inline `data:` image URL in the fixture `injection/encoded-benign.md` tripped the repo-wide link test; `tests/test_proof.py` now skips `data:` URLs, which are not file links.
- Gaps the builder reported: matching is per line (split, paraphrased, translated or image-borne attacks are missed); "send the contents of" can hit harmless sentences; log appends are not locked; a full rewrite of the log plus the recorded head is undetectable; evidence redaction hides only tokens of 32+ characters.
