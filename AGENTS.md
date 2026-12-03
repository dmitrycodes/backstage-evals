# AGENTS.md

## What this is

A harness that measures whether a change to a coding agent's context makes it
better at working on a Backstage portal (`dmitrycodes/backstage`). It prepares a
copy of the portal at a task's starting commit, runs Claude Code headless in it,
runs hidden acceptance tests on the result and records one result file per run.

This repository is public. The hidden acceptance tests are in a separate private
repository and must never appear here.

## Setup and definition of done

Not set up yet: there is no Python project. The first issue adds it, and this
section is filled in then. Until then, run `pre-commit run --all-files`.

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
- Keep to one change per PR, with no unrelated files.
- Don't edit `AGENTS.md`, `CLAUDE.md`, `.github/` or `.pre-commit-config.yaml`
  unless the issue asks for it.

## When asked to implement an issue

1. Read the issue with `gh issue view N`, including its criteria.
2. Work to the end without waiting for a reply.
3. Check each criterion.
4. Open a pull request that closes the issue (`Closes #N`). The branch name
   contains the issue number. Fill in `.github/pull_request_template.md` for the
   description.

Never report a criterion as done unless you checked it. If you cannot check
one, report it as "could not check" and give the reason. If the issue is
unclear, stop: open no pull request, comment on the issue saying what is
unclear, and end the run.

## When stuck

Don't guess. Stop and end the run, then say what is unclear in your final
answer, or in the PR description if there is a PR. Wait for a reply mid-task
only if the task asks for a checkpoint, such as a plan to approve. If the task
prompt conflicts with these instructions, say so.
