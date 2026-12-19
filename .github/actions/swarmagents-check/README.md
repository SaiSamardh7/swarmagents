# swarmagents-check action

A composite GitHub Action that runs `skills/swarmagents/scripts/check.py run` (every swarmagents check the inputs make possible), uploads the report directory as the `swarmagents-check-report` artifact, writes a markdown summary to the job summary, and on pull requests creates or updates one comment.

## Inputs

| Input | Default | What it does |
| --- | --- | --- |
| `site` | empty | URL, built directory or HTML file for the page checks. Local or staging only: `click_audit` and `form_audit` really click and submit. |
| `docs` | empty | Space-separated Markdown files for `doc_audit` and `cite_audit` (offline). |
| `project` | `.` | Directory for `secret_scan` and `dep_audit`. |
| `config` | empty | JSON config for extra per-check arguments (see the `check.py` docstring). |
| `strict` | `true` | Fail the step when any check has a failing finding. |
| `install-playwright` | `true` | Install Playwright and Chromium; the page checks need it. |
| `comment` | `true` | Create or update one pull-request comment. |
| `python-version` | `3.12` | Python to set up. |

The action requests no permissions itself. The calling job needs `contents: read` and, for the comment, `pull-requests: write`. The scripts run from the action's own repository (`github.action_path/../../../skills/swarmagents/scripts/`), so call it as `uses: OWNER/REPO/.github/actions/swarmagents-check@TAG`, or as `uses: ./.github/actions/swarmagents-check` after `actions/checkout` inside this repository. A complete workflow is in [the example](../../../examples/github-action/README.md).

## Pull requests from forks

A fork's pull request gets a read-only token, so the action does not try to comment: the comment step is skipped when the head repository differs from the base repository. The checks still run, the report is uploaded as the `swarmagents-check-report` artifact, and the job summary is written. If the comment fails for another reason the step reports a warning and never fails the job; the check's own exit status alone decides the job.

## Hardening

The action references other actions (`actions/setup-python`, `actions/upload-artifact`, `actions/github-script`) by major version tag and installs the latest Playwright from PyPI. A repository that needs stricter supply-chain control should pin each of those actions to an exact commit SHA and install a fixed Playwright version (for example `pip install playwright==<version>`), and call this action itself by commit SHA rather than a tag.

## What was verified

Only the structure: `tests/test_check_umbrella.py` checks required keys, pinned `uses:` versions, and that no input is interpolated inside a `run:` script. The Action itself has never run on GitHub, because nothing here can run one. Expect to fix small things on the first real run.
