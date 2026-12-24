# Worker result: WEB-08 (done)

- Files: `skills/swarmagents/scripts/perf_audit.py` (about 390 lines), `tests/test_perf_audit.py`, `tests/fixtures/perf-audit/`.
- Rules: page-weight-over-budget, js-over-budget, css-over-budget, image-weight-over-budget, font-weight-over-budget (71, fail above budget, warn above half); too-many-requests, uncompressed-text, no-cache-headers, render-blocking-script, unused-preload (71, warn); slow-fcp, slow-lcp, high-blocking-time, layout-shift (72, warn/fail, fail only when the margin exceeds the run-to-run spread); long-task (72, warn). Chromium only; measured numbers go to results.json under `metrics`.
- Orchestrator verification: `pwenv/bin/python -m unittest tests.test_perf_audit` -> 29 tests OK.
- Gaps the builder reported: blocking time and layout shift are approximations and can read higher than Lighthouse; `--network slow4g` was wired but never run end to end; the lean look-alike test assumes the machine paints a tiny page within 1.8 s under 4x slowdown (the one machine-speed dependency); unused-preload adds a 3.5 s wait per page with a preload.
