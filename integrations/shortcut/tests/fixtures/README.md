# Shortcut REST API v3 fixtures

Tests never call the live API (CLAUDE.md). The client and these fixtures follow
the Shortcut REST API v3 as documented on 2026-10-27 at
https://developer.shortcut.com/api/rest/v3 and in its OpenAPI description
(`https://developer.shortcut.com/api/rest/v3/shortcut.openapi.json`, server
`https://api.app.shortcut.com`):

- Search Stories, `POST /api/v3/stories/search` (`SearchStories`: `epic_ids`,
  `updated_at_start`, `includes_description`): 201 with an array of `StorySlim`.
  No page parameters, no next page.
- Get Story, `GET /api/v3/stories/{story-public-id}`: 200 with a `Story`.
- Update Story, `PUT /api/v3/stories/{story-public-id}` (`UpdateStory.labels`, an
  array of `CreateLabelParams`, `name` required): 200 with the `Story`.
- The picker's reads (decision 0192), as documented on 2026-11-04: `GET
  /api/v3/member` (`workspace2.name`), `/groups?archived=false`, `/epics`,
  `/iterations`, `/workflows`, `/labels?slim=true`, `/members?disabled=false`,
  each an array; `POST /api/v3/stories/search` with any `SearchStories` filter;
  `GET /api/v3/search/stories?query&page_size&detail=slim&next` (`StorySearchResults`:
  `data`, `total`, `next` as a path and query string).
- Auth: the `Shortcut-Token` header. Rate limit: 200 requests per minute, 429 above.

## `workspace.json`

**Synthetic: shaped from the documentation, not recorded** (`"synthetic": true`).
Luis's test workspace does not exist yet: until it is recorded, the stories here are written
by hand with the `StorySlim` fields the connector reads (`id`, `name`,
`description`, `epic_id`, `archived`, `app_url`, `labels` as `LabelSlim` with
`id` and `name`, `label_ids`, `updated_at`, `entity_type`); the many other
required `StorySlim` fields are left out. No token appears in any fixture, and a
test checks it.

Scenario, workspace `agatha-test`:

| Story | Epic | What it shows |
| --- | --- | --- |
| 101 | 500 | a description in Markdown; a team label `backend` |
| 102 | 500 | a one-line description, no labels |
| 103 | 500 | an empty description (no brief); a stale `agatha:open` label next to `spike` |
| 104 | 500 | archived: never proposed |
| 201 | 600 | an epic nobody mapped: never read by the epic poll; team Web |
| 301 | none | team Web, iteration 7, label `web`, owner Ana: picked in the web |
| 302 | none | team Web, iteration 7, "In Development", owner Bruno, no description |
| 303 | none | team Web, done (`completed`): shown only with "include done" |

`workspace` holds what the picker lists: the member and its workspace, two teams
(groups), three epics (700 archived), two iterations, one workflow with a state of
each type, labels and two members. Stories also carry `group_id`,
`iteration_id`, `workflow_state_id`, `owner_ids` and `completed`.

`labels_semantics` says what `PUT … labels` does in the fixture: `replace` the
story's labels. The documentation does not say whether `labels` replaces or adds
(an Agatha signal raised on 2026-10-27 asks for the recording that settles it);
tests also run the workspace with `merge` to pin what the connector does then.

## `tests/shortcutkit.py`

`Workspace` answers the client from a fixture as the documentation describes the
endpoints (`serve` answers the same over HTTP on loopback, for the node's routes): each `SearchStories` filter given narrows the stories (`epic_ids`, `group_ids`,
`iteration_ids`, `workflow_state_id`, `workflow_state_types`, `label_name`,
`owner_ids`, `archived`), `updated_at_start` keeps the stories
updated at or after it, `includes_description` false drops the description, the
full-text search matches every word in the name or description (Shortcut ranks;
the fake keeps id order) with an offset as its `next` token, a
`PUT` reuses a label of the same name and moves `updated_at` on. Tests edit
stories through it as a person would in Shortcut, and queue error statuses
(429, 401, ...) to answer before it. An unexpected request fails the test.

## Recording from a real workspace

```
agatha shortcut token                     # once; the token stays a local 0600 secret
agatha shortcut record --epic 500 --probe-labels 101 -o integrations/shortcut/tests/fixtures/workspace.json
```

`record` (`agatha_shortcut.record`) writes the epic's stories in this format with
`"synthetic": false`, trimmed to the fields above; no header is recorded, and a
recording that contains the token is refused before anything is written.
`--probe-labels STORY` writes on that story to settle `labels_semantics`: it adds
`agatha:probe`, then sends the story's labels as they were. With `replace` the
story ends as it began; with `merge` the probe label stays and must be removed by
hand. Without `--probe-labels`, `labels_semantics` is `unknown` and tests must
pass it. Update the scenario table and the tests' story ids to the recording.
