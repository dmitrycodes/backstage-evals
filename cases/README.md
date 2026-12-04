# Cases

One file per case, named `<anything>.yaml`. A case is one task for an agent.

```yaml
name: example-task            # letters, digits, dots, dashes, underscores
repository: owner/name        # the repository the task starts from
starting_commit: 0123456789abcdef0123456789abcdef01234567  # full 40-character id
hidden_tests: example-task    # the name of the hidden tests, same characters as name
prompt: |
  The text the agent receives, such as the text of an issue.
```

Use the `.yaml` extension. A `.yml` file is an error, not ignored. Other files, such as this README, are ignored.

All fields are required and no others are allowed. Case names must be unique.

A prompt must hold everything the agent needs, because a run has no network access and cannot follow links.
A prompt copied from an issue has its linked documents copied in and says where they came from.

Hidden tests are never stored in this folder or anywhere in this repository.
A case only names them. They are kept in a separate private repository.
