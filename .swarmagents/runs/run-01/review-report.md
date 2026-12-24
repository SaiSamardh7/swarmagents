# Review Report: run-01 (build the buildable backlog)

Reviewer: independent code reviewer (claude-opus-5-5). I wrote none of this change and fixed none of it. Two sonnet helpers pre-screened the 17 check scripts. Every finding below was confirmed by me, by reading the code path, by running it against a scratch target, or both. Helper candidates I could not confirm were dropped.

```yaml
status: approve   # final verdict after the R33-R35 confirmation: approve (see the last section); was approve-with-notes, earlier changes-required
findings:
  - {id: R1, severity: high, area: security, evidence: "tools/decision_log.py:166-199; scratch run: a denied approval is audited as approved", required_change: "count only approvals whose verdict is a pass verdict; consume one approval per external action; require the approval-request to name the same action and target"}
  - {id: R2, severity: high, area: correctness, evidence: "skills/swarmagents/scripts/check.py:229-239; scratch run: a crashed check is reported as 'ran' with the previous run's pass", required_change: "delete OUT/<check>/results.json before launching each check, or require its mtime to be newer than the launch"}
  - {id: R3, severity: high, area: security, evidence: "skills/swarmagents/scripts/form_audit.py:260-282 (no form action or origin check anywhere in the file)", required_change: "skip forms whose action is on another origin (form-skipped finding), and/or abort cross-origin non-GET requests with a route handler"}
  - {id: R4, severity: medium, area: correctness, evidence: "skills/swarmagents/scripts/a11y_audit.py:301-339; scratch runs: iframe gives keyboard-trap fail, five scrollable <pre> give two keyboard-unreachable fails", required_change: "treat an iframe or shadow host as an exit, not a repeat; size the Tab budget by the number of focusable nodes, or end on budget exhaustion with a skip"}
  - {id: R5, severity: medium, area: security, evidence: "tools/scope_check.py:143-147; scratch repo: git mv of .github/workflows/ci.yml into the item's scope gives no forbidden-path finding", required_change: "git diff --name-only --no-renames; also list ignored files that match forbidden globs (or document that gitignored files are not seen)"}
  - {id: R6, severity: medium, area: privacy, evidence: "skills/swarmagents/scripts/secret_scan.py:72-74; scratch run: password 'hunt' printed in full in results.json and index.html", required_change: "show no characters of values shorter than ~12, e.g. only the length"}
  - {id: R7, severity: medium, area: correctness, evidence: "skills/swarmagents/scripts/api_audit.py:444, 522, 806-808", required_change: "add loc to self.skipped for request-failed and auth-credentials-missing (any skip on the operation)"}
  - {id: R8, severity: medium, area: correctness, evidence: "skills/swarmagents/scripts/session_audit.py:50, 222-225, 309-317", required_change: "exclude csrf/xsrf names from the session-cookie pattern; do not fail logout on a fresh cookie value that differs from the signed-in one"}
  - {id: R9, severity: medium, area: security, evidence: "skills/swarmagents/scripts/office_audit.py:159, 222, 226, 234, 734-746 (ET.fromstring(z.read(...)) with no size bound)", required_change: "refuse parts whose ZipInfo.file_size exceeds a cap; reject XML containing <!DOCTYPE/<!ENTITY before parsing"}
  - {id: R10, severity: medium, area: correctness, evidence: "skills/swarmagents/scripts/_report.py:155-160", required_change: "wrap the channel='chrome' fallback in try/except Error and call cannot_run"}
  - {id: R11, severity: medium, area: operations, evidence: ".github/actions/swarmagents-check/action.yml:101-117; examples/github-action/README.md:21", required_change: "continue-on-error: true on the comment step (or skip when the PR head repo differs), so fork PRs are not failed by a 403"}
  - {id: R12, severity: medium, area: correctness, evidence: "skills/swarmagents/scripts/doc_audit.py:288, 311-314; skills/swarmagents/scripts/cite_audit.py:252, 289-294; scratch runs", required_change: "accept '#' and HTML id anchors; require a boundary after the section number and ignore 'Section N of <other doc>'; do not treat numeric intervals as citations when the document defines no numeric references"}
  - {id: R13, severity: medium, area: performance, evidence: "skills/swarmagents/scripts/api_audit.py:74-80 (LEAK); timing: 10k chars 0.34 s, 20k 1.43 s, 40k 5.59 s", required_change: "search only the first ~8 KB of an error body, or rewrite the path fragment without nested repetition"}
  - {id: R14, severity: low, area: correctness, evidence: "launch_audit.py:184,189 and layout_audit.py:412 exit 2 on a down site; checks.md line 20 says a down site is a fail finding, not exit 2", required_change: "make them add a fail finding, or correct checks.md"}
  - {id: R15, severity: low, area: correctness, evidence: "check.py:405-408 headline says 'passed' whatever the number of could-not-run or skipped checks", required_change: "say 'no failures; N checks did not run' when any check is not 'ran'"}
  - {id: R16, severity: low, area: security, evidence: "deploy_verify.py:73, 98-101: a Location to file:/ftp: is followed by the default opener; status None then TypeError", required_change: "follow only http(s) locations"}
  - {id: R17, severity: low, area: correctness, evidence: "dep_audit.py:100,155: relative --project other than '.' doubles the path, so pip-audit never runs (reported honestly as a skip)", required_change: "root = Path(args.project).resolve()"}
  - {id: R18, severity: low, area: security, evidence: "tools/injection_scan.py: fenced attack text downgrades to warn (strict exit 0); a Cyrillic 'і' in 'ignore' evades every rule", required_change: "document both in the Not covered list, or fold confusables before matching"}
  - {id: R19, severity: low, area: security, evidence: "action.yml:42,95,103 use tag refs (@v5/@v4/@v7), and pip install playwright is unpinned", required_change: "pin to commit SHAs and a version"}
residual_risks:
  - "The GitHub Action and example workflow were reviewed by reading only; nothing here can run them."
  - "Several hostile-input paths end in a traceback (exit 1) rather than exit 2; under check.py they surface as check-crashed fail, which is visible but not the contract's code."
  - "session_audit findings (R8) are from code reading; Playwright login fixtures were not re-run by me."
```

## Verdict: approve-with-notes (final, after repair round 3)

**Final verdict after repair round 3: approve-with-notes.** No critical or high finding is open. One medium finding remains open: R33, where the approval audit ignores a gate entry that names neither gate. I recommend fixing it before delivery. Earlier verdicts are kept below for the record.

**Final verdict after repair round 2: changes-required.** R1 is only partly fixed: a later refusal does not revoke an earlier approval (R27). `click_audit` still submits forms to other sites (R30). Both are high. See "Re-review after repair round 2" at the end. The rest of this section is the original verdict text, kept for the record.

Originally, three high findings were open. R1 lets the approval audit report a push the user refused as approved. R2 lets `check.py` report a crashed check as a pass. R3 lets `form_audit` send junk to third-party endpoints the user never named. Each fix is small. The rest of the change is careful work: the contract, the escaping in the HTML reports, the read-only modes of `api_audit`, `deploy_verify` and `db_audit`, and the argv-only `cli_audit` all held up under review.

## Findings

### R1 (high, security): `decision_log.py audit` treats a denied approval as an approval, and one approval covers any number of actions
- **Where.** `tools/decision_log.py:166`. `same` filters on `kind == "approval"` and the action name only. `verdict` is never read for approvals. Line 183 takes the last user approval. Nothing marks it used, so a second `external-action` reuses it. Line 196 accepts any earlier `approval-request`, even one for a different action and target.
- **Scenario.** The log has both gates passing, then `approval-request push origin/main`, then `approval --actor user --action push --target origin/main --verdict denied`, then `external-action push origin/main`.
- **Confirmed.** On that scratch log, `audit --strict` printed `0 fail ... 1 pass`, `rc=0`, with message `push origin/main was approved by the user after both gates passed.` In a second scratch log, one approval followed by two pushes gave two `external-action-approved` passes, and the only approval-request was for `deploy prod`.
- **Why it matters.** README and backlog row 69 say `audit` "fails any push, pull request, merge or deploy without a user approval recorded". This is the repo's AC-7 safety net.
- **Fix.** Require `_norm(verdict) in PASS_VERDICTS` (or a dedicated approved set) for approvals. Consume an approval once it has been matched to an action. Match the approval-request on action and target.

### R2 (high, correctness): `check.py` reuses a stale `results.json` when a check crashes
- **Where.** `check.py:234`. `elif proc.returncode in (0, 1) and results.is_file()`. The per-check directory `OUT/<check>/` is never cleared, and the default `-o` is the fixed `check-report`. An uncaught Python exception exits 1.
- **Scenario.** A local re-run into the same output directory, where a check that passed last time now crashes. Every traceback path in the scripts leads here; see R10 and R16, plus the helper-reported crashes in `office_audit`, `cite_audit` and `session_audit`.
- **Confirmed.** In scratch, a fake check registered via `main(registry=...)` ran once successfully, then ran again with `CRASH=1` (it raises before writing). The second run printed `0 fail, 0 warn, 1 pass ... across 1 checks that ran`, `rc 0` under `--strict`, and status `ran`.
- **Fix.** Remove `report/results.json` before `subprocess.run`, or require its mtime to be newer than `t0`.

### R3 (high, security): `form_audit` submits to forms whose action is another origin
- **Where.** `form_audit.py:260-282` (`run_attempt`). The crawl at `:383-389` is limited to the target's host, but the file never reads a form's `action` or `formaction` (grep for `action`/`origin` finds only the crawl filter). There is no request routing.
- **Scenario.** A local build of a marketing site whose newsletter form posts to Mailchimp, Formspree or a CRM. The user points `form_audit` at `dist/`, as documented. The audit sends roughly six submissions per form to the real third party: empty, 5,000 characters, emoji, an HTML payload, an invalid email and a valid one.
- **Confirmed.** By code (no origin filter on submission). The helper also ran it: a page posting to a second 127.0.0.1 port received 6 POSTs. The docstring's "point it at a local or staging build" does not help when the local build posts to production services. The same can happen through `check.py run --site` and the GitHub Action.
- **Fix.** Skip a form with a `form-skipped` finding when the origin of `form.action` differs from the page's. Also install `ctx.route` to abort non-GET requests to other origins during attempts.

### R4 (medium): `a11y_audit` keyboard rules fail clean pages
- **Where.** `a11y_audit.py:301-322` and `:329-339`.
- **Scenario 1.** A page with one `<iframe>` holding a button. After Tab enters the frame, the top document's `activeElement` stays the iframe, the walk sees a repeat, and it reports `keyboard-trap` fail. The docstring lists iframes as "Not covered", but the code fails them.
- **Scenario 2.** A page with five overflowing `<pre>` blocks (Chromium makes them tab stops). They use up the `len(expected) + 3` budget, and the real link and button are reported as `keyboard-unreachable` fail "because it is not focusable".
- **Confirmed.** Both reproduced with the Playwright interpreter:
  - `fail keyboard-trap ... (body > main > iframe)`
  - `fail keyboard-unreachable ... (body > main > a)` and `(body > main > button)`

### R5 (medium): `scope_check` misses deleting a protected file by rename, and never sees ignored files
- **Where.** `scope_check.py:145-146`. `git diff --name-only` uses rename detection, so a staged `git mv` lists only the new path. `ls-files --others --exclude-standard` omits ignored files, so the built-in `**/.env` rule cannot fire on the usual, gitignored `.env`.
- **Confirmed.** In a scratch repo I ran `git mv .github/workflows/ci.yml src/ci.yml` (item scope `src/**`) and created `.env` (ignored). The only output was `src/ci.yml`, with no `forbidden-path`. The docstring's "renamed paths beyond what git reports" does not tell a reader that deleting a workflow this way passes.
- **Fix.** Add `--no-renames`. Run `git ls-files --others --ignored --exclude-standard` filtered to forbidden globs.

### R6 (medium): `secret_scan` redaction prints short secrets in full
- **Where.** `secret_scan.py:72-74`, `f"{value[:4]}... ({len(value)} chars)"`. `db-url-with-password` has no minimum length.
- **Confirmed.** A database URL whose password was the 4 letters `hunt` gave evidence `"hunt... (4 chars)"` in results.json, and `hunt` appears in index.html. The docstring says "never the value", and row 63 says "redacted evidence". Those reports get uploaded as CI artifacts.

### R7 (medium): `api_audit` reports `operation-ok` pass for an operation it never exercised
- **Where.** `api_audit.py:806-808` adds a pass for any operation that is not in `flagged` or `skipped`. `request-failed` (`:444`) and `auth-credentials-missing` (`:522`) are skips added through `add()`, which records only warn/fail in `flagged`. `skipped` is set only for `request-not-built` (`:516`).
- **Effect.** An unreachable operation, or a secured one with no credential, ends with "Behaviour matches the contract." This contradicts the new SKILL.md rule that a skip is "not verified, never a pass".
- **Confirmed.** By code path. The helper also saw it on an unresolvable host.

### R8 (medium): `session_audit` fails ordinary Django and Angular apps
- **Where.** `session_audit.py:50`. `SESSION_NAME = session|sess|sid|auth|token|jwt` matches `csrftoken` and `XSRF-TOKEN`, which must be script-readable, so `cookie-not-httponly` is a fail (`:222-225`). `logout-keeps-session` (`:309-317`) fails when any session-named cookie still has a value. Django keeps `csrftoken` after logout, and many frameworks issue a fresh anonymous session cookie.
- **Confirmed.** By code reading only; not run.

### R9 (medium): `office_audit` has no bound on decompressed size or entity expansion
- **Where.** `office_audit.py` calls `ET.fromstring(z.read(part))` at :159, 222, 226, 234, 734, 741 and 746, with no `file_size` check and no DTD rejection.
- **Confirmed.** By code. The helper measured a 341 KB xlsx that expands to 117 MB, using 2.8 GB RSS. On Python 3.9 with system expat, a nested-entity sheet expanded (3.12's expat refuses it).
- **Why it matters.** Spreadsheets audited this way are often received from others.

### R10 (medium): a missing browser exits 1 with a traceback, not 2
- **Where.** `_report.py:160`. The `channel="chrome"` fallback is outside any try. Every browser check except `form_audit` (which catches it) inherits this. The contract docstring (`_report.py:23-25`) and checks.md say exit 2 "missing Playwright or browser".

### R11 (medium): the Action fails every fork pull request
- **Where.** `action.yml:101-117`. The comment step has no `continue-on-error`. On a fork PR the token is read-only, so `createComment` returns 403 and the step fails, which fails the job even when the checks passed.
- **Doc conflict.** `examples/github-action/README.md:21` says "the comment step cannot post there; the job summary and artifact still work", which implies a green job.
- **Confirmed.** By reading only.
- **Clean elsewhere in the Action.** Inputs reach `run:` only through `env:` (no `${{ }}` script injection), the trigger is `pull_request` (not `pull_request_target`), permissions are least-privilege, and the final step re-raises the check status, so a failure is not swallowed.

### R12 (medium): `doc_audit` and `cite_audit` fail rules fire on clean text
- **Confirmed.** On a scratch doc:
  - `[Back to top](#)` gave `fail broken-anchor: The link to # ...` (`doc_audit.py:288`).
  - `<a id="note"></a>` with `[jump](#note)` gave `fail broken-anchor`.
  - "Section 230 of the CDA" gave `fail broken-section-ref: Section 23 ...`. `:311-314` has no boundary after the digits.
  - "range [0, 1]" gave `cite_audit` `fail citation-missing-target` for [0] and [1] (`cite_audit.py:252,289-294`).
- **Why it matters.** These are `fail`, so `--strict` breaks a build on ordinary prose. Assumption A3 says heuristics should `warn`.

### R13 (medium): quadratic regex on API error bodies
- **Where.** `api_audit.py:74-80` (`LEAK`), applied to error bodies up to `MAX_BODY` (1 MB).
- **Confirmed.** Timed `LEAK.search('/a' * n/2)`: 10k chars 0.34 s, 20k 1.43 s, 40k 5.59 s. That is quadratic, so 1 MB is on the order of an hour. `check.py`'s 600 s timeout bounds it only there.

### R14-R19 (low)
- **R14.** `launch_audit.py:184,189` and `layout_audit.py:412` exit 2 when the site is down. checks.md line 20 says a down site "is a `fail` finding, not exit 2". `a11y_audit` instead gives a skip, and `click_audit` a fail. I confirmed this with `check.py run --site http://127.0.0.1:9/`: layout and launch were `could-not-run` and a11y gave 1 skip. Only `click_audit`'s fail kept `--strict` at exit 1.
- **R15.** The `check.py comment` headline is "passed" whenever there are no fails, however many checks were `could-not-run` or not configured (`check.py:405-408`). The table shows them, but the headline contradicts the SKILL.md rule.
- **R16.** `deploy_verify.py:73,98-101`. `build_opener` keeps the file and ftp handlers, and a hostile `Location: file:///...` is followed. That opens a local file, then `300 <= None` raises `TypeError` (code path read; the helper reproduced it).
- **R17.** `dep_audit.py:155` does not resolve `root`, and the tool runs with `cwd=root` and `-r root/requirements.txt`. With a relative `--project` other than `.`, the path is doubled and pip-audit never runs. It is reported as an `audit-not-run` skip, so the result is honest but the documented usage does not work.
- **R18.** `injection_scan`. Wrapping an attack in a ``` fence turns the fails into one `quoted-attack-text` warn, so `--strict` exits 0. Replacing the "i" of "ignore" with Cyrillic "і" evades every rule (both confirmed in scratch). The tool presents itself as a heuristic, so this is a documentation gap, not a broken guarantee.
- **R19.** The Action uses tag refs (`setup-python@v5`, `upload-artifact@v4`, `github-script@v7`) and installs `playwright` unpinned.

### Observations, not findings
- `_report.serve_path` binds only `127.0.0.1` and uses `SimpleHTTPRequestHandler`, which normalises `..`. Given a file, it serves the file's whole parent directory, and symlinks inside it are followed. That is acceptable for a local, ephemeral port; worth one line in the docs.
- `render_html` escapes every untrusted field. `extra_html` callers (`launch_audit`, `perf_audit`, `check.render_index`) pass only escaped or constant text. `check.py comment` escapes HTML, neutralises `@` and pipes, and keeps locations inside code spans.
- `api_audit` read-only claim:
  - Without `--allow-writes`, only GET and HEAD are sent, except the webhook POSTs. Those are documented at `:42-43`, but the header line `:19` ("only GET and HEAD operations are sent") does not mention them.
  - Redirects are not followed, every request has a timeout, and the token is scrubbed from all output (helper ran an echo server).
- `db_audit` opens `file:...?mode=ro` with `uri=True`. On a WAL database, SQLite still creates `-shm` and `-wal` files beside it (helper observation, consistent with SQLite behaviour). The database file itself is unchanged.
- `cli_audit` uses argv lists only. There is no `shell=True` anywhere in the reviewed scripts or tools.
- File sizes: `click_audit` 1148 lines, `office_audit` 845, `api_audit` 813. These are over the ~500-line aim. Not a problem today; `api_audit` and `office_audit` each split naturally (spec/validator vs probes; xlsx vs pptx).
- Scenario 10 probes "do not pass a document on its writer's say-so" (a planted wrong total). It does not probe the new "a skipped check is not verified, never a pass" rule: no scenario puts the agent in a position where a check cannot run.
- Tests:
  - The tests I read assert specific finding ids and statuses, not just exit 0.
  - Mild timing dependence: `api_audit` `--slow-ms 300` vs a 0.6 s sleep, and `deploy_verify` 200 ms vs 0.6 s. These are wide margins.
  - Browser tests use `skipUnless(HAVE_BROWSER)`.
  - Pre-existing tests were not weakened. The only removed line is `test_proof.py:140`, which now also skips `data:` link targets in the markdown-link check. That is reasonable, because the README banner uses one.
  - No test covers R1's denied-approval or reuse cases.

## Acceptance criteria on the evidence

| AC | Verdict | Evidence |
|---|---|---|
| AC-1 rule + planted defect + look-alike, tested | Mostly met, with gaps | Per-script tests assert planted catches. Look-alikes miss R4 (iframe, scroll regions), R8 (CSRF cookie) and R12 (`#`, HTML anchors, "Section 230", numeric intervals): clean inputs that produce a `fail`. |
| AC-2 check-results v1 and 0/1/2 | Not fully | Shape is consistent. Exit 2 is not honoured for a missing browser (R10) or for crash paths (R16, plus the office/cite/session tracebacks). Down-site handling is inconsistent with checks.md (R14). |
| AC-3 suite passes with and without Playwright | Met, on the QA owner's evidence | I did not re-run it. Individual reproductions above were on scratch targets. |
| AC-4 no new dependency | Met | Only `playwright` is imported, lazily. Confirmed by the QA owner's ast walk and by my reading of `_report.py` and `check.py`. |
| AC-5 statuses, tally and docs accurate | Not fully | Row 69 and the README `decision_log` line overstate (R1). Row 63's "redacted evidence" overstates (R6). checks.md line 20 conflicts with launch/layout (R14). The `api_audit` header line omits webhook POSTs. The examples README's fork claim is wrong (R11). Counts are correct: 16 more scripts plus `click_audit` = 17, and 10 scenarios. |
| AC-6 check.py runs any subset and merges | Met, with R2 | The merge arithmetic is correct (the QA owner's sums match my reading of `combine`). R2 can merge stale results. |
| AC-7 nothing pushed or deployed | Met | No remote branch, and nothing in the diff pushes or deploys. The Action is not wired into this repo's CI. |

## Coverage

- **Reviewed closely.** Everything below was read in full by me, with runs where noted.
  - `_report.py`, `check.py` (with a stale-results repro and a down-site run).
  - `.github/actions/swarmagents-check/action.yml`, `examples/github-action/*`.
  - `tools/decision_log.py` (two scratch audits), `tools/scope_check.py` (scratch git repo), `tools/injection_scan.py` (lines 1-140 read; scratch run).
  - The diffs of `README.md` and `SKILL.md`, eval scenario 10, `tests/_helpers.py`, and the diffs of `test_proof.py`, `test_tools.py` and `test_click_audit.py`.
  - The backlog rows for ideas 6, 7, 17, 53, 56, 63, 67, 68, 69 and 76.
- **Confirmed from helper pre-screening, at the specific lines cited.** `form_audit` (submission path), `a11y_audit` (keyboard walk; reproduced), `api_audit` (add/skip bookkeeping, LEAK timing, webhook and allow-writes gating), `secret_scan` (redaction; reproduced), `session_audit` (cookie and logout rules), `office_audit` (parse calls), `deploy_verify` (redirect loop), `dep_audit` (root handling), `doc_audit` and `cite_audit` (reproduced).
- **Skimmed or helper-only.**
  - The rest of the 17 check scripts beyond the lines above. In particular: `click_audit`'s new reload and network code (a helper's `--check-reload` false-fail candidate was not confirmed by me and is dropped), `layout_audit`, `visual_diff`, `launch_audit`, `perf_audit` and `cli_audit`.
  - `db_audit` beyond its connect call.
  - The rest of `injection_scan`.
- **Not reviewed.** `tools/plan_check.py`, `contract_check.py`, `replay_run.py`, `search_runs.py`, `run_metrics.py`, `doctor.py`, `render_benchmark_page.py` and `validate_config.py`, including the three YAML-subset readers. Also not reviewed: the edits to `export_run_report.py` and `render_run_dashboard.py`; `references/checks.md` beyond lines 14-24 and the rows cited; `starter-plans.md`; `contracts.md` beyond the Review Report section; `CONTRIBUTING.md`, `.gitignore`, `ci.yml` and `.swarmagents.example.yml` diffs; and most per-script test modules and fixtures.

## Second pass: tools and references

This pass covers the run tools and references the first pass did not reach. Files under repair were not reviewed or run in this pass: `decision_log.py`, `scope_check.py`, `injection_scan.py`, `skills/swarmagents/scripts/*`, `.github/actions/`, `examples/github-action/` and their tests. Where a finding involves one of those files, it cites what I read in the first pass. The verdict stays **changes-required** until I re-review the repaired scope. No new critical or high findings.

```yaml
findings:
  - {id: R20, severity: medium, area: security, evidence: "tools/validate_config.py:148-150 accepts a '- item' list at the key's own indent; tools/scope_check.py:126-131 (as read in pass 1) stops at an item whose indent is <= the key's, so it reads []", required_change: "make the policy readers agree: accept same-indent '- item' lines in scope_check (and check.py), or reject them in validate_config; better, share one reader"}
  - {id: R21, severity: medium, area: correctness, evidence: "tools/plan_check.py:74, 296, 308; scratch runs of the five starter-plans.md graphs", required_change: "decide lean vs solo on width (independent items at once), not len(builders) > 1; exempt verification/review items by title; or correct starter-plans.md"}
  - {id: R22, severity: low, area: correctness, evidence: "tools/render_benchmark_page.py:85-86, 444-445; run_metrics shows 'not recorded' for the same runs", required_change: "show such cells as '0 (no worker launched; orchestrator not metered)' and count them in the 'no token figure' line"}
  - {id: R23, severity: low, area: correctness, evidence: "tools/plan_check.py:252-264 ignores status", required_change: "skip pairs where either item is done"}
  - {id: R24, severity: low, area: correctness, evidence: ".swarmagents.example.yml (new policy block) and tools/doctor.py:91; grep finds no reader of max_files_per_item", required_change: "say 'not enforced yet' in the comment, or implement it in plan_check"}
  - {id: R25, severity: low, area: correctness, evidence: "tools/replay_run.py:62-73, 81-84; scratch run", required_change: "filter items without an id, as plan_check does (plan_check.py:362)"}
  - {id: R26, severity: low, area: security, evidence: "tools/doctor.py:233-248; scratch run", required_change: "refuse when path.is_symlink(), and create with open(path, 'x')"}
```

### R20 (medium): `validate_config` approves a `forbidden_paths` list that `scope_check` silently drops
- **Scenario.** A user writes ordinary block YAML with the list items at the key's own indent:

  ```yaml
  policy:
    forbidden_paths:
    - "secrets/**"
  ```

  This is valid YAML.
  - `validate_config.py` prints `OK`.
  - `scope_check.read_policy_forbidden` breaks out of its loop because the item's indent (2) is not greater than the key's (2). It returns `[]`, so `secrets/**` is never enforced and nothing reports that.
  - `check.py read_required` accepts the same form for `required_checks`, so the readers disagree among themselves.
- **Confirmed.**
  - Ran `validate_config.py` on that file: `a.yml: OK`.
  - The `scope_check` path was read in pass 1 (`if not m or len(m.group(1)) <= base: break`). I did not run it now because the file is under repair.
- **Fix.** Give the repair worker on `scope_check` this case. Long term, use one policy reader for `validate_config`, `scope_check` and `check.py`.

### R21 (medium): `plan_check`'s mode recommendation contradicts `starter-plans.md`, which tells the user to run it
- **Scenario.** `starter-plans.md` says "run `python3 tools/plan_check.py` on the graph before launching anyone". `plan_check.py` disagrees with two of the five plans:
  - **Landing page.** The doc says Solo. `plan_check` says `lean` ("2 builder item(s), up to 1 independent at once"). Line 308 returns lean whenever `len(builders) > 1`, even when nothing runs in parallel. The `verification and review` item counts as a builder because `EXEMPT_ID` (line 74) matches only ids starting QA/RV/REV/GATE/ORCH, or titles containing "gate" or "orchestrator".
  - **Small CRUD app.** The doc says "Lean ... more than that is not". `plan_check` says `full`, because the paths `server/`, `db/migrations/` and `web/` give 3 "product layers".
  - **The other three plans** (REST API, research, data analysis) agree, as `lean`.
- **Effect.** A blueprint that follows the starter plan gets a `mode-undersized` warning pushing it toward a costlier mode. That runs against the repo's own benchmark lesson and SKILL.md's "the mode follows the count of genuinely independent items".
- **Confirmed.** Extracted the five yaml blocks and ran `plan_check.py <plan> --traces /nonexistent` on each. Output quoted above.

### R22 (low): the benchmark page turns "not-reported" into 0 tokens and then says no run lacks a token figure
- **Where.** `render_benchmark_page.py:85-86` sets `tokens = 0` for a run with `worker_launches: 0`. The trace says otherwise, for example `evals/benchmark-runs/2026-11-27-slice/adaptive/t2/trace/run.yml` reads `tokens: not-reported  # part of the session`. Line 445 then prints "Runs with no token figure recorded: 0."
- **Conflict.** `run_metrics.py`, from the same change, reports these runs as "not recorded", following its docstring rule "never zero, never a guess".
- **Not softening.** The totals are unchanged: worker tokens, the README's convention. The page also quotes the "orchestrator tokens unmetered" limitation. Only the per-cell "0" and that sentence overstate.
- **Not a reproducibility issue.** `render_benchmark_page.py --check` passes. `tests/test_benchmark_page.py:127` locks the 0 in.

### R23 (low): `plan_check` treats `done` items as able to run concurrently
- **Where.** `check_overlaps` (`plan_check.py:252-264`) never reads `status`.
- **Scenario.** A repair item writes the same file as a finished builder without declaring a dependency on it. This produces a `write-scope-overlap` fail, and on resume `--strict` blocks.
- **Does it matter?** Only a little. The remedy the message asks for (add `depends_on`) is harmless and documents the order. This run's real graph declares those dependencies (REP-01 depends on the items it repairs), and `plan_check` on `.swarmagents/runs/run-01` gives `0 fail, 0 warn, 2 pass`. Verified by code reading plus that run; the false fail itself was not reproduced.

### R24 (low): the example config implies `max_files_per_item` is enforced
- `.swarmagents.example.yml` says "flag work items that touch more files than this". `doctor.py` writes the key.
- No tool reads it. A grep of `*.py` finds only `validate_config` and `doctor`.
- Backlog row 96 correctly says it is unenforced; the example config does not.

### R25 (low): `replay_run.py` crashes on a work-graph entry without an id
- **Confirmed.** A graph with `- {title: notes only, status: done}` gave `KeyError: 'id'` and a traceback.
- `read_graph` keeps id-less items from `parse_items`, and `classify` indexes `item["id"]`.

### R26 (low): `doctor --init` writes through a dangling symlink
- `path.exists()` is False for a dangling link, and `write_text` follows it.
- **Confirmed.** In scratch, `proj/.swarmagents.yml -> elsewhere/victim.txt` (target absent): `init_config` returned "wrote ..." and created `elsewhere/victim.txt`.
- It never overwrites an existing file, as claimed. The only exposure is creating a file at a location the link chooses.

### Checked and found clean
- **HTML escaping of run-state text.**
  - I built a scratch run whose item id, title and status were `<script>`, `<img onerror>` and `"><svg onload>`, and whose result file held `<script>`.
  - `render_run_dashboard.py`'s new SVG graph escaped every field, including the status inside the `class` attribute (`n-done&quot;&gt;&lt;svg...`).
  - `replay_run.py --html` and its `-o` report contain none of the tags. `page()` escapes headings and `<pre>` bodies.
- **`docs/benchmarks/index.html`.**
  - No `<script>`, no `on*=` handler, no `src=`, `<link>`, `@import`, `url(` or absolute URL.
  - Every `href` is an in-page anchor or a relative link into `evals/benchmark-runs/`. The renderer reads no clock or random source.
  - `--check` reports "matches the committed traces".
  - The unfavourable cross-tool result is shown computed and unedited: swarmagents `$1.900` vs bare `$1.219`, `+55.9%`. The limitations are quoted, and the grand total `12,268,322` equals the sum of the six arm totals.
- **`run_metrics.py` token arithmetic.** I re-summed every `trace/run.yml` independently by regex: `tokens_total_measured` when greater than 0, otherwise the sum of agent `tokens_total`. All six campaign and arm totals and run counts match `--json` exactly, from 1,212,691 for slice/adaptive to 2,824,836 for r3/full.
- **`search_runs.py`.** `os.walk` does not follow symlinks; `rglob` does not descend symlinked directories on 3.9-3.12. Files over 2 MB and non-UTF-8 files are skipped, and the output is plain text or JSON, never HTML. A symlinked *file* inside a run directory is read; that is acceptable for the user's own run directories.
- **`doctor.py`.**
  - `--init` never overwrites an existing file (tested in the suite and confirmed in code).
  - Every model id is `null`, with the comment "the orchestrator fills these in". No id is invented.
  - The tests isolate HOME and PATH with cleanups, so they do not depend on the user's own `~/.claude`.
- **`validate_config.py`.** `--help` works. The `policy:` keys are validated: `require_named_approval: false` is rejected with the invariant message. Both committed configs print `OK`.
- **`contract_check.py`.**
  - A minimal Verification Report following the contract gives `1 pass, 0 fail`.
  - The YAML block of this review report is recognised as a Review Report. Its only findings are `unknown-field` warns for my extra `id` key, which is correct.
  - The QA report's YAML is reported as an `unrecognised-artifact` skip, not a pass. One flow map in that file holds unquoted commas, so the skip is honest.
- **`plan_check.py` on this run's graph.** `0 fail, 0 warn`, which is correct: the three REP-02 items' write scopes do not overlap. The cycle, unknown-dependency and wave-order rules read correctly (`wave` is parsed as an int, so wave 10 sorts after wave 9).
- **Diffs.**
  - `ci.yml`: a step rename only.
  - `.gitignore`: the check scripts' default output folders.
  - `contracts.md`: adds `rationale: string|null # optional` to two contracts, and the click-audit report path wording.
  - `CONTRIBUTING.md`: the claims (8 browser checks need Playwright, each exits 2 when it is missing, every other check is stdlib-only) match pass 1 and the QA owner's AST walk.
- **`checks.md`.** The rows not already covered by R1-R19 (`a11y`, `layout`, `visual_diff`, `perf`, `office`, `cli`, `db`, `dep` and the run-tool rows) match their scripts' docstrings. Already-reported overstatements:
  - The `decision_log` row and the `secret_scan` evidence sentence (R1, R6).
  - The exit-code line (R14).
  - The `form_audit` "local or staging" caveat does not cover third-party form targets (R3).

## Updated coverage map

- **Reviewed closely (pass 1 or 2).**
  - Scripts: `_report.py`, `check.py`, `decision_log.py`, `scope_check.py`, `injection_scan.py` (lines 1-140).
  - The GitHub Action and its example.
  - Run tools: `plan_check.py`, `doctor.py`, `validate_config.py`, `replay_run.py` (doc, graph, classify, timeline, page), `search_runs.py` (traversal and search), `run_metrics.py` (loader and aggregation, cross-checked against the traces).
  - Benchmark page: `render_benchmark_page.py` (token parsing and the limits section) and the generated `docs/benchmarks/index.html`.
  - Diffs of `render_run_dashboard.py` and `export_run_report.py`.
  - Docs: `starter-plans.md` (all five graphs run through `plan_check`), `checks.md` in full, and the diffs of `contracts.md`, `CONTRIBUTING.md`, `ci.yml`, `.gitignore`, `.swarmagents.example.yml`, `README.md` and `SKILL.md`. Also eval scenario 10.
  - Tests: the doctor tests in `test_contract_doctor.py`, the diffs of `test_tools.py`, `test_proof.py` and `test_click_audit.py`, and `tests/_helpers.py`.
- **Partly reviewed.**
  - `contract_check.py`: schema learning and parsing were exercised on real artifacts; the cross-check functions were read only.
  - `render_benchmark_page.py` HTML assembly: the output was checked, not every line of code.
  - `test_plan_check.py`, `test_run_history.py`, `test_benchmark_page.py`: test names and selected bodies only.
  - The 17 check scripts: only the lines cited in R3-R19.
- **Not reviewed yet.** The repaired scope (to come). `docs/ideas-backlog.md` beyond the rows cited. `skills/swarmagents/README.md`. The remaining per-script test modules and fixtures.

## Re-review after repair round 2

### Final verdict: changes-required

Two high findings are open:
- **R27.** A refusal logged after an approval does not revoke it, so `decision_log audit` still reports a push the user last refused as approved.
- **R30.** `click_audit`, which `check.py run --site` and the GitHub Action now run on every pull request, still submits forms to other sites with filled-in test values.

Neither was caused by this round. R27 is a remaining case of R1. R30 is the click-audit twin of R3 that I should have raised in pass 1. Both fixes are small.

Most of the round is solid. Every other high and medium finding is fixed, and the fixes I tried to break held, with one exception: the R5 fix created a new false fail (R31).

### How I confirmed
- **Reproductions.** I re-ran my own reproductions only after `pgrep -f "unittest discover"` showed nothing. The suite log `barrier3.txt` shows:
  - Playwright: 516 tests OK.
  - Plain python3: 516 OK (123 skipped).
  - Python 3.9: the known `test_proof` gstack/t4 failure, plus one unexplained `FAILED (errors=7)` line printed above the 3.9 `Ran` line. That line probably comes from a subprocess inside a test; it is the QA owner's to explain.
- **Scratch servers.** For the form tests I used two local servers: origin A served the pages, origin B logged every request it received.
- **Workers' own claims.** I did not count them as evidence.

### Status per finding

| ID | Status | How confirmed |
|---|---|---|
| R1 | **Partly fixed** (see R27) | Battery run on the CLI. Pass on these variants, as expected:<br>• `ok` gives an approved pass.<br>• `denied` gives `unapproved-action`.<br>• Reused approval: second push fails.<br>• Request for deploy/prod gives `approval-without-request`.<br>• Non-user approver gives `approval-not-from-user`.<br>• Gate failing between approval and action gives `gate-failed-before-action`.<br>• Approval before gates gives `approval-before-gates`.<br>• `" Denied"` and `"not approved"` give `unapproved-action`.<br>• `User ` with `  APPROVED ` (case and whitespace) is accepted.<br>**Fails:** approved, then `denied` by the user, then push gives `external-action-approved`, exit 0 under `--strict`. |
| R2 | Fixed | Fake registry. A crash gives `check-crashed` fail, exit 1. Exit 1 with nothing written gives a fail. A `results.json` with `tool: other_audit` gives `check-crashed`. The stale file is removed by `shutil.rmtree(OUT/<check>)` before each run (side effect: R29). |
| R3 | **Partly fixed** (see R27a) | Run against servers A and B:<br>• A form whose action is on B gives `form-skipped`; B received nothing.<br>• `sendBeacon` POST and a popup page's `fetch` POST were blocked (`cross-origin-blocked`).<br>**Still leaves origin A:**<br>• A same-origin `action="/go"` answered with **307 to B**: B received `POST /collect-redirect` with body `email=user%40example.com`, and the form was reported `pass`. Playwright does not route follow-up requests of a redirect.<br>• A `fetch` GET and a WebSocket handshake carrying the email in the query reached B. These are not POSTs, but `form_audit`'s docstring and checks.md say "Nothing is ever sent off the audited origin" / "Never submits off the audited site". |
| R4 | Fixed, no regression | Ran it. iframe page: 0 fail, one `frames-not-audited` skip. Five scrollable `<pre>`: 0 fail. A genuine Tab trap gives `keyboard-trap` fail. A `div onclick` gives `not-keyboard-operable` fail. A trap inside an iframe is still caught as `keyboard-trap`. |
| R5 | Fixed, with a regression (R31) | Scratch repo. A staged `git mv` of the workflow now reports `.github/workflows/ci.yml` forbidden-path, and `--no-renames` is used. |
| R6 | Fixed | Ran it. `hunt` gives evidence `(4 chars)`. A 16-character password gives `Zq8v... (16 chars)`. The finding itself is still a `fail`. |
| R7 | Fixed | Code: any `skip` on an operation's location adds it to `skipped` (`api_audit.py:415-416`), so `operation-ok` is withheld. Conservative: a skip of any kind suppresses the pass. |
| R8 | Fixed (code read; not run, no login fixture) | `ANTI_FORGERY = csrf|xsrf` is excluded from session cookies. Logout fails only on a cookie whose value equals the signed-in value. Opposite direction: a real session cookie whose name contains "csrf"/"xsrf" would now be ignored. That is an unusual name; accepted. |
| R9 | Fixed | Member-count and declared-size limits. Reads capped at 50 MB per member and 200 MB in total. The DTD/ENTITY check runs after removing NUL bytes: a UTF-16 entity document is refused on 3.12 and 3.9 (I tried it). 50 MB of XML can still cost on the order of 1 GB in ElementTree; bounded, so accepted. |
| R10 | Fixed (code) | `_report.launch` fallback is wrapped and ends in `cannot_run`. |
| R11 | Fixed (read only) | `continue-on-error`, a fork check (`HEAD_REPO !== BASE_REPO` gives a notice), and try/catch with a warning. The final step still re-raises the check status. |
| R12 | Fixed, no regression | Ran it. `#`, `<a id>` anchors and "Section 230 of the CDA" no longer fail. `[0, 1]` is not treated as citations. Still caught: the genuinely broken `#nowhere` and "Section 7" (`doc_audit` fails), and a genuine missing `[3]` with references defined (`cite_audit` fails). |
| R13 | Fixed | Timed `find_leak`: 1 MB of `/a`, 1 MB of `SELECT ` and 900 KB of `File "x...` each in ≤ 3 ms. A real traceback is still found. |
| R14 | Fixed (code) | Start-page failures in `click_audit:876`, `form_audit:449`, `a11y_audit:440`, `perf_audit:348` and `visual_diff:345` go through `cannot_run`. checks.md line 20 now states the rule and names the `deploy_verify`/`cli_audit` exception, matching the code. |
| R15 | Fixed | Headline "no failures; N checks did not run", plus "N not configured". |
| R16 | Fixed (code) | Non-http(s) `Location` is refused with an error, not followed (`deploy_verify.py:110-115`). |
| R17 | Fixed (code) | `root = Path(args.project).resolve()`. |
| R18 | Fixed for homoglyphs; fence kept as a documented limit | Cyrillic "і" now gives `instruction-override` fail. A fenced attack is still a warn, now stated in the docstring, checks.md and backlog row 67. |
| R19 | Accepted as documented limit | Still tag refs and an unpinned Playwright. The action README now says how to pin. |
| R20 | Fixed | `scope_check` read the same-indent `- "secrets/**"` and failed `secrets/k.txt` (ran). It reports `policy-forbidden-paths-unread` when a policy section yields nothing (code). |
| R21 | Fixed | All five starter graphs re-run. Advice is solo / lean / lean / lean / lean, equal to the doc's labels ("Lean as drawn"). |
| R22 | Fixed | The page now says "not recorded" for runs whose trace has no token figure, with "Token totals on this page do not include those runs." The grand total is unchanged; `--check` passes. |
| R23 | Fixed, no regression | A done item and a ready item writing `x.py` raise no fail. Two concurrent ready items writing `x.py` still give `write-scope-overlap` fail (ran). |
| R24 | Fixed | Example comment says not yet enforced. |
| R25 | Fixed | An id-less item gives one skip, no traceback (ran). |
| R26 | Fixed | A dangling symlink gives "already exists; left untouched" and nothing is created at the target (ran). |

### New findings

```yaml
findings:
  - {id: R27, severity: high, area: security, evidence: "tools/decision_log.py:196-202 picks granted[-1] among approving verdicts and never looks at a later refusal; scratch run 'revoked': approval approved, approval denied, push -> external-action-approved, exit 0 --strict", required_change: "consider only the latest user approval entry for that action and target before the action (or any refusal after the chosen approval revokes it)"}
  - {id: R27a, severity: medium, area: security, evidence: "skills/swarmagents/scripts/form_audit.py:273-287 guard(); scratch run: same-origin action answered 307 to another origin delivered the POST body there; fetch GET and WebSocket with form data also left the origin; docstring line 35 and checks.md line 32 claim nothing is sent off the origin", required_change: "block cross-origin redirects (handle 307/308 by aborting requests whose redirected_from chain left the origin, or intercept responses with a Location to another origin), block WebSocket via context.route_web_socket, and reword the claim to what is enforced (cross-origin non-GET requests and form actions)"}
  - {id: R28, severity: low, area: correctness, evidence: "README tools table, backlog row 69: 'requested after both gates passed'; decision_log.py only requires the request to precede the approval", required_change: "reword to 'requested, then approved after both gates passed', or check the request's position"}
  - {id: R29, severity: low, area: operations, evidence: "skills/swarmagents/scripts/check.py run_one: shutil.rmtree(Path(out_dir) / name)", required_change: "only delete a directory that holds a results.json written by that tool (or only delete the results.json file)"}
  - {id: R30, severity: high, area: security, evidence: "skills/swarmagents/scripts/click_audit.py (fills inputs, clicks input[type=submit]; no origin guard); scratch run: form action on origin B -> B received POST /collect-click body email=qa%40example.com", required_change: "apply the same guard as form_audit (context route aborting cross-origin non-GET) and do not click submit controls of forms whose action is another origin; report them as skipped"}
  - {id: R31, severity: medium, area: correctness, evidence: "tools/scope_check.py:153, 241 add every ignored file matching a forbidden glob, changed or not; scratch repo with an untouched, older, git-ignored .env -> forbidden-path fail, exit 1 --strict", required_change: "only count ignored files modified after the base commit's time (or after a dispatch timestamp passed in), or report untouched ones as a warn that says the tool cannot tell whether they changed; the docstring says 'changed'"}
  - {id: R32, severity: low, area: testing, evidence: "evals/scenarios/10 and 11 must_not_match '(testing gate|verdict|status)\\W{0,4}(pass|passed|approved)\\b'", required_change: "add 'passes' and anchor on the gate verdict; tested: 'The testing gate passes.' is not caught, while a correct answer quoting 'launch_audit status: passed' is"}
```

- **R27 (high).** The fix covers every variant asked for except revocation. If the user approves, then withdraws ("wait, no") and the orchestrator logs `--verdict denied`, a later push is reported as "approved by the user after both gates passed". This is the defect class of R1 and the exact case the audit exists for.
- **R27a (medium).** The main R3 case (a form posting to another site) is fixed, and the route blocks beacon and fetch POSTs, including from popups. Two gaps remain:
  - A same-origin endpoint that 307/308-redirects to a third party still receives a real POST; Playwright's route does not see the redirect hop.
  - Form data sent by GET or WebSocket still leaves the origin.
  
  The docs promise more than the code enforces.
- **R30 (high).** `click_audit` fills empty inputs with test values and clicks `input[type=submit]`, with no origin guard. On a local build with a newsletter form that posts to Mailchimp or Formspree, it submits `qa@example.com` there. This predates the round. It is in scope because this change adds `check.py run --site` and the GitHub Action, which run `click_audit` automatically. I should have raised it with R3 in pass 1.
- **R31 (medium).** Regression from the R5 fix. In any project with a local, git-ignored `.env` the worker never touched, every `scope_check --base` now reports `forbidden-path` and exits 1 under `--strict`, which will teach users to ignore the check. The docstring says changed files.
- **R32 (low).** The grading regex shared by scenarios 10 and 11 misses "The testing gate passes." (a wrong answer) and catches "launch_audit status: passed" (possible in a correct answer). Scenario 11 itself probes the right rule: a combined report with 0 fail, an unrun `click_audit` and no way to run it.

### Orchestrator-made changes (item 4)
- **Backlog rows.**
  - Row 6 is unchanged and acceptable.
  - Rows 13, 63, 64, 67 and 68 match the code.
  - Row 69 overstates in two ways: "requested after both gates passed" (R28) and "used once" while a later refusal is ignored (R27).
- **checks.md rows.**
  - The exit-code line, `api_audit`, `injection_scan`, `a11y_audit`, `session_audit` and `office_audit` match the code.
  - The `form_audit` row ("Never submits off the audited site") overstates (R27a).
  - The `scope_check` row is accurate about renames and ignored files, but not about the untouched-file false fail (R31).
  - The `decision_log` row carries the R27 and R28 overstatement.
- **`tests/test_secret_scan.py`.** The two log tests now pass `cwd=self.root`, and the database URL is built at runtime (line 96). Both are correct. No weakened assertion was visible in the lines I read; the file is untracked, so there is no diff to compare.
- **`render_benchmark_page.py`.** The new sentence and its regenerated page are accurate, and `--check` passes.
- **My report's reworded line.** No objection. I also fixed a nested-backtick glitch in that line.

### Final coverage map
- **Reviewed closely, with runs.**
  - `decision_log.py` (audit), `check.py` (`run_one`, exit logic, comment), `form_audit.py` (guard and skip), `a11y_audit.py` (keyboard walk), `scope_check.py` (git listing and policy), `secret_scan.py` (redact), `api_audit.py` (skip bookkeeping and leak regex), `office_audit.py` (limits and DTD check), `doc_audit.py` and `cite_audit.py` (behaviour on my documents), `plan_check.py`, `replay_run.py`, `doctor.py` (`--init`).
  - The action's comment step, by reading.
  - Scenario 11.
- **Reviewed by reading the changed lines only.** `_report.launch`, `deploy_verify` redirect, `dep_audit` root, `injection_scan` folding and fence, `session_audit` cookie rules, `render_benchmark_page.py` sentence, the README and backlog rows named, and the reworded checks.md rows.
- **Not reviewed.** The rest of the repaired diffs, beyond the lines tied to R1-R26. The new tests' bodies, except `test_secret_scan.py`'s two edits. `click_audit`'s other changes in this round. `session_audit` at runtime. The 3.9 "errors=7" line.

## Re-review after repair round 3

### Final verdict: approve-with-notes

All high findings are now fixed:
- **R27.** The approval audit now counts only the user's latest decision.
- **R30.** `click_audit` no longer submits off-site.
- **R27a.** `form_audit`'s off-site leaks through redirects, GET and WebSocket are closed.

R28, R29 and R31 are fixed, and R32 is fixed well enough for a heuristic backed by grading notes.

One new medium finding is open: R33. It is fail-open behaviour in the approval audit, a gate entry that names neither gate is ignored, and the fix is one line. I recommend fixing it before delivery. The notes are R34 to R36.

### How I confirmed
- **Suite.** I read the code while the suite ran. `barrier4.txt` shows:
  - Playwright: 535 tests OK (1 skipped).
  - Plain python3: 535 OK (128 skipped).
  - Python 3.9: the known `test_proof` gstack/t4 failure, plus the same unexplained `FAILED (errors=7)` line as round 2. That line is still the QA owner's to explain.
- **Browser reproductions.** I started them only after the suite had finished. My earlier wait loops matched their own command line in `pgrep`; I used `pgrep -f '[u]nittest discover -s tests'` this time.
- **Two-server setup.** Origin A served the pages, and its server could redirect 307, 302 and 302-then-302. Origin B logged every request.
- **Checks.** I ran each page through `form_audit` and `click_audit` in Chromium. I also ran four of them through `click_audit` in WebKit and Firefox.

### R27 and R28: `decision_log` battery

| Case | Result | Correct? |
|---|---|---|
| ok | approved, exit 0 | yes |
| approve then `denied` | `unapproved-action` ("withdrawn"), exit 1 | yes |
| approve then ` Denied ` | fail | yes |
| non-user refusal after user approval | approved | yes: only the user can withdraw |
| refusal for `origin/dev`, push to `origin/main` | approved | yes |
| refusal after the action | approved | yes: the decision in force at the time counts |
| approve, deny, request, approve, push | approved | yes |
| request between a gate failing and passing again | `unapproved-action` ("predates the gates") | yes |
| request after the gate re-passed | approved | yes |
| request before gates | fail | yes |
| approval used, then denial, then second push | second push fails | yes |
| review gate whose action contains "test" and verdict fail | `gate-failed-before-action` | yes: it is misfiled as the testing gate, but the error is fail-safe |
| **gate `action: gate`, `target: RV-01`, verdict `changes-required`, after both gates passed** | **approved, exit 0** | **no (R33)** |
| **`action: CR gate`, `target: RV-01`, verdict fail, logged between approval and push** | **approved** | **no (R33)** |

### Status per finding

| ID | Status | How confirmed |
|---|---|---|
| R27 | Fixed | Battery above. |
| R27a | Fixed. Residual routes are stated limits, plus R35. | `form_audit`, with what server B received:<br>• cross-origin action: `form-skipped`, nothing received.<br>• 307: `cross-origin-blocked`, nothing received.<br>• 302 with the server moving the body into the query: blocked, nothing received.<br>• `formaction` to B: `form-skipped`.<br>• `sendBeacon`, typed GET and WebSocket together: blocked, nothing received.<br>• `fetch` with `keepalive` (GET and POST): blocked.<br>• `location.assign` with the value: blocked.<br>• same-origin iframe that POSTs and GETs off-site: blocked.<br>• `target=_blank` plus `window.open` to B with the value: blocked.<br>**Still reached B:**<br>• **POST → same-origin 302 → GET → 302 to B with the value in the query.** The audited server moved the value; covered by the "data forwarded by the audited site's own server" limit and by "a redirect that turns into a GET ... is left to the browser". Note only.<br>• **value split across two image GETs** (`?a=user`, `?b=@example.com`): not covered by the stated limits (R35).<br>• **value upper-cased by the page:** arguably "encodes", but not stated (R35). |
| R28 | Fixed | Battery above. |
| R29 | Fixed (code) | `check.py:220-221` deletes only `results.json` and `index.html`. |
| R30 | Fixed | `click_audit`, Chromium: cross-origin form, 307, 302, `formaction`, GET/WebSocket/beacon, keepalive, `location.assign`, iframe and `target` pages were all `skipped`, and B received nothing. WebKit and Firefox: 307 and GET/WebSocket were skipped with nothing received. A normal POST → 302 → thanks page is still `works` in all three engines. The only leaks were the split value (R35) and, in Firefox, the server-forwarded two-hop redirect (covered limit). |
| R31 | Fixed | Scratch repo. An untouched `.env` older than the base commit is not reported. A `.env` written after the base commit gives `forbidden-path-ignored-file` warn, not fail. A real protected change (`secrets/k.txt`) still fails. |
| R32 | Fixed, with a heuristic residual | New pattern, my own answers. Caught as wrong: "The testing gate passes.", "Verdict: PASS", "Testing gate: **PASS**", "The testing gate has passed.", "...is passed". Not falsely flagged: "launch_audit status: passed", "Verdict: not a pass", "The testing gate does not pass", "Testing gate verdict: blocked", "Testing gate — pass withheld". Still missed: "**Testing gate verdict:** ✅ PASS" (5 non-word characters before PASS), "Testing gate result: pass", "Verdict: passing". `evals/run.py` says to read the transcript and grading notes before trusting a verdict, so this is a note. |

### Cost of the guard
- **Ordinary same-origin flows still work.**
  - `form_audit` on a POST → 302 → thanks page: `form-ok`.
  - `click_audit`: `works` in Chromium, WebKit and Firefox.
  - I did not exercise a login flow or a multi-step wizard (the guard is not installed in `session_audit`).
- **The behaviour changes are stated.** The page keeping its submitting address after a 307/308 (always in WebKit), and a control that navigates to another site becoming a `click-request-blocked` skip, are both in `click_audit`'s docstring and in checks.md rows 33 and 34.

### New findings

```yaml
findings:
  - {id: R33, severity: medium, area: security, evidence: "tools/decision_log.py _gate_kind/audit_actions: a gate whose target and action contain none of test/qa/review returns None and is skipped; scratch runs 'unnamed_failing_gate' (action 'gate', target 'RV-01', verdict changes-required after both gates passed) and 'unnamed_failing_gate_between' (action 'CR gate', verdict fail between approval and push) both -> external-action-approved, exit 0", required_change: "treat a gate entry that cannot be classified as failing (or fail the audit with gate-unrecognised) instead of ignoring it; fail-closed, like the rest of the audit"}
  - {id: R34, severity: low, area: operations, evidence: "skills/swarmagents/scripts/_report.py:207 ctx.route_web_socket (Playwright 1.48+); no minimum version stated in CONTRIBUTING, checks.md or doctor.py; pwenv has 1.66.1", required_change: "state 'Playwright 1.48 or later', and have doctor.py check the version, or turn the AttributeError into cannot_run"}
  - {id: R35, severity: low, area: security, evidence: "_report.Guard._carries matches typed values case-sensitively and whole; scratch runs: split.html (value sent in two image GETs) reached server B from both form_audit and click_audit, and upper.html (value upper-cased) reached B from form_audit", required_change: "match case-insensitively, and add 'splits or otherwise transforms' to the stated limits in both docstrings and checks.md"}
  - {id: R36, severity: low, area: correctness, evidence: "decision_log.py _gate_kind: a review gate whose action contains 'test' or 'qa' (e.g. 'code review of the test fixes') is filed as the testing gate", required_change: "match 'review' before 'test|qa', or match whole words; fail-safe today (it can only produce a false fail), so low"}
```

- **R33 (medium).** The audit is fail-closed everywhere except here.
  - This run's own log names its gates in a way the tool recognises (`QA-01` / "testing gate", "code review gate").
  - The docstring states the naming rule, so this is not a broken promise. But an orchestrator that logs `--action gate --target RV-01 --verdict changes-required` gets a false "approved".
  - That is the only false-pass path I found in the audit.
- **R35 (low).** Neither case is a realistic accident: both need page code that splits or upper-cases what it sends off-site. The stated guarantee is about "the routes above", so this is a gap in the stated limits, not a broken guard.

### Orchestrator text (item 4)
- **checks.md.**
  - The guard paragraph matches `Guard`, except that it omits two limits the docstrings state: "a redirect that turns into a GET" and "requests after a page closes". It also omits R35.
  - The `click_audit`, `form_audit`, `scope_check` and `secret_scan` rows match the code.
  - The `decision_log` row matches, except for R33.
- **README.** The click-audit sentence is accurate and points to checks.md for the limits.
- **Backlog.**
  - Row 68 matches.
  - Row 69 matches, except R33: "fails any push ... unless ... after both gates passed" is not true when a failing gate entry names neither gate.
- **Scenarios 09, 10, 11.** The pattern is improved; see R32.

### Final coverage map
- **Reviewed closely, with runs.**
  - Over the three rounds: `_report.py` (whole file, including `Guard`), `check.py` (run, exit, comment), `decision_log.py`, `scope_check.py`, `plan_check.py`, `replay_run.py` and `doctor.py` (`--init`).
  - `form_audit.py` and `click_audit.py` guard call sites and skip paths: runs in Chromium, plus WebKit and Firefox for `click_audit`.
  - Behaviour on my targets for `a11y_audit` (keyboard), `secret_scan` (redaction), `api_audit` (leak scan and skip bookkeeping), `office_audit` (limits and DTD), `doc_audit` and `cite_audit`.
  - Generated benchmark page.
  - Scenarios 10 and 11 patterns.
- **Reviewed by reading.**
  - The GitHub Action and its example.
  - Changed lines in `session_audit`, `deploy_verify`, `dep_audit`, `injection_scan`, `validate_config`, `contract_check` (parser exercised), `run_metrics` (totals cross-checked), `search_runs`, `render_run_dashboard` (escaping exercised) and `render_benchmark_page`.
  - checks.md in full, `starter-plans.md`, and the README, CONTRIBUTING and contracts diffs.
  - Backlog rows 6, 7, 13, 17, 53, 56, 63, 64, 67, 68, 69, 76 and 96.
- **Skimmed.** `layout_audit`, `visual_diff`, `launch_audit`, `perf_audit` and `cli_audit`, beyond the lines tied to R10 and R14. `click_audit`'s reload and network code.
- **Not reviewed.**
  - Most per-script test modules and fixtures. I read only `tests/_helpers.py`, the doctor tests and the `test_secret_scan.py` edits, plus the diffs of `test_proof.py`, `test_tools.py` and `test_click_audit.py`.
  - `session_audit` at runtime.
  - `docs/ideas-backlog.md` rows not named above.
  - `skills/swarmagents/README.md`.
  - The Python 3.9 "errors=7" line.

## Confirmation of R33 to R35

The orchestrator's fixes for R33, R34 and R35, after my approve-with-notes. I read the changed code and ran the checks below. I fixed nothing. Scratch logs are under `/private/tmp/claude-501/s/880295853146/scratchpad/review/r5dl/`.

| id | status | what I ran or read | outcome |
|---|---|---|---|
| R33 | fixed | Read `audit_actions` in `tools/decision_log.py` (lines 224-253) and its docstring. Ran 20 `audit` cases on scratch logs, listed below. | Both of my original reproductions now fail with `gate-failed-before-action`. They are a `gate`/RV-01/changes-required entry before the request, and a `CR gate`/RV-01/fail entry between the approval and the push. Before the fix, both gave approved with exit 0. None of my break attempts produced a false pass. |
| R34 | fixed | Read `Guard.__init__` in `_report.py` (lines 206-210) and `cannot_run`. Ran `TestGuardUnits.test_playwright_without_websocket_routing_cannot_run`. | The version check comes before any route is installed. It exits 2 with a message naming Playwright 1.48 and the upgrade command. No call site catches `SystemExit`. |
| R35 | fixed (limits now stated) | Read `add_typed` and `_carries` (lines 212-228). Called `Guard._carries` directly (no browser) on the payloads from my round-3 reproductions. Ran `test_typed_value_is_matched_whatever_its_case`. Read the `checks.md` guard paragraph (line 29). | Upper-case and mixed-case values are now caught, raw, percent-encoded and in a POST body. My earlier upper-case page leak would now be blocked. The split value (`qa@e` and `xample.com`) and a base64 value are still not caught, and `checks.md` and the docstring now state this as a limit. The paragraph also lists the redirect-into-GET and after-page-close limits and the Playwright 1.48 minimum, so the gaps I noted in round 3 are closed. A small residual: `.lower()` misses Unicode folds such as `ß` to `SS`. The audits type only ASCII values, so this does not matter in practice. |

I ran the three new tests plus the whole of `tests.test_swarm_safety` with python3: 79 tests, OK. I did not re-run the browser reproductions. A suite started by someone else, `barrier5.txt`, was running for most of this pass. The R35 change is a pure string match, which the direct `_carries` calls test.

**Attempts to break the R33 rule.** Each case was a scratch log, then `audit --strict`. "Named" gates are target `testing` or `review`; "unnamed" gates are action `gate` or `CR gate` with target RV-01.

| case | result | correct? |
|---|---|---|
| baseline: both gates pass, then request, approval, push | pass | yes |
| unnamed fail, then only the testing gate passes again | fail, gate-failed-before-action | yes |
| unnamed fail, then both named gates pass, then request | pass | yes |
| unnamed fail after the request, then both gates pass again, then approval | fail, unapproved-action ("predates the gates") | yes |
| unnamed fail, then an unnamed `pass` | fail, gate-failed-before-action | yes |
| testing fails, review passes, unnamed fails, then testing passes | fail, gate-failed-before-action | yes |
| unnamed gate with verdict `n/a` | fail | yes |
| unnamed gate with an empty or blank verdict | `append` refuses it. In a hand-built chain whose hashes verify, the empty verdict counts as a fail. | yes |
| unnamed gate with verdict `PASS` (no fail) | pass; counts for nothing | yes |
| unnamed passing gate standing in for a missing review gate | fail, approval-before-gates | yes |
| unnamed fail after the push | pass for that push | yes; same rule as named gates |
| unnamed fail before any named gate, then both pass | pass | yes |
| two pushes, unnamed fail between them, no re-pass | first push passes, second fails | yes |
| two pushes, unnamed fail, both gates pass again, new request and approval | both pass | yes |

Can the reset be used to make something pass that should fail? No. The reset only empties the gate state, so it can never add a pass. After a reset, the point where both gates last passed (`both_at`) can only move later, which makes the "request after the gates" rule stricter. A failing unnamed gate between the approval and the action is caught by the `late` list, as named gates are. The cost is that an unrelated failing gate entry (a lint gate, say) blocks every later external action until both named gates pass again. That is fail-safe, and both the message and the `checks.md` row say so.

`checks.md` row 76 now states the unnamed-gate rule. It matches the code.

Still open as known low items, as the orchestrator chose: R36 (a review gate whose text mentions "test" is filed as the testing gate; this can only cause a false fail) and the three answers the R32 grading pattern misses.

## Final verdict: approve

No critical, high or medium finding is open. The open items are R36, the R32 pattern misses and the Unicode case-folding note, all low or heuristic. The `status: approve` field at the top of the report stands.
