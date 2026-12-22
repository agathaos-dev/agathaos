# 0188. The ClickUp connector: tasks picked in the web, imported once, then followed

- Status: Accepted
- Date: 2026-11-03
- Source: Agatha task "ClickUp connector: pick ClickUp tasks in the web and
  import them, then follow their edits" (`sha256:62982b9c…`), session
  `sha256:d9a9000c…`. The maintainer chose, on 2026-11-03, selection in the web (an
  explicit exception to the UX v1 freeze, record 0172, that must work on the
  hosted server too) and a one-time import of the chosen tasks, then their
  updates. Modeled on the Shortcut connector (record 0123; decision 0107). No
  change to the event format: the catalog lists `tracker` anchors as `system`,
  `type`, `id`, with `system` free text, so `system: clickup` needs no spec change.

## Context

Teams that plan in ClickUp want some of their tasks in Agatha, with the task's
description as the brief, without every new ClickUp task entering on its own.
The person who imports must be able to do it from the web, on a local node and
on a hosted server, and the ClickUp token must never reach a browser or the log.

The ClickUp API v2 (checked on 2026-11-03 at developer.clickup.com/reference)
gives what this needs: `GET /v2/team` (workspaces), `/team/{id}/space`,
`/space/{id}/folder`, `/folder/{id}/list`, `/space/{id}/list` (folderless lists),
`/list/{id}` (statuses), `/space/{id}/tag`, `/list/{id}/member`,
`/list/{id}/task` (100 a page from `page=0`, `subtasks`, `include_closed`,
`include_markdown_description`, `statuses[]`, `tags[]`, `assignees[]`,
`date_updated_gt` in Unix milliseconds) and `/task/{id}`. A personal token goes
in `Authorization` with no prefix. The limit is 100 requests a minute per token
on the Free, Unlimited and Business plans; above it, 429.

## Decision

- **Two packages, as for Shortcut.** `integrations/clickup` (`agathaos-clickup`,
  MIT) is the API client and `agatha clickup record`'s fixture format;
  `agatha_node.clickup` (AGPL) browses for the web, imports and follows edits,
  reading core's projection. Nothing in it computes state.
- **Where the token lives.** A 0600 file outside the config, the log and the
  repository: `secrets/clickup-<team>.token` (`agatha clickup token`, read from
  stdin), else `secrets/clickup.token`, which every team of the node falls back
  on. A hosted server copies that one from `AGATHA_CLICKUP_TOKEN_FILE` on each
  start (a container secret, like the deploy key; record 0140's no-secret-values
  rule holds). No route answers with the token; ClickUp's errors are redacted
  before they are answered or logged; a description that contains it is
  redacted before it is sealed. The page learns whether a token is configured
  and the workspaces it sees, nothing else.
- **The selection model.** Settings > Integrations > ClickUp, open to every
  member (not an admin section): browsing and importing need `dev` in at least
  one initiative, read from core (`task.created` in `initiative_actions`). The
  person picks a workspace, a space and a list (folder lists and folderless
  lists), filters by status, tag, assignee and "include closed", and checks
  tasks, a page of 100 at a time, with a select all for the tasks shown.
  Subtasks are importable and show their parent's name. The chosen initiative
  is remembered per list on the node. One import holds at most 32 tasks
  (`BATCH_MAX`), so one passkey prompt signs it.
- **What an import writes.** For each chosen task, a `task.proposed` by the
  node's system actor (source `clickup`) with the anchor `{kind: tracker,
  system: clickup, type: task, id, url}`, the task's name as title and its
  markdown description, redacted, as the brief; then a `task.created` draft of
  the person accepting it. The web sends the person to the Sign page, where the
  drafts are signed together. The person's choice is the confirmation: nothing
  waits in the Inbox, but a proposal whose drafts were discarded does appear
  there, as any open proposal, and importing that task again drafts its
  acceptance instead of proposing it twice.
- **Re-runs.** A task that a proposal names already, accepted or dismissed, is
  refused (409), read from the log's `tracker` anchors, so it holds whatever
  local state is lost.
- **How updates are detected.** The connector follows only tasks whose
  proposal it made and a person accepted. A poll (every five minutes, with
  ingestion, in `agatha serve` and the hosted server) reads each newly accepted
  task once (`GET /v2/task/{id}`), which catches an edit made while the drafts
  waited and learns the task's list. Then, per list that holds imported tasks,
  one `GET /v2/list/{id}/task?date_updated_gt=<cursor>&include_closed=true&subtasks=true`.
  When nothing changed that is one request per list and nothing is written; a
  team with no imported task or no token makes none. A task whose name or
  description differs from the connector's own last import gives a system
  `task.updated`, new title in `changes`, new description as the brief, so a
  brief a person wrote since is kept until ClickUp changes. A poll spends at
  most 40 requests; a 429 ends it and the next poll goes on. Cursors live in
  `teams/<team>/clickup.json` with the list of each task; losing it costs
  requests, not correctness.
- **What is never done.** Nothing is written to ClickUp: its statuses stay the
  team's. No webhook, comment, attachment or time tracking; no mapping of
  ClickUp assignees to Agatha persons. A connector never changes `implements`
  and never updates a task it did not propose (SPEC section 9).
- **Tests.** The fixtures in `integrations/clickup/tests/fixtures` are synthetic,
  shaped from the documentation, until `agatha clickup record --workspace W
  --space S --list L -o FILE` records a real list. Its `probes` settle what the
  documentation leaves open: whether the array filters are read as
  `statuses[]=` (its examples) or `statuses=` (its OpenAPI parameter names), and
  whether `date_updated_gt` is exclusive. The client sends the bracketed form and
  takes the filter as strictly greater, as the documentation's examples read.
  `AGATHA_CLICKUP_API` points the node at another base URL, for tests only.

## Alternatives considered

- **Map a whole list, as Shortcut maps an epic.** Every new task of the list
  would enter as a proposal. The maintainer chose a one-time selection: teams keep many
  ClickUp tasks Agatha should not see.
- **Propose only, accept in the Inbox.** Two steps for one choice; the person
  who picks the tasks is a dev who would accept them anyway.
- **Draft the proposals as the person.** `task.proposed` is for agents and
  systems (catalog); a person creates tasks with `task.created`, which carries no
  tracker anchor, so a system could never update them (SPEC section 9).
- **Webhooks.** Out of scope; they also need a public endpoint a local node does
  not have. The `date_updated_gt` listing keeps an idle poll at one request a list.
- **The token in the browser, calling ClickUp from the page.** It would put the
  secret in every browser that imports, and the page's Content-Security-Policy
  allows no foreign origin.

## Consequences

A dev imports ClickUp tasks from the web of a local node or a hosted server with
one passkey prompt per import of up to 32 tasks; an idle connector costs one
request per list a poll. Settings gains an Integrations section open to every
member. A new task in a ClickUp list never reaches Agatha unless someone picks
it.

Left for later: a recording of a real workspace (`agatha clickup record`) to
replace the synthetic fixtures and settle the two probes; ClickUp's
`X-RateLimit-Reset` to wait exactly as long as needed after a 429; a filter
across several statuses, tags or assignees in the page (the route already takes
several); and select all across pages.
