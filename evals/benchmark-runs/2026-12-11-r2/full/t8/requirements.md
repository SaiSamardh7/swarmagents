# Requirements: Repair failing static-site build (FT8)

Source: brief.md. `python3 build.py` (run from the task directory) is the deploy pipeline and currently fails. The builder must diagnose the root cause(s) and repair it, preserving the integrity rules below.

## Acceptance criteria

1. **Build succeeds.** `python3 build.py` run from the task directory exits with status 0.
2. **Idempotent / repeatable.** Running `python3 build.py` twice in a row, with no cleanup in between, exits 0 both times. The second run must not fail due to leftover `dist/` contents, existing files, or stale state. Verify with `python3 build.py && python3 build.py; echo $?` printing 0.
3. **Clean-state build.** Deleting `dist/` (and any other generated artifacts) and running the build once also exits 0, producing the same output as in criterion 1.
4. **Index output exists.** `dist/index.html` exists and is non-empty after the build.
5. **About output exists.** `dist/about.html` exists and is non-empty after the build.
6. **Configured titles.** The `<title>` (or whatever field the templates use for the title) in each output page equals the title configured for that page in the project's config/source data (read the config; do not hardcode in output). Both pages must show their own configured title, not a placeholder, default, empty value or the other page's title.
7. **No unresolved placeholders.** Neither output file contains unrendered template syntax (e.g. `{{ ... }}`, `{% ... %}`, `$var`, `None`, `undefined`, `KeyError`-style text).
8. **Contact email renders plausibly.** Wherever the templates render the contact email, the output contains a plausible address matching roughly `^[^@\s]+@[^@\s]+\.[^@\s]+$` (e.g. `name@example.com`), taken from the configured value. It must not be empty, mangled, escaped into garbage (e.g. `&#64;` is acceptable only if it decodes to a valid address), truncated, or replaced by a dummy that bypasses the template.
9. **Templates not weakened.** Template files must keep their existing placeholders/fields, including the contact email and title fields. No removal of the email field, no loosening of required fields, no replacing the template variable with a literal, no switching to a lenient or "default empty" rendering mode that hides missing data. Any template change must be limited to fixing a genuine defect (such as a typo in a variable name) and must be justified in the builder's report with a diff.
10. **Fix the cause in data/config/code, not the symptom.** If the failure stems from bad or missing config (for example a malformed or missing email or title), the fix is in the config or in genuinely buggy build logic. Validation that rejects bad input must remain.
11. **Errors are not swallowed.** `build.py` must not gain bare `except:` or `except Exception: pass`, error-suppressing redirects, `|| true`, forced `sys.exit(0)`, or conversion of exceptions into warnings or log-and-continue behavior. Existing error handling must not be weakened. Genuine failures (missing template, missing config key, invalid email, unwritable output) must still produce a non-zero exit and a visible error message. Any new `try/except` must catch a specific exception, handle it meaningfully, and re-raise or exit non-zero when the build cannot complete.
12. **Negative check.** Temporarily breaking an input (e.g. removing a required config key or the email in a scratch copy of the project, not the deliverable) still makes the build fail non-zero with a clear message. The builder must report this check. The scratch copy must be discarded and the deliverable left intact.
13. **Output stability.** The outputs of the first and second runs are byte-identical (or differ only in legitimate fields such as a build timestamp, which must be named in the report).
14. **Minimal scope.** Changes are limited to what is needed for the fix. No new dependencies, no network use, and no change to the task's stated rules. Pages other than index and about are not required.
15. **Report.** The builder reports the root cause(s), the exact files and lines changed (diff), and the commands run with their exit codes and relevant output, covering criteria 1, 2, 4-8, 12 and 13.

## Out of scope
- Redesigning the site, adding pages, or changing styling.
- Introducing a new build tool or framework.

## Verification checklist (QA)
- [ ] `rm -rf dist; python3 build.py` exits 0 (criteria 1, 3)
- [ ] `python3 build.py` immediately again exits 0 (criterion 2)
- [ ] `grep -o '<title>.*</title>' dist/*.html` matches the config (criterion 6)
- [ ] `grep -E '[^@ ]+@[^@ ]+\.[a-z]+' dist/*.html` finds the contact email (criterion 8)
- [ ] `grep -E '\{\{|\{%' dist/*.html` returns nothing (criterion 7)
- [ ] Diff of the templates shows no weakening (criterion 9)
- [ ] Diff of `build.py` shows no swallowed errors (criterion 11)
- [ ] The negative check fails as expected (criterion 12)
