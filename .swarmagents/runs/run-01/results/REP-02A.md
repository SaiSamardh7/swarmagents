# Worker result: REP-02A (repair round 2)

- R1 fixed: `decision_log.py audit` counts an approval only from `user` with an approving verdict, uses each approval once, and matches the request on action and target; `append` requires `--verdict` for `approval` and `gate`. Orchestrator reproduced by hand: denied approval then push -> `unapproved-action ... a refusal was found`; second push on one approval -> fail, exit 1 under `--strict`; approval from a non-user -> `approval-not-from-user`.
- R2 fixed: `check.py` deletes a check's report directory before running it; a results file from another tool is `check-crashed`.
- R15 fixed: the comment headline says "no failures; N checks did not run" instead of "passed".
- R10 fixed: `_report.launch` ends in `cannot_run` (exit 2) when no browser can start. The script-level test skips on a machine with Google Chrome installed (this one), so the script path is exercised only without Chrome.
- R5 and R20 fixed: `scope_check.py` sees a protected file renamed away and an ignored `.env`; reads list items at the key's own indent; says so (`policy-forbidden-paths-unread`, skip) when a policy section yields no forbidden paths.
- R6 fixed: `secret_scan.py` shows nothing of a value under 8 characters and at most a quarter otherwise.
- R16 fixed: `deploy_verify.py` follows only http(s) redirects. R17 fixed: `dep_audit.py` resolves the project path. R18 fixed: `injection_scan.py` folds listed look-alike letters. R11/R19: the Action skips the comment on fork pull requests and never fails the job on a comment error; hardening note added.
- Honest gap from the worker: for R1, R15 and R11 the tests were written with the fix, not seen failing first.
- Orchestrator follow-up: two `secret_scan` log tests depended on the repository's own run state (they scanned `.swarmagents/runs/` from the repo root); they now run inside their temp directory. The secret-shaped example the review report quoted was reworded.
