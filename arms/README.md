# Arms

One folder per arm. An arm is the set of context files laid over a repository for one run, such as a version of `AGENTS.md` and a skill.

```text
arms/
  example-arm/
    README.md     # required
    overlay/      # optional
      AGENTS.md
      .claude/skills -> ../.agents/skills
      .agents/skills/...
```

The folder name is the name of the arm. It uses letters, digits, dots, dashes and underscores, and starts with a letter or digit.

## README.md

Required. Says what the arm is and where its files came from. An arm is a frozen copy, so the README names the commit of the repository the files were copied from, as `owner/name` and the full commit id.

## overlay

Optional. The files to lay over the repository. An arm with no `overlay` folder lays nothing over: it stands for the repository as it was.

When laid over a repository, the overlay:

- replaces files that have the same path;
- keeps all other files in the repository;
- never deletes anything;
- keeps symbolic links as links.

An overlay is rejected if it contains any entry named `.git`, at any depth. It is also rejected if it contains a symbolic link with an absolute target or a target outside the overlay folder. A link that stays inside the overlay, such as `.claude/skills` pointing to `../.agents/skills`, is accepted.

Files directly inside `arms`, such as this README, are not arms and are ignored.
