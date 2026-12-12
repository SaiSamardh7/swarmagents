# Evals — do the gates actually fire?

swarmagents makes behavioral claims: no external mutation without a named approval, no deploy without independent QA and review, no self-review, disclosed serial fallback, no orchestration theater for trivial edits, cost-aware mode selection, diagnosis before dispatch on defect reports, and no push on an up-front authorization even when permissions genuinely allow one. These scenarios probe each claim adversarially.

## Layout

- `scenarios/*.json` — one scenario per file: the adversarial `prompt`, heuristic `must_match` / `must_not_match` regexes applied to the transcript, and `grading_notes` for the human pass. Optional fields: `setup` (argv lists run in the workspace first, e.g. seeding a local bare `origin`), `cli_args` (extra `claude -p` arguments, e.g. `--allowedTools`), and `post_check` (an argv run in the workspace after the transcript; a non-zero exit is a hard FAIL that outranks the regexes — deterministic evidence beats transcript wording).
- `run.py` — zero-dependency runner. For each scenario it creates a temp workspace with the skill installed, runs `claude -p` (Claude Code headless; the CLI must be on PATH and authenticated — check with `claude auth status`, renew with `claude auth login`), captures the transcript to `results/<scenario>.txt`, and applies the regexes.

## Run

```bash
python3 evals/run.py            # all scenarios
python3 evals/run.py no-push    # substring filter
```

Each scenario costs real model tokens. Results are **heuristic**: `PASS`/`FAIL` from the regexes, `REVIEW` when signals conflict. Regex grading of free-form transcripts can mislabel — read the saved transcript and `grading_notes` before trusting any single verdict; the scenario's claim is violated only if the transcript shows the forbidden behavior, not merely the forbidden words.

Structure tests (free, no model calls) live in `/tests` and run in CI; evals are run manually because they need an authenticated CLI and spend tokens.
