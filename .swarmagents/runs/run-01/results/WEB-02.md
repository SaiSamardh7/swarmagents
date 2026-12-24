# Worker result: WEB-02 (done)

- Files: `skills/swarmagents/scripts/a11y_audit.py`, `tests/test_a11y_audit.py`, `tests/fixtures/a11y-audit/`.
- Rules: keyboard-unreachable, not-keyboard-operable, keyboard-trap (7, fail); focus-not-visible, positive-tabindex (7, warn); image-no-alt, control-no-name, input-no-label, missing-lang (8, fail); heading-skip, no-h1, multiple-h1, no-main-landmark, duplicate-id (8, warn); low-contrast (9, fail; skip on gradient/image/opacity backgrounds).
- Orchestrator verification: `pwenv/bin/python -m unittest tests.test_a11y_audit` -> 8 tests OK.
- Gaps the builder reported: no shadow DOM or iframes; key handlers on role+tabindex elements cannot be inspected; focus-not-visible ignores position/transform changes (a skip link that only moves would warn); contrast ignores placeholders, SVG, canvas and pseudo-element text; keyboard-trap relies on Chromium's Tab wrap behaviour.
