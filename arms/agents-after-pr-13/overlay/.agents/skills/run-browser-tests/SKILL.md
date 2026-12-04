---
name: run-browser-tests
description: Run Playwright browser tests cheaply while iterating on a change. Use when writing, debugging or rerunning browser tests (`e2e-tests/` folders) before the final check.
---

# Run browser tests while working

Browser tests are slow. Do not run the whole suite in CI mode on every
iteration. Use the commands below while working, and the full command only at
the end.

## Why a failing run is slow

`CI=true` turns on two retries per failing test (`retries: process.env.CI ? 2 : 0`
in `playwright.config.ts`). A failing test then runs three times, and each
run waits for the 30 second `expect` timeout. A red run in CI mode took 7.5
minutes.

## While iterating

1. Do **not** set `CI=true`. Without it there are no retries.
2. Pass `--retries=0` anyway, so the run has no retries whatever the
   environment says.
3. Rerun only what failed or changed, not the whole suite.

```sh
# one test file (arguments are regular expressions matched against the path)
yarn playwright test packages/app/e2e-tests/app.test.ts --retries=0

# one test by line number
yarn playwright test packages/app/e2e-tests/app.test.ts:19 --retries=0

# one test by name (regular expression matched against the full title)
yarn playwright test --grep 'App should render the welcome page' --retries=0

# stop at the first failure
yarn playwright test --retries=0 -x

# rerun only the tests that failed in the last run
yarn playwright test --last-failed --retries=0
```

- Use `--list` to see test names and line numbers without running anything.
- The dev servers on ports 3000 and 7007 are reused when they are already up,
  so a second run does not pay for a server start.
- Read the failure message of every red run. Check that it names the expected
  cause, not a missing selector.

## Final check

The last run is still the full command from `AGENTS.md`, exactly as written:

```sh
CI=true yarn test:e2e
```

Do not swap it for any command in this skill. Report its own exit status.

## Rules

- Do not edit `playwright.config.ts`. Use command line options instead.
- Only use options that exist in the installed version. Check with
  `yarn playwright test --help`.
