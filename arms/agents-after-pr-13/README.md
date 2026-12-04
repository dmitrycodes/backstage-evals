# agents-after-pr-13

The agent instructions of the portal after the browser-test rules and skill were added: `AGENTS.md`, `CLAUDE.md` and the `run-browser-tests` skill (`.agents/skills/run-browser-tests/SKILL.md`, with `.claude/skills` as a symbolic link to `../.agents/skills`).

Source: `dmitrycodes/backstage`, commit `f3f2f11ece5eeeda1fc7280ea5f788f469aaab48`.

Only these files are taken from that commit, never code. Every file is copied unchanged except one line of the skill file. The example line

```text
yarn playwright test --grep 'AC3: unregistering' --retries=0
```

was changed to

```text
yarn playwright test --grep 'App should render the welcome page' --retries=0
```

The original example named a test that belongs to the solution of a case, and the arm must not carry it. The new example names a test that exists at the case's starting commit.
