# Check scripts

The scripts in `scripts/` give the Testing Gate evidence that does not depend on anyone's say-so. Each one inspects a real artifact (a running page, a document, an API, a database, a repository) and reports what it found. The QA owner picks the checks that match the product's surfaces, runs them against the integrated candidate, and attaches the reports to the Verification Report.

These are screens, not proofs. A clean report means the check found none of the defects it knows how to look for. Each script's docstring lists what it does not cover, and the gate still needs the acceptance-criteria tests.

## One command

```bash
python3 scripts/check.py list
python3 scripts/check.py run --site http://localhost:3000 --docs report.md --project . --strict -o <run-dir>/checks
```

`check.py run` starts every check the given targets make possible, writes each check's report under `<out>/<check>/`, and writes one combined `results.json` and `index.html`. Checks that need arguments nobody supplied are listed as not configured, never silently left out. A JSON `--config` file supplies those arguments. `policy.required_checks` in `.swarmagents.yml` names checks that must run before the gate can pass.

## The whole project in a sandbox

`sandbox.py` copies the project to a throwaway directory, installs, builds, tests and starts it there, then runs journeys, a burst of requests, a restart, and `check.py` against the running copy. It needs `--scale`, which the user chooses each time. [sandbox-testing.md](sandbox-testing.md) covers the question to ask, how QA agents split the work, and the limits of the isolation. It is not in `check.py list`, because it runs `check.py` itself.

## What every check shares

- **Results.** `results.json` in the `swarmagents-check/1` shape: `tool`, `target`, `seconds`, a `summary` of `pass`, `warn`, `fail` and `skip` counts, and `findings`, each with a `check` id, a `status`, a plain-language `message`, a `location`, and optional `evidence` and screenshot. An `index.html` report sits beside it.
- **Statuses.** `fail` is a defect the check is sure of. `warn` is a heuristic finding a person should look at. `skip` means the check could not judge something and says why; it is never a silent pass.
- **Exit codes.** 0 when the check ran. 1 with `--strict` when any finding failed. 2 when the check could not run at all: a missing browser, an unreadable target, or, for the page checks, a start page that cannot be opened (nothing was looked at, so nothing was judged). `deploy_verify.py` and `cli_audit.py` are the exceptions: their job is to judge whether the site answers or the program starts, so a site that is down or a program that fails to start is a `fail` finding.
- **Strict mode follows `fail` only.** Several checks report mostly warnings (`perf_audit` timing and structure rules, `launch_audit` metadata rules), so `--strict` can exit 0 on a page with real problems. Read the warnings.
- **Flags.** `-o/--out DIR`, `--strict`, `--quiet`.
- **Dependencies.** Standard-library Python 3.9 or later. The browser checks also need Playwright: `pip install playwright && python3 -m playwright install chromium`.

## Pages and sites

Point these at a URL, a built directory or an HTML file. `click_audit.py` and `form_audit.py` really click and submit, delete buttons included, so use them on a local or staging build only.

Both install the same guard on every browser context they open. It refuses, and records by host only: a request to another site that is not a GET or HEAD; a request to another site whose URL or body carries a value the check typed (6 characters or more); a WebSocket to another site; a top-level navigation to another site after the first page load; and a request to the audited site whose redirect chain leads to another site. Ordinary GETs for images, fonts, scripts and styles on other sites still load. A form whose target is another site is skipped, not submitted. This is a browser-side guard, not a proof that nothing leaves: it cannot see what the audited site's own server forwards (including a redirect that the server turns into a GET with the data in the address), a service worker's requests, requests made after the check has closed the page, a typed value the page changes before sending (hashed, encoded, split across requests), or values shorter than 6 characters. It needs Playwright 1.48 or later.

| Script | What it catches |
|---|---|
| `click_audit.py` | Every button, link, tab, checkbox and select is clicked, including controls a click reveals. Each is reported as works, dead, error, broken, junk or blocked. Scans pages for leftover placeholder text, failed values such as `undefined`, template syntax and broken images. `--browser chromium,webkit,firefox` repeats the audit per engine. `--check-reload` flags a saved change that is gone after a reload. `--network offline` flags a failed request that showed the user nothing, and `--network slow` warns when a click gives no feedback within 500 ms. A submit control of a form that posts to another site is skipped (`click-offsite-form`), and a click whose request the guard blocked is reported as `click-request-blocked` (skip), so a button that only navigates to another site is not judged. |
| `form_audit.py` | Submits each form with empty fields, bad emails, 5,000-character text, emoji, spaces only, HTML payloads and out-of-range numbers, with one valid submission as the baseline. Fails forms that crash, render injected HTML or reject valid input. Warns on missing validation feedback. A form with no required fields gets the all-empty submission only: no per-field empty attempts, and no missing-feedback warning, since nothing says a value was needed. A form that posts to another site is skipped (`form-skipped`), and a form whose submission the guard blocked is reported as `cross-origin-blocked` (skip), not judged. |
| `a11y_audit.py` | Presses Tab through the page to find unreachable controls, keyboard traps and invisible focus. Flags missing alt text, unnamed controls, unlabeled fields, a missing `lang`, heading and landmark mistakes, and text below WCAG AA contrast. Reports `skip` over gradient or image backgrounds instead of guessing. Contents of iframes are not audited (reported as a skip). |
| `layout_audit.py` | Opens each page at phone, tablet and desktop sizes with a screenshot of each. Flags sideways scrolling, clipped, off-screen or overlapping text, small tap targets, fonts that fail to load or fall back, and images that are oversized, heavy, in an old format or missing dimensions. |
| `visual_diff.py` | `snapshot` saves full-page screenshots as a baseline. `compare` re-captures and flags pages that changed, changed size, vanished or are new, with a highlighted diff image. `--ignore` masks live regions such as clocks. The limit is a share of all the page's pixels (0.1% by default), so a small live element can stay under it on a large page: mask it, pass `--freeze-time`, or lower `--threshold`. |
| `launch_audit.py` | Pre-launch review: a missing or bare 404 page, missing description, favicon and social-preview tags, inconsistent product naming, localhost links and debug leftovers, source maps and exposed paths such as `.env` or `.git`, and a go-live checklist. On a directory or file target the audit serves the files itself, so its 404 and directory-listing findings describe that built-in server; give it a URL to judge your real server. |
| `perf_audit.py` | Measures transferred page, script, style, image and font weight against budgets, plus request count, missing compression and cache headers, render-blocking scripts and unused preloads. Reloads under CPU slowdown and reports median paint times, blocking time, layout shift and long tasks. These are lab numbers on this machine, not field data. Chromium only. |
| `session_audit.py` | Cookie flags and tokens in web storage. With a login script: a protected page that opens without login, a session lost on reload, a logout that keeps the session, and private content shown by the Back button. Loads the page under several time zones and locales to find invalid dates, raw timestamps and times that ignore the viewer's zone. Anti-forgery cookies such as `csrftoken` are not treated as session cookies. |

## Documents and research

| Script | What it catches |
|---|---|
| `cite_audit.py` | Fetches each cited source once and reports dead, refused or soft-404 links, undefined or unused references, and quotes or figures the cited source does not contain. Flags statistics and "studies show" claims with no citation. `--offline` runs the structural rules only. It compares quotes and figures, not paraphrases. Written for reports: on a README with HTML banners and result tables it produces noisy warnings. |
| `doc_audit.py` | Broken table-of-contents entries, anchors and section, figure and table references. Tables whose totals do not add up. Figures that contradict each other. Mixed date formats, currency notations, units and abbreviation definitions. Expects a table of contents that lists every heading at the levels it covers. |
| `office_audit.py` | Spreadsheets (`.xlsx`): formula errors, typed-in totals, totals that do not match their column, a formula that breaks its column's pattern, and cached values that differ from a recalculation. Slides (`.pptx`) against a source document: figures that appear nowhere in the source. Reads both formats with the standard library. Refuses files over its size limits (2,000 parts, 50 MB per part, 200 MB in total) or with XML entity declarations, as `file-unreadable`. |

## APIs, command-line tools and data

| Script | What it catches |
|---|---|
| `api_audit.py` | Calls a running API from its OpenAPI 3 JSON spec. Checks status codes, content types and response schemas, sends deliberately invalid requests, probes authentication, webhook signatures and rate limits, and finds frontend calls the spec does not define. Sends only GET and HEAD operations from the spec unless `--allow-writes` is given; the one exception is `--webhook-path`, which POSTs test deliveries to the path you name. Operations it could not exercise are reported as skipped, never as passing. Response bodies are read up to 1 MB. Credentials come from an environment variable and never appear in output. |
| `cli_audit.py` | Runs a command-line program with `--help`, invalid flags and no arguments. Flags missing help, accepted bad flags, raw stack traces, errors on stdout, hangs and odd exit codes. Follows subcommands. `--cases` checks your own expectations. Put its options before `--` and the program after. |
| `db_audit.py` | SQLite only. Integrity and foreign-key violations, duplicate and missing keys, required values that are empty. Applies migrations, rolls them back and re-applies them on a temporary copy. Rehearses a backup and restore and compares an existing backup with the live data. Never modifies the database it is given. |
| `deploy_verify.py` | After a deploy: smoke-tests paths for error pages, empty pages, redirect loops and slow responses, checks the health endpoint, and confirms the live version matches the approved commit. Sends only GET requests. An unreadable version is a warning, never a pass. |

## Security

| Script | What it catches |
|---|---|
| `secret_scan.py` | Provider keys and tokens, private keys, database URLs with a password, and generic keys or passwords whose value looks random, in source, in built output (`--built`) and in logs (`--logs`). A short or dictionary-word password in code is not flagged. Evidence shows at most a quarter of a value (never more than four characters) and its length, and nothing but the length for a value under 8 characters. |
| `dep_audit.py` | Dependencies with no version at all, version ranges with no lockfile to pin them, a missing lockfile, and known vulnerabilities when `pip-audit` or `npm` is installed. It reports `skip` when neither tool is available instead of claiming the dependencies are safe. |

## Run tools

These live in the repository's `tools/` directory, beside the run-report and dashboard helpers. They inspect a run, not a product.

| Tool | Use |
|---|---|
| `plan_check.py` | Before dispatch: write-scope overlaps, unknown or circular dependencies, wave order, missing or broad write scopes, the execution mode the work graph implies, and a labeled token estimate. |
| `scope_check.py` | After a worker returns: files changed outside its `writes`, protected paths (including a protected file renamed away), and files no item owns. A git-ignored file that matches a protected pattern, such as `.env`, is a warning only, because git cannot show whether the worker changed it. Reads `policy.forbidden_paths`, and says so when a `policy:` section yields no paths. It compares against git, so a file changed and changed back is not seen. |
| `contract_check.py` | Validates work items, wave manifests and worker results against `contracts.md`, and catches contract-version drift between items. |
| `injection_scan.py` | Screens text bound for a worker (issues, fetched pages, documents) for instruction overrides, hidden text, encoded payloads and exfiltration requests. A heuristic: it cannot prove text is safe. Attack text inside a code fence is a warning only, so `--strict` does not fail on it, and only a listed set of look-alike letters is folded before matching. |
| `decision_log.py` | Keeps a hash-chained `decisions.jsonl` for a run. `verify` detects an edited, removed or reordered entry, but not a rewrite of the whole log. `audit` fails a push, pull request, merge or deploy unless the log holds, after both gates passed, a request and then an approving verdict from the user for that same action and target, each approval used once. Only the user's latest decision counts, so an approval followed by a refusal is withdrawn. A failing gate entry that names neither gate clears both gates until each passes again. It audits what the orchestrator wrote down, so it proves the record is consistent, not that the record is true. |
| `replay_run.py` | Prints a run's timeline and its exact resume plan: what is verified and must not be redone, what is invalid or stalled, and what a resumed run dispatches next. |
| `search_runs.py` | Searches saved runs by text, item or status. |
| `run_metrics.py` | Aggregates benchmark traces by campaign, arm, task and model. Prints "not recorded" for anything the traces do not hold. |
| `doctor.py` | Checks Python, git, the skill install, the config, Playwright and every check script, with the fix command for each problem. `--init` writes a starter `.swarmagents.yml`. |
