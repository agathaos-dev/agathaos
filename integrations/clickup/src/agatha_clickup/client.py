"""ClickUp API v2 client for the tracker connector (docs/decisions/0188).

Endpoints, as documented on 2026-11-03 at https://developer.clickup.com/reference
(server `https://api.clickup.com/api`):

- `GET /v2/team`: "Get Authorized Workspaces", `{teams: [{id, name, ...}]}`. The
  API calls a Workspace a team;
- `GET /v2/team/{team_id}/space?archived=false`: `{spaces: [{id, name, ...}]}`;
- `GET /v2/space/{space_id}/folder?archived=false`: `{folders: [{id, name, ...}]}`;
  subfolders come in the same flat list;
- `GET /v2/folder/{folder_id}/list?archived=false`: `{lists: [{id, name, ...}]}`;
- `GET /v2/space/{space_id}/list?archived=false`: "the Lists in a Space that
  aren't located in a Folder" (folderless lists), the same shape;
- `GET /v2/list/{list_id}`: the list, with its `statuses` (`status`, `type`);
- `GET /v2/space/{space_id}/tag`: `{tags: [{name, tag_fg, tag_bg}]}`;
- `GET /v2/list/{list_id}/member`: `{members: [{id, username, email, ...}]}`;
- `GET /v2/list/{list_id}/task`: `{tasks, last_page}`, 100 tasks a page, `page`
  "starts at 0". Query: `archived`, `include_markdown_description`, `subtasks`
  ("By default, subtasks are excluded"), `include_closed` ("By default, they are
  excluded"), `statuses`, `tags`, `assignees` (arrays, written `statuses[]=...` in
  the documentation's examples) and `date_updated_gt` ("Filter by date updated
  greater than Unix time in milliseconds");
- `GET /v2/task/{task_id}?include_markdown_description=true`: one task;
- `PUT /v2/task/{task_id}` with `{"status": "<name>"}` (checked on 2026-11-04):
  "Update a task by including one or more fields in the request body"; it
  answers the updated task, its `status` an object (`status`, `type`, ...). The
  page lists no error answers and does not say whether the name must match one
  of the list's statuses or in which case: the connector sends a name the list's
  statuses gave, as they gave it, and checks the answer.

A task carries `id` (a string), `name`, `markdown_description` (with
`include_markdown_description`), `description`, `status` (`status`, `type`),
`date_updated` (a string of Unix milliseconds), `archived`, `parent` (null or
the parent task's id), `url`, `list`, `folder`, `space`, `tags` and `assignees`.

Auth: "Authorization: {personal_token}", no prefix; personal tokens begin with
`pk_`. Rate limit: 100 requests per minute per token on the Free, Unlimited and
Business plans (more on others); above it the API answers 429. A client spends
at most `budget` requests: a browse request makes one client, and so does each
poll, which stays far under the limit; a 429 ends the poll and the next one goes on.

The token is never part of an error message.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import httpx2

API = "https://api.clickup.com/api"
BUDGET = 40  # requests per client (the API allows 100 per minute on most plans)
PAGE_SIZE = 100  # tasks per page of `GET /v2/list/{list_id}/task`

Params = list[tuple[str, str | int | float | bool | None]]


class ClickUpError(Exception):
    """The ClickUp API answered with an error, or could not be reached."""


class RateLimited(ClickUpError):
    """The API answered 429: over the plan's requests per minute."""


class BudgetSpent(ClickUpError):
    """This client made its `budget` requests; the next poll goes on."""


@dataclass(frozen=True)
class TaskPage:
    tasks: list[dict[str, Any]]
    last_page: bool


@dataclass(frozen=True)
class TaskFilter:
    """The filters of a task listing; empty sequences filter nothing."""

    statuses: Sequence[str] = ()
    tags: Sequence[str] = ()
    assignees: Sequence[str] = ()
    include_closed: bool = False


class ClickUpClient:
    """Reads a workspace's hierarchy and tasks. `transport` replaces the network
    (tests answer from fixtures)."""

    def __init__(
        self,
        token: str,
        transport: httpx2.BaseTransport | None = None,
        base_url: str = API,
        budget: int = BUDGET,
    ) -> None:
        headers = {"Authorization": token, "Content-Type": "application/json"}
        self.http = httpx2.Client(
            base_url=base_url, headers=headers, transport=transport, timeout=30.0
        )
        self.budget = budget
        self.requests = 0

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> ClickUpClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def remaining(self) -> int:
        return self.budget - self.requests

    def _get(self, path: str, params: Params | None = None) -> dict[str, Any]:
        return self._send("GET", path, params)

    def _send(
        self, method: str, path: str, params: Params | None = None, body: Any = None
    ) -> dict[str, Any]:
        if self.requests >= self.budget:
            raise BudgetSpent(f"{self.budget} requests made; the next poll goes on")
        self.requests += 1
        try:
            response = self.http.request(method, "/v2" + path, params=params or [], json=body)
        except httpx2.HTTPError as exc:
            raise ClickUpError(f"{method} {path}: {type(exc).__name__}") from None
        if response.status_code == 429:
            raise RateLimited(f"{method} {path} -> 429, over the plan's requests per minute")
        if response.status_code in (401, 403):
            raise ClickUpError(
                f"{method} {path} -> {response.status_code}: the ClickUp token was refused; "
                "set it again with `agatha clickup token`"
            )
        if response.status_code != 200:
            raise ClickUpError(f"{method} {path} -> {response.status_code}")
        found = response.json()
        if not isinstance(found, dict):
            raise ClickUpError(f"{method} {path} did not answer with an object")
        return found

    def _items(self, path: str, key: str, archived: bool = True) -> list[dict[str, Any]]:
        params: Params = [("archived", "false")] if archived else []
        found = self._get(path, params).get(key)
        if not isinstance(found, list):
            raise ClickUpError(f"GET {path} did not answer with `{key}`")
        return [item for item in found if isinstance(item, dict)]

    # -- hierarchy -----------------------------------------------------------------

    def workspaces(self) -> list[dict[str, Any]]:
        return self._items("/team", "teams", archived=False)

    def spaces(self, workspace: str) -> list[dict[str, Any]]:
        return self._items(f"/team/{_id(workspace)}/space", "spaces")

    def folders(self, space: str) -> list[dict[str, Any]]:
        return self._items(f"/space/{_id(space)}/folder", "folders")

    def folder_lists(self, folder: str) -> list[dict[str, Any]]:
        return self._items(f"/folder/{_id(folder)}/list", "lists")

    def folderless_lists(self, space: str) -> list[dict[str, Any]]:
        return self._items(f"/space/{_id(space)}/list", "lists")

    def list_info(self, list_id: str) -> dict[str, Any]:
        return self._get(f"/list/{_id(list_id)}")

    def tags(self, space: str) -> list[dict[str, Any]]:
        return self._items(f"/space/{_id(space)}/tag", "tags", archived=False)

    def members(self, list_id: str) -> list[dict[str, Any]]:
        return self._items(f"/list/{_id(list_id)}/member", "members", archived=False)

    # -- tasks ---------------------------------------------------------------------

    def tasks(
        self,
        list_id: str,
        page: int = 0,
        filters: TaskFilter | None = None,
        updated_after_ms: int | None = None,
    ) -> TaskPage:
        """One page of a list's tasks, subtasks included, with their markdown
        descriptions; only those updated after `updated_after_ms` when given."""
        f = filters or TaskFilter()
        params: Params = [
            ("page", str(page)),
            ("archived", "false"),
            ("subtasks", "true"),
            ("include_markdown_description", "true"),
            ("include_closed", "true" if f.include_closed else "false"),
        ]
        params += [("statuses[]", s) for s in f.statuses]
        params += [("tags[]", t) for t in f.tags]
        params += [("assignees[]", a) for a in f.assignees]
        if updated_after_ms is not None:
            params.append(("date_updated_gt", str(updated_after_ms)))
        path = f"/list/{_id(list_id)}/task"
        found = self._get(path, params)
        tasks = found.get("tasks")
        if not isinstance(tasks, list):
            raise ClickUpError(f"GET {path} did not answer with `tasks`")
        # Without `last_page`, a short page is the last one.
        last = found.get("last_page")
        last_page = bool(last) if isinstance(last, bool) else len(tasks) < PAGE_SIZE
        return TaskPage([t for t in tasks if isinstance(t, dict)], last_page)

    def task(self, task_id: str) -> dict[str, Any]:
        return self._get(f"/task/{_id(task_id)}", [("include_markdown_description", "true")])

    def set_status(self, task_id: str, status: str) -> dict[str, Any]:
        """Move the task to `status`, one of its list's: the task as ClickUp answers it."""
        return self._send("PUT", f"/task/{_id(task_id)}", body={"status": status})


def _id(value: str) -> str:
    """An id as a path segment: ClickUp ids are letters and digits."""
    text = str(value)
    if not text or not text.isalnum() or not text.isascii():
        raise ClickUpError(f"{text!r} is not a ClickUp id")
    return text
