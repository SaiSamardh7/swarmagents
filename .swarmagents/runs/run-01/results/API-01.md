# Worker result: API-01 (done)

- Files: `skills/swarmagents/scripts/api_audit.py` (813 lines), `tests/test_api_audit.py`, `tests/fixtures/api-audit/`.
- Rules: valid-request-rejected, server-error, error-leaks-internals (53, fail); invalid-input-accepted (53, warn); response-schema-mismatch, client-calls-unknown-endpoint (54, fail); undocumented-status, wrong-content-type (54, warn); auth-not-enforced, bad-token-accepted (55, fail); auth-status-wrong (55, warn); webhook-accepts-unsigned, webhook-accepts-bad-signature, webhook-rejects-valid (58, fail); webhook-replay-accepted (58, warn); rate-limit-missing, rate-limit-no-retry-after, slow-response (60, warn); no-response (60, fail).
- Orchestrator verification: `python3 -m unittest tests.test_api_audit` -> 12 tests OK.
- Gaps the builder reported: OpenAPI 3 JSON only (no YAML, no Swagger 2, no external refs); schema validation skips oneOf/anyOf/format/pattern; webhook probes are POSTs sent even without --allow-writes (only the replay probe is gated); a login redirect counts as a wrong auth status; file is 813 lines against a ~500 aim.
