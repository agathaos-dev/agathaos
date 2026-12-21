# agathaos-clickup

The ClickUp tracker connector's client (docs/specs/06-web-queues-connectors-report.md,
"ClickUp connector"; docs/decisions/0188): it reads a workspace's hierarchy
(Workspace > Space > Folder > List, folderless lists included) and the tasks of
a list from the ClickUp API v2, with paging and the status, tag, assignee and
closed filters, and sets a task's status, the one write (docs/decisions/0191).

The node does the rest (`agatha_node.clickup`): the browse and import routes the
web's Settings > Integrations > ClickUp page calls, the system task proposals and
the `task.created` drafts a person signs in one batch, following the edits of
imported tasks in `agatha serve`, and setting the status chosen for a list once a
task is worked in Agatha.

```
agatha clickup token                                   # the API token, read from stdin
agatha clickup poll                                    # once; `agatha serve` polls too
agatha clickup record --workspace W --space S --list L -o FILE   # a test fixture
```

Tests answer from fixtures (`tests/fixtures/README.md`), never from the live API.

Copyright (c) 2026 Luis Fuentes. Licensed under MIT; see `LICENSE`.
