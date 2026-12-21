# agathaos-shortcut

The Shortcut tracker connector's client (docs/specs/06-web-queues-connectors-report.md,
"Shortcut connector"; docs/decisions/0123 and 0192): it reads the stories of an
epic, a team or an iteration, searches them, lists the workspace's teams, epics,
iterations, workflow states, labels and members from the Shortcut REST API v3,
and writes the `agatha:<state>` label on a story, keeping the team's other labels.

The node does the rest (`agatha_node.shortcut`, `agatha_node.shortcut_picker`):
the picker of Settings > Integrations > Shortcut, the epic → initiative mapping,
stories as system task proposals with their description as the brief, task
updates after acceptance, the computed state of each story's task, and polling
in `agatha serve`.

```
agatha shortcut token                                  # the API token, read from stdin
agatha shortcut map --epic 500 --initiative <id>       # a person maps an epic
agatha shortcut poll                                   # once; `agatha serve` polls too
agatha shortcut record --epic 500 --probe-labels 101 -o FILE   # a test fixture
```

Tests answer from fixtures (`tests/fixtures/README.md`), never from the live API.

Copyright (c) 2026 Luis Fuentes. Licensed under MIT; see `LICENSE`.
