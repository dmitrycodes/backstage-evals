# AGENTS.md

## What this is

A harness that measures whether a change to a coding agent's context makes it
better at working on a Backstage portal (`dmitrycodes/backstage`). It prepares a
copy of the portal at a task's starting commit, runs Claude Code headless in it,
runs hidden acceptance tests on the result and records one result file per run.

This repository is public. The hidden acceptance tests are in a separate private
repository and must never appear here.

## Setup and definition of done

Python is managed with uv. The Python version is in `.python-version`, the only
place it is set. The same checks run in CI on every pull request.

- Install: `uv sync --locked`
- Tests: `uv run pytest`
- Lint and format check: `uv run ruff check . && uv run ruff format --check .`
- Secret scan: `pre-commit run --all-files`

The work is done when all four pass.

## Rules

- Never put hidden tests, their names or their contents in this repository, its
  issues, commits, logs or PR descriptions.
- Never commit run transcripts or raw run output. They can contain paths and
  environment values. `runs/` and `results/raw/` are ignored.
- Every headless run sets `GH_CONFIG_DIR` to an empty directory and unsets
  `GH_TOKEN` and `GITHUB_TOKEN`, so the agent under test cannot read private
  repositories.
- Every headless run passes `--setting-sources project --strict-mcp-config`, so
  the person's own skills and MCP servers are not part of the configuration
  under test. Do not change these flags unless the issue says so.
- Record tokens, not dollars, as the score: prompt caching changes the cost.
- Put no secrets in code or config.
- When adding or changing a GitHub Action, pin it to a commit SHA at its latest
  release, checked on GitHub, not from memory.
- Keep to one change per PR, with no unrelated files.
- Change files with the edit tool (the write tool for a new file), not a Python, `sed` or `awk`
  script; if a script is unavoidable, its search text must occur exactly once in the file.
- Don't edit `AGENTS.md`, `CLAUDE.md`, `.github/` or `.pre-commit-config.yaml`
  unless the issue asks for it.
- A test that expects an error checks the specific error, not only that some
  error is raised or that a word appears in its message. To check which field a
  Pydantic validation error points at, assert on the `loc` in
  `exc.errors()`, not on the message text. A test for a missing field covers
  every required field, or a test fails when a required field is added without
  one.

## When asked to implement an issue

1. Read the issue with `gh issue view N`, including its criteria.
2. Work to the end without waiting for a reply.
3. Check each criterion.
4. Run each command in "Setup and definition of done" and note the result of
   each one.
5. Open a pull request that closes the issue (`Closes #N`). The branch name
   contains the issue number. Fill in `.github/pull_request_template.md` for the
   description. Report the result of each command from step 4 there.
   Write the description to a file with the file-writing tool, not `cat`, `echo` or a heredoc.
   Run `git commit`, `git push` and `gh pr create` as separate commands, checking each result.
   Never pipe `git push` or `gh pr create`: a pipe hides a failure. Run
   `gh pr create --body-file` only if the file exists and is not empty, and never in the
   same call as, or right after, a command whose result you have not checked.

Never report a criterion as done unless you checked it. If you cannot check
one, report it as "could not check" and give the reason. A criterion that only
CI can check is "could not check: left to CI".

After opening the pull request, don't wait for its checks. The required checks
decide whether it can merge. If one fails, a separate run handles it.

List every choice the issue did not specify, such as a version, a name or a
tool, under "Not checked or unclear" in the pull request description.

## When asked to address the comments and failing checks on a pull request

1. Read all the comments and reviews: `gh pr view N --comments` for the
   conversation, `gh pr view N --json reviews` for the reviews and
   `gh api repos/{owner}/{repo}/pulls/N/comments` for the inline comments. See
   which checks failed with `gh pr checks N` and read the log of a failed run
   with `gh run view --log-failed`. Look up the exact option in `gh ... --help`
   instead of assuming it.
2. Make only the changes the comments ask for and the changes needed to make
   the failed checks pass.
3. Run each command in "Setup and definition of done".
4. Push to the same branch.
5. Post one comment on the pull request saying what changed for each comment
   and for each failed check.
   Update the description so its checks section matches the latest run.
   Write it to a file with the file-writing tool, then run `gh pr edit --body-file` only
   if the file exists, is not empty and does not follow an unchecked command.

If a comment is unclear or conflicts with the issue, don't guess: reply on the
pull request saying what is unclear and change nothing for that comment.

## When stuck

Don't guess. If the issue is unclear, open no pull request, comment on the
issue saying what is unclear, and end the run. For anything else that is
unclear, stop and end the run, then say what is unclear in your final answer,
or in the PR description if there is a PR. Wait for a reply mid-task
only if the task asks for a checkpoint, such as a plan to approve. If the task
prompt conflicts with these instructions, say so.
