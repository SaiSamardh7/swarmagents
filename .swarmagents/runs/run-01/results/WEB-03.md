# Worker result: WEB-03 (done)

- Files: `skills/swarmagents/scripts/layout_audit.py` (456 lines), `tests/test_layout_audit.py`, `tests/fixtures/layout-audit/{defects,clean}/`.
- Rules: horizontal-overflow, content-offscreen (1, fail); text-clipped, elements-overlap, tap-target-small (1, warn); font-failed (12, fail); font-fallback (12, warn); image-oversized, image-legacy-format, image-no-dimensions (73, warn); image-heavy (73, warn above 300 KB, fail above 1 MB).
- Orchestrator verification: `pwenv/bin/python -m unittest tests.test_layout_audit` -> 15 tests OK.
- Gaps the builder reported: only @font-face families are known (an undeclared web font is never flagged); no clean fixture with a web font that really loads; content 900 px or more off screen is treated as deliberate hiding and missed; a carousel track will warn as text-clipped; CSS background images not covered; no is_mobile emulation; Chromium only.
