# Contributing

swarmagents is markdown instructions plus zero-dependency Python. Contributions are judged by the repo's own standard: **proof, not promises** — a behavioral claim needs a committed test, scenario, or trace that demonstrates it.

## Ground rules

- **Zero runtime dependencies.** Everything in `tools/`, `tests/`, and `evals/` is stdlib-only Python ≥ 3.9. Don't add a requirements file. The one exception is the QA click audit, `skills/swarmagents/scripts/click_audit.py`, which needs Playwright to drive a real browser; it exits with install instructions when Playwright is missing, and `tests/test_click_audit.py` skips without it.
- **Every claim stays continuously true.** CI re-runs the committed benchmark graders against the committed outputs and re-sums the raw traces on every push (`tests/test_proof.py`). If your change edits a number in the README or a trace, the matching test must change in the same commit — deliberately, not silently.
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
