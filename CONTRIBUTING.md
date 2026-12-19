# Contributing

swarmagents is markdown instructions plus zero-dependency Python. Contributions are judged by the repo's own standard: **proof, not promises** — a behavioral claim needs a committed test, scenario, or trace that demonstrates it.

## Ground rules

- **Zero runtime dependencies.** Everything in `tools/`, `tests/`, and `evals/` is stdlib-only Python ≥ 3.9. Don't add a requirements file. The one exception is the browser checks in `skills/swarmagents/scripts/` (`click_audit`, `form_audit`, `a11y_audit`, `layout_audit`, `visual_diff`, `launch_audit`, `perf_audit`, `session_audit`), which need Playwright to drive a real browser; each exits 2 with install instructions when Playwright is missing, and its tests skip without it. Every other check script is stdlib-only.
- **Every claim stays continuously true.** CI re-runs the committed benchmark graders against the committed outputs and re-sums the raw traces on every push (`tests/test_proof.py`). If your change edits a number in the README or a trace, the matching test must change in the same commit — deliberately, not silently.
- **Checks report in one format.** A new check script uses `skills/swarmagents/scripts/_report.py` (the `swarmagents-check/1` results shape, exit codes 0, 1 and 2), ships a fixture with planted defects and look-alikes that must stay clean, and is registered in `check.py` and [references/checks.md](skills/swarmagents/references/checks.md). `fail` is for certain defects, `warn` for heuristics, and `skip` for anything the check could not judge.
- **Skill text changes need a probe.** A new behavioral rule in `skills/swarmagents/SKILL.md` should come with an adversarial scenario in `evals/scenarios/` that would catch an agent ignoring it.
- **No new agent personas without evidence.** See the non-goals in [docs/roadmap.md](docs/roadmap.md).

## Before you open a PR

```bash
python3 -m unittest discover -s tests -v        # structure + proof + tools (free)
cd demo/taskboard && python3 -m unittest discover -s tests -v
```

Both suites must pass; they are exactly what CI runs. The behavioral evals (`python3 evals/run.py`) spend real model tokens and need an authenticated `claude` CLI — run them when your change touches SKILL.md, and say in the PR which scenarios you ran and their verdicts.

## Security

If a change could let an agent exceed user authorization (push without approval, self-review, gate bypass), treat it as a security issue — see [SECURITY.md](SECURITY.md) — and prefer a private security advisory over a public issue.
