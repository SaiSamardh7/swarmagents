# Worker result: WEB-07 (done)

- Files: `skills/swarmagents/scripts/form_audit.py` (442 lines), `tests/test_form_audit.py`, `tests/fixtures/form-audit/`.
- Rules (all idea 6): form-crash, html-injection, valid-submission-fails (fail); no-validation-feedback, invalid-email-accepted, long-input-breaks-layout, whitespace-accepted, error-not-associated (warn); form-skipped, attempt-not-run (skip).
- Orchestrator verification: `pwenv/bin/python -m unittest tests.test_form_audit` -> 10 tests OK; run by hand on `defects.html` -> 4 fail, 6 warn, 1 skip, each planted form reported under the intended check id.
- Gaps the builder reported: success and error are judged from visible text, so unusual error wording can mislead; a form that saves silently is flagged as valid-submission-fails; multi-step flows, uploads, CAPTCHAs and custom widgets are not covered; slow (a fresh browser context per attempt).
