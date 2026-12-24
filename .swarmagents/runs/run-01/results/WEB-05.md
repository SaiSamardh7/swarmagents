# Worker result: WEB-05 (done)

- Files: `skills/swarmagents/scripts/visual_diff.py` (356 lines), `tests/test_visual_diff.py`, `tests/fixtures/visual-diff/{before,after}/`.
- Rules (all idea 10): visual-change (fail above --threshold, default 0.1%), size-change (fail above 2%), page-missing (fail), page-new (warn), no-baseline and capture-settings mismatch (exit 2).
- Orchestrator verification: `pwenv/bin/python -m unittest tests.test_visual_diff` -> 8 tests OK in 77.6 s.
- Gaps the builder reported: the suite is slow (about 77 s); a mask keeps the element's box, so a resizing dynamic element still flags the page; --freeze-time lightly exercised; determinism proven only on the fixture; very tall pages (canvas limit) untested; snapshot does not delete stale PNGs; Chromium only.
