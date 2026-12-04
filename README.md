# backstage-evals

A small harness for measuring whether a change to a coding agent's context makes it better at working on a [Backstage](https://backstage.io) portal.

This is a personal learning project. The portal it works on is [`dmitrycodes/backstage`](https://github.com/dmitrycodes/backstage).

## Status

What exists: a case, two arms, a fixed preamble, running one case under one arm and recording the result (`run_one` in `src/backstage_evals/run.py`), and a command line that runs a batch of one case, one or more arms and several repeats.

What is next: the table and the first real baseline runs.

## Running the checks

Needs [uv](https://docs.astral.sh/uv/) and [pre-commit](https://pre-commit.com).

```sh
uv sync --locked                                       # install from the lockfile
uv run pytest                                          # tests
uv run ruff check . && uv run ruff format --check .    # lint and format
pre-commit run --all-files                             # secret scan (gitleaks)
```

CI runs the same checks on every pull request and on pushes to main.

Run a batch (needs `HIDDEN_TESTS_ROOT`; more than 6 runs need `--yes`):

```sh
uv run backstage-evals run --case NAME --arms ARM[,ARM...] --repeats N [--yes] [--keep]
```

## The idea

An evaluation is a table of runs:

- **Task:** a starting commit, the issue text used as the prompt, and acceptance tests the agent cannot see.
- **Configuration (arm):** the context the agent starts with, such as a version of `AGENTS.md` and its skills, laid over the starting commit.
- **Run:** one attempt of one task under one configuration, in a fresh copy of the repository.
- **Score:** pass or fail from the hidden tests, plus input and output tokens, duration, turns and why the run stopped.

In the code and in result files these are called:

- **Case:** one task, with its prompt and the name of its hidden tests. Case definitions are public, in the `cases` folder. The hidden tests are kept elsewhere.
- **Arm:** the set of context files the agent starts with, such as a version of `AGENTS.md`. Arms live in the `arms` folder, one folder per arm. An arm's optional `overlay` folder is laid over the repository: it replaces files with the same path and keeps all others.
- **Runner:** the system that executes the agent, such as Claude Code run from a script.
- **Agent role:** what the agent does: `coder`, `reviewer`, `chat` or `spec`.

Each task and configuration pair is repeated several times, because one run cannot tell a better configuration from luck.

## Design decisions

- Runs use Claude Code in headless mode (`claude -p --output-format json`).
- Each run starts from a fresh copy of the repository with no remote and its history cut at the task's starting commit.
- Runs are isolated from the person's own setup with `--setting-sources project --strict-mcp-config`, and a check at the start of a batch fails if a personal skill is visible.
- Every run gets the same fixed preamble (`preamble.md`) in front of the case's prompt, for every case and every configuration. Its hash is recorded with each result (to be done in a later change). It says nothing about how to solve a task, nothing about what to do when stuck and nothing about being measured.
- Dollar cost is recorded but not scored, because prompt caching changes it between runs. Tokens are scored.

## Hidden tests

The acceptance tests are not published. They live in a separate private repository, so that an agent cannot read them and the results stay meaningful. This means the results cannot be reproduced from this repository alone. Say so when quoting them.

## Known limits

- A headless agent can still reach the network. The harness is meant to scan transcripts for the public solution and mark such runs invalid. It cannot prevent them.
- Runs use a subscription and count against its limits.
