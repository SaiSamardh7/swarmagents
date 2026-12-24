# Worker result: REP-02C (repair round 2)

- R12 fixed: `doc_audit` accepts `#`, `#top` and HTML `id`/`name` anchors; section numbers match as whole tokens and references into another work ("Section 230 of the CDA") are skipped or warned, not failed. `cite_audit` treats a bracketed number as a citation only when the document defines references; a list containing 0 is an interval. New fixtures `doc-audit/clean-anchors.md`, `cite-audit/clean-intervals.md`.
- R7 fixed: `api_audit` gives no `operation-ok` to an operation that was skipped, could not be built or failed to send.
- R13 fixed: response bodies capped at 1 MB (the finding says when truncated); the leak scan reads the first 8,192 characters with bounded quantifiers. A 200k-character hostile body is classified in under 2 s.
- R9 fixed: `office_audit` limits (2,000 members, 50 MB per member, 200 MB total) checked from the zip directory and enforced while reading; XML with `<!DOCTYPE` or `<!ENTITY` refused before parsing; breaches are `file-unreadable` skips.
- `cite_audit` fetch already had a timeout and a 3 MB cap; unchanged.
- Known limit kept: `[1, 2]` in a document that has references is still read as a citation.
- Orchestrator verification: the four modules re-run on Python 3.12 and 3.9.
