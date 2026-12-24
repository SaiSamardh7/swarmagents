# Builder brief (run-01) — read fully before writing anything

You are one builder on a multi-agent run. Repo: `/Users/saisamardhsreeramoju/Desktop/repos/swarmagents`, branch `swarm/backlog` (already checked out). Other builders are editing other files in this same checkout right now.

## Hard rules
- Write ONLY the files in the write scope your task names. Never edit any other existing file: not README, SKILL.md, docs/, CI, `_report.py`, `tests/_helpers.py`, `tests/test_tools.py`, or another script. If a shared file needs a change, say so in your result and leave it.
- No git command that changes state (no add, commit, checkout, stash, reset, push). Read-only git is fine.
- Standard library only, Python >= 3.9. Browser checks may use Playwright, obtained only through `_report.require_playwright()`. No pip installs, no new dependencies, no vendored third-party code.
- Tests never touch the network: serve fixtures from a local `http.server` or temp files.
- Run only your own test module, never the whole suite (other builders' half-written tests are in it).
- Never commit a secret-shaped literal (it trips push protection): build fake secrets at runtime by string concatenation.

## Contract to read first
- `skills/swarmagents/scripts/_report.py`: check-results v1. A check script does `rep = Report(tool, target, quiet=args.quiet)`, calls `rep.add(check, status, message, location, evidence, idea=N, shot=...)`, and ends with `sys.exit(rep.finish(args.out, args.strict))`. Use `base_args()` for the shared flags and `cannot_run()` (exit 2) when the check cannot run. Browser checks use `require_playwright()`, `launch()`, `serve_path()`, `screenshot()`.
- `tests/_helpers.py`: `run_check(script, *args)` -> (proc, results, out), `by_check(results, status)`, `HAVE_BROWSER`, `browser_available(name)`, `FIXTURES`, `SCRIPTS`, `TOOLS`.
- Scripts under `skills/swarmagents/scripts/` import the contract with `sys.path.insert(0, str(Path(__file__).resolve().parent)); import _report`. Tools under `tools/` use `sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "skills" / "swarmagents" / "scripts"))`.
- Style reference: `skills/swarmagents/scripts/click_audit.py` (docstring with usage block, argparse), `tests/test_click_audit.py`, and `tests/fixtures/click-audit-site/` (planted defects with expected verdicts, plus look-alikes that must stay clean).

## Work graph format (for tools that read `.swarmagents/runs/<id>/workgraph.yml`)
One inline map per item under `items:`, for example:
`  - {id: WEB-01, title: click audit browsers, status: ready, wave: 1, depends_on: [W0-01], writes: [skills/swarmagents/scripts/click_audit.py, tests/test_click_audit.py]}`
Keys: `id`, `title`, `status` (ready|active|blocked|review|done), `wave`, `depends_on` (list of ids), `writes` (list of paths or globs), optional `artifact`, `sha256`, `acceptance`, `owner`, `rationale`. There is no YAML library in the standard library: parse this subset yourself.

## Quality bar (your acceptance criteria)
- AC-1 Every rule has a planted-defect fixture that the rule catches AND a look-alike that must stay clean. Both are asserted in your test module.
- AC-2 Emit check-results v1. Exit 0 normally, 1 under `--strict` with any `fail`, 2 through `cannot_run()`.
- Use `fail` only when the defect is certain. Use `warn` when a false alarm is plausible. A check that could not be evaluated is `skip` with the reason, never a silent pass.
- Every finding carries `idea=<backlog number>` and a stable kebab-case `check` id. Messages are plain sentences a non-expert can act on.
- Module docstring: what it checks, what it does NOT cover, usage examples. `--help` works.
- Aim for under ~500 lines per script. Clear names, no dead code, no speculative options.
- Browser tests are skipped with `@unittest.skipUnless(HAVE_BROWSER, ...)`.

## Verify before you report
- Python with Playwright: `/private/tmp/claude-501/s/880295853146/scratchpad/pwenv/bin/python` (plain `python3` has no Playwright). Stdlib-only modules must also pass under plain `python3`.
- Run `<python> -m unittest tests.<your_module> -v`, and run your script by hand on your fixture and read its output.

## What to return (Worker Result; concise, no pasted source)
1. Files written.
2. Rules implemented, one line each: `check-id | idea # | fail or warn | what it catches`.
3. Verification: the commands you ran and the real tail of their output.
4. Known gaps, heuristics that can misfire, and anything you could not verify. State them plainly; an honest gap is worth more than a hidden one.
5. A 2-4 sentence blurb for the README.
