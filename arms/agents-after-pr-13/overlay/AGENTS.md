# AGENTS.md

## What this is

A [Backstage](https://backstage.io) developer portal built on the new frontend
system. See `backstage.json` for the Backstage version.

- `packages/app`: the frontend
- `packages/backend`: the backend
- `plugins/`: local plugins

## Setup

1. Use the Node version in `.nvmrc` (`nvm use`).
2. Use the Yarn release committed in `.yarn/releases/`. Don't install or upgrade
   Yarn separately.
3. Install dependencies with `yarn install --immutable`.

## Definition of done

CI runs these commands. All of them must pass before the work is done:

```sh
yarn tsc
yarn lint:all
yarn prettier:check
CI=true yarn test:all
CI=true yarn test:e2e
```

Run each command on its own and report its own exit status, not the status of a
command it was piped into. If you can't run one (for example, there is no
Chrome, or ports 3000 and 7007 can't be opened), report the command and the
error. Never report it as passed.

## Shell

The local shell is zsh on macOS. Quote URLs and brackets, there is no GNU
`timeout`, and `sed -i` needs a suffix (`sed -i ''`).

## Frontend

Build with `@backstage/frontend-plugin-api`, not the legacy plugin APIs such as
`@backstage/core-plugin-api`. Scaffold new plugins with `yarn new`.

## Tests

- Unit and component tests: `*.test.tsx` (`*.test.ts` if there is no JSX), next
  to the source.
- Browser tests: the `e2e-tests/` folder of the package under test, such as
  `packages/app/e2e-tests/` or `plugins/<name>/e2e-tests/`.
- Before writing selectors for a browser test, open the real page and read the
  roles and names of its elements.
- When a new test fails on its first run, read each failure message. Check that
  it names the expected cause, not a missing selector. An unchanged failure
  count can hide wrong failures.
- Assert the specific error, not just any error.
- While iterating on browser tests, follow the `run-browser-tests` skill
  (`.agents/skills/run-browser-tests/SKILL.md`).

## Rules

- Every behaviour change comes with a test that fails without it.
- Keep to one change per PR, with no unrelated files.
- Don't edit these unless the spec asks for it:
  - `AGENTS.md` and `CLAUDE.md`
  - `.github/`
  - `.yarnrc.yml`, `.nvmrc` and `.pre-commit-config.yaml`
  - `playwright.config.ts`
  - lint or TypeScript config
  - `package.json` scripts
- Never skip or delete a test to get a passing run.
- Put no secrets in code or config. Reference them as `${ENV_VAR}`.

## When stuck

Don't guess. Stop and end the run, then say what is unclear in your final
answer, or in the PR description if there is a PR. Wait for a reply mid-task
only if the task asks for a checkpoint, such as a plan to approve. If the task
prompt conflicts with these instructions, say so.
