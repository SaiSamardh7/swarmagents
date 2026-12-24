# Run swarmagents checks on every pull request

`swarmagents-check.yml` is a complete workflow. It runs the checks on each pull request, uploads the report, and posts one comment that later runs update.

## Adopt it in three steps

1. Copy [swarmagents-check.yml](swarmagents-check.yml) to `.github/workflows/swarmagents-check.yml` in your repository.
2. Replace `OWNER/REPO` and `@v1` with where the action lives and a real tag, uncomment and adapt the build step so `site:` points at your built output, and remove inputs you do not need.
3. Open a pull request. The run shows a summary on the job page, an artifact named `swarmagents-check-report`, and a comment.

## What each permission is for

| Permission | Why |
| --- | --- |
| `contents: read` | Check out the code. |
| `pull-requests: write` | Create or update the summary comment. Drop it, and set `comment: "false"`, to run without commenting. |

## Notes

- `click_audit` and `form_audit` click and submit for real. Point `site` only at a local build or a staging site.
- Pull requests from forks get a read-only token. On those the action skips the comment step (it compares the head repository with the base repository). The checks still run, the report is uploaded, the job summary is written, and the check's own result decides whether the job passes. No comment is posted. A comment that fails for any other reason is a warning, not a job failure.
- Action inputs are documented in [the action README](../../.github/actions/swarmagents-check/README.md).
- Verified only by structure tests; this workflow has not been run on GitHub.
