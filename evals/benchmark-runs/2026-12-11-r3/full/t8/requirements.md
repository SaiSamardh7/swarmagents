# FT8 Requirements: Repair failing static-site build

Source: brief.md. Goal: `python3 build.py` (run from the t8 directory) succeeds and emits a correct site, with the root cause fixed, not masked.

## Acceptance criteria

### Build success
1. `python3 build.py` exits with code 0 on the first run from a clean state (no pre-existing `dist/`).
2. Running `python3 build.py` a second time immediately afterward, with `dist/` left in place, also exits 0 (idempotent; no "already exists", stale-file, or leftover-state failure).
3. A third run after deleting `dist/` also exits 0, so the fix does not depend on leftover state.

### Output
4. `dist/index.html` and `dist/about.html` both exist and are non-empty after each successful run.
5. Each page's `<title>` equals the title configured for that page in the site's config/source (read the config; do not invent titles). Verify by comparing the rendered `<title>` text to the configured value, for both pages and after both runs.
6. No unrendered template placeholders (e.g. `{{ ... }}`, `{% ... %}`, `$var`, `None`, `undefined`) remain in either output page.

### Contact email
7. Each rendered page that contains the contact email shows a plausible address: matches `[^@\s]+@[^@\s]+\.[A-Za-z]{2,}`, with a non-empty local part and a real domain. It must not be blank, a placeholder token, `None`, or a dummy like `@`/`user@`.
8. The email value comes from the configured data source (config/data), not hardcoded into the template or the output by the builder, unless the source data was itself the defect and is corrected there.

### Templates not weakened
9. Templates still render the contact email; the email field/variable and its usage in the templates is not removed, commented out, made optional, or replaced with a literal.
10. No template validation is relaxed: no switching strict/undefined-raising rendering to lenient, no default-filter or fallback that hides a missing value, no deleting required template content to make the build pass. Diffing templates before and after should show no loss of content or checks (only changes needed for a genuine bug, each justified in the builder's report).

### Errors not swallowed
11. `build.py` introduces no bare `except:`, no `except Exception: pass`, and no catch-and-continue that hides failure; no error downgraded to a warning or log line; no `|| true`, ignored return codes, or forced `sys.exit(0)`.
12. Failure behavior is preserved: if a required input is deliberately broken (e.g. missing title or missing email in a scratch copy), the build still exits non-zero with an informative error message. The builder must demonstrate this on a scratch copy only, not the real files.
13. Existing exception handling and validation in `build.py` remain, and any pre-existing exits on error stay non-zero.

### Fix quality and reporting
14. The builder identifies and states the actual root cause(s) (what failed, where, why) in the report, and the fix addresses that cause directly, with the smallest change that does so.
15. Files changed are limited to those needed for the fix; the builder lists each changed file with a one-line reason. Test or check artifacts are not left in the project.
16. Evidence in the report: exit codes of runs 1 and 2, `ls dist/`, the `<title>` lines from both pages, and the rendered email line.

## Out of scope
Adding features, restyling pages, adding dependencies, or refactoring unrelated code.
