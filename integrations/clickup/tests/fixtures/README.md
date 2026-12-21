# ClickUp API v2 fixtures

Tests never call the live API (CLAUDE.md). The client and these fixtures follow
the ClickUp API v2 as documented on 2026-11-03 at
https://developer.clickup.com/reference (server `https://api.clickup.com/api`):

- Get Authorized Workspaces, `GET /v2/team`: `{teams}`.
- Get Spaces, `GET /v2/team/{team_id}/space`: `{spaces}`.
- Get Folders, `GET /v2/space/{space_id}/folder`: `{folders}`.
- Get Lists, `GET /v2/folder/{folder_id}/list`, and Get Folderless Lists,
  `GET /v2/space/{space_id}/list`: `{lists}`.
- Get List, `GET /v2/list/{list_id}`: the list with its `statuses`.
- Get Space Tags, `GET /v2/space/{space_id}/tag`: `{tags}`.
- Get List Members, `GET /v2/list/{list_id}/member`: `{members}`.
- Get Tasks, `GET /v2/list/{list_id}/task`: `{tasks, last_page}`, 100 a page from
  `page=0`; `archived`, `subtasks` (excluded by default), `include_closed`
  (excluded by default), `include_markdown_description`, `statuses[]`, `tags[]`,
  `assignees[]`, `date_updated_gt` (Unix milliseconds).
- Get Task, `GET /v2/task/{task_id}`.
- Update Task, `PUT /v2/task/{task_id}` with `{"status": ...}` (checked on
  2026-11-04): the updated task, `status` an object. The documentation lists no
  error answer; the test kit answers 400 for a status the task's list lacks, a
  guess until a recording settles it.
- Auth: `Authorization: <personal token>`, no prefix. Rate limit: 100 requests
  per minute per token on most plans, 429 above.

## `workspace.json`

**Synthetic: shaped from the documentation, not recorded** (`"synthetic": true`).
The tasks carry only the fields the connector reads. No token appears in any
fixture, and a test checks it. `agatha clickup record` writes a recording of one
real list in the same format, with `probes` that settle two points the
documentation leaves open: whether the array filters are read as `statuses[]=`
or `statuses=`, and whether `date_updated_gt` is exclusive. The test kit takes
the documentation's reading of both (`statuses[]=`, strictly greater).

Scenario, workspace `Agatha test` (9001), space `Product` (7001):

| List | Where | Tasks |
| --- | --- | --- |
| Sprint 1 (5001) | folder Roadmap (6001) | 86a1 open, tag backend, Ana; 86a2 in progress, tag web, Bruno; 86a3 closed; 86a4 subtask of 86a1; 86a5 archived |
| Inbox (5002) | folderless | 86b1 open |
| Backlog (5003) | folderless | 130 generated tasks: two pages |
