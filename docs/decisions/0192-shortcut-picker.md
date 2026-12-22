# 0192. Shortcut stories picked in the web, imported once, then followed

- Status: Accepted
- Date: 2026-11-04
- Source: Agatha task "Shortcut connector in the web: pick stories in Settings >
  Integrations, import them once, follow their edits (as ClickUp)"
  (`sha256:10c7145c…`), session `sha256:d310e5c1…`. The maintainer asked on 2026-11-04 that
  Shortcut work as ClickUp does (record 0188). Agatha decision `sha256:d92ed024…`
  (proposed, not signed at merge time) asks whether the epic mapping stays; this
  record builds its recommended alternative, keep both, which removes nothing. No
  change to the event format: the `tracker` anchor `{system: shortcut, type:
  story, id}` is decision 0107's.

## Context

The Shortcut connector (record 0123) maps epics to initiatives from the CLI and
proposes every new story of a mapped epic; nothing in the web. Teams want to
bring chosen stories in from Settings, on a local node and on a hosted server,
as the ClickUp connector does since record 0188, without every story entering.

The Shortcut REST API v3 (its OpenAPI description at
developer.shortcut.com/api/rest/v3, read on 2026-11-04) gives what this needs. A
token belongs to one workspace; `GET /api/v3/member` names it (`workspace2.name`).
`GET /groups` (a group "maps to a Team within the Shortcut Product"), `/epics`,
`/iterations`, `/workflows` (states of type `unstarted`, `started`, `done`),
`/labels`, `/members` answer arrays. `POST /stories/search` takes `SearchStories`
filters (`group_ids`, `epic_ids`, `iteration_ids`, `workflow_state_id`,
`workflow_state_types` among `backlog`, `unstarted`, `started`, `done`,
`label_name`, `owner_ids`, `archived`, `updated_at_start`, `includes_description`)
and answers 201 with every match, no pages. `GET /search/stories` is the full-text
search, `page_size` 1 to 250, `detail=slim`, with `next` "the URL path and query
string for the next page" and at most 1000 results. Auth is the `Shortcut-Token`
header; 200 requests a minute, 429 above.

## Decision

- **Same model as ClickUp.** `agatha_node.shortcut_picker` (AGPL) holds the routes
  and the import; `integrations/shortcut` (MIT) gains the reads. The rules shared
  with ClickUp are reused, not copied: `may_import` and `ImportRefused` from
  `agatha_node.clickup`, the page's selection rules from `web/src/clickup.ts`.
- **Token.** `secrets/shortcut-<team>.token` (`agatha shortcut token`), else
  `secrets/shortcut.token`, which a hosted server copies from
  `AGATHA_SHORTCUT_TOKEN_FILE` on each start. No route answers with it; Shortcut's
  errors and a description that contains it are redacted.
- **Browse.** Settings > Integrations > Shortcut, under ClickUp, for any member
  (`dev` in an initiative to browse or import). The person chooses stories from a
  team, an epic or an iteration (`POST /stories/search`, 50 a page cut by the
  node) or a search (`GET /search/stories`, 25 a page, Shortcut's `next` token
  passed back). Filters: one workflow state, label and owner, and "include done".
  The search does not take them as parameters (Shortcut's search operators are
  documented outside the API reference), so the node applies them to each page of
  results; a filtered search page can show fewer than 25. Archived stories never
  show. The initiative chosen is remembered per team, epic or iteration.
- **Import.** At most 32 stories (`BATCH_MAX`, one passkey prompt). Each is read
  (`GET /stories/{id}`) for its description; an archived one refuses the import.
  Each becomes a system `task.proposed` (source `shortcut`) plus the person's
  `task.created` draft. A story a proposal names is refused (409), read from the
  log's anchors; one only open proposals name with no draft of the person (an
  import whose drafts were discarded, or a mapped epic's proposal in the Inbox)
  has its acceptance drafted instead.
- **Edits followed.** The poll now runs for a team with a token and a mapped epic
  or an accepted story the connector proposed. Each newly accepted story is read
  once (as before); one outside every mapped epic is then followed with one
  `POST /stories/search {updated_at_start}` a poll, from the latest `updated_at`
  seen (`followed` and `since` in `teams/<team>/shortcut.json`). An edit gives
  the same `task.updated` as for a mapped epic: when it differs from the
  connector's last import, so a brief a person wrote is kept until Shortcut
  changes. A picked story gets the `agatha:<state>` label like any story the
  connector proposed: one connector, one rule.
- **Worked tasks, as record 0191 for ClickUp.** A task worked in Agatha (the same
  `worked_tasks`: a person's `task.updated`, a session, a PR, a computed state
  past `open` and `blocked`) is no longer updated from Shortcut, whether its story
  was picked or came from a mapped epic: a scope a person rewrote is never
  overwritten. The picker marks its row "Imported, worked in Agatha"; importing it
  again is refused, as for any accepted story. Shortcut already shows such a story
  is being worked on with its `agatha:<state>` label, which keeps following the
  task's state; no workflow state is written (record 0191's status per list is
  ClickUp's).

## Alternatives considered

- **Replace the epic mapping with the picker.** Breaks teams that map epics, and
  the two share the anchor, so a story is never proposed twice either way. Left to
  decision `sha256:d92ed024…`.
- **One `GET /stories/{id}` per followed story each poll.** N requests a poll
  instead of one.
- **Shortcut's search operators (`is:done`, `owner:`) in the query.** Not in the
  API reference; filtering the results needs nothing undocumented.
- **No label on picked stories.** It would need to tell picked stories from
  mapped ones in local state the log does not have; the label is how Shortcut
  shows a story is being worked on in Agatha.

## Consequences

A dev imports Shortcut stories from the web of a local node or a hosted server
with one passkey prompt per import of up to 32 stories. A team with picked stories
costs one request a poll when nothing changed.

Left for later: a recording of a real workspace to replace the synthetic fixtures
(`agatha shortcut record` records an epic only; the picker's reads, the
`stories/search` call with no epic filter and the `next` format are not recorded
yet); whether `POST /stories/search` caps its answer; select all across pages.
