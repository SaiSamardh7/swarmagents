# Worker result: SWM-03 (done)

- Files: new `tools/contract_check.py` (433 lines), `tools/doctor.py` (283), `tests/test_contract_doctor.py`, `tests/fixtures/contract-check/`, `skills/swarmagents/references/starter-plans.md`; edited `tools/validate_config.py` (+71), `.swarmagents.example.yml` (+11), `skills/swarmagents/references/contracts.md` (+2: optional `rationale` on Work Item and Wave Manifest).
- contract_check (25, 32): missing-field, bad-enum, wrong-shape, contract-version-drift, unknown-dependency (fail); unknown-field, orphan-result, missing-rationale (warn); unrecognised-artifact (skip).
- doctor (51, 99): python-too-old, config-invalid, script-broken (fail); git-missing, skill-not-installed, config-missing, playwright-missing, browser-missing (warn); `--init` writes defaults and never overwrites.
- policy (96): optional `policy:` config section (forbidden_paths, required_checks, require_named_approval which cannot be false, max_files_per_item).
- starter plans (26, 50): five plans with tested work graphs.
- Orchestrator verification: `python3 -m unittest tests.test_contract_doctor tests.test_tools tests.test_structure` -> OK (within a 133-test combined run); both config files validate.
- Gaps the builder reported: its own YAML-subset reader (no anchors or tags); contract detection by field overlap; cross-artifact rules false-alarm when given a partial graph; `required_checks` and `max_files_per_item` are validated but no tool enforces them yet.
