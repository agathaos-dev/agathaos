# integrations

Agent hooks, git hooks, the GitHub Action and tracker connectors. Built from
phase 3 (`docs/specs/03-mcp-and-hooks.md`, `05-scanner-rules-gates.md`,
`06-web-queues-connectors-report.md`).

- `github-action/`: the agatha-gate Action, merge gates on pull requests
  signed by the team's CI node (phase 5, decision 0092).
- `clickup/`: the ClickUp connector's API v2 client (`agathaos-clickup`, decision
  0188); the node browses a workspace for the web and imports the tasks a person
  picks with it.
- `shortcut/`: the Shortcut connector's REST client and label rules
  (`agathaos-shortcut`, phase 6, decision 0123); the node imports stories and
  writes labels with it.

Copyright (c) 2026 Luis Fuentes. Licensed under MIT; see `LICENSE`.
