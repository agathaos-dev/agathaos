"""Recording a real ClickUp list as a test fixture (`agatha clickup record`).

The fixtures in `tests/fixtures` are synthetic, shaped from the API v2
documentation, until someone records a real workspace. A recording has the same
format: the workspace, its spaces, folders and lists down to one list, that
list's statuses, tags and members, and its tasks as `GET /v2/list/{id}/task`
answers them (closed tasks and subtasks included, every page), trimmed to the
fields the connector reads, with `"synthetic": false`.

The recording also settles what the documentation leaves open:
- `statuses_param`: whether the array filters are read as `statuses[]=` (the
  documentation's examples) or `statuses=` (the OpenAPI parameter name): the
  list is asked for its first status both ways and the counts compared;
- `date_updated_gt`: whether that filter is exclusive, asked with the latest
  `date_updated` of the list.

No header is recorded, and a recording that contains the token is refused.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from agatha_clickup.client import ClickUpClient, TaskFilter

TASK_FIELDS = (
    "id",
    "custom_id",
    "name",
    "markdown_description",
    "description",
    "status",
    "date_updated",
    "date_closed",
    "archived",
    "parent",
    "url",
    "list",
    "folder",
    "space",
    "tags",
    "assignees",
)
STATUS_FIELDS = ("status", "type", "orderindex", "color")
NAMED_FIELDS = ("id", "name")
ASSIGNEE_FIELDS = ("id", "username", "email")
PAGES_MAX = 20


class RecordingRefused(Exception):
    """The recording would carry the token."""


def _pick(item: Any, fields: tuple[str, ...]) -> Any:
    return {k: item[k] for k in fields if k in item} if isinstance(item, dict) else item


def trim_task(task: Mapping[str, Any]) -> dict[str, Any]:
    trimmed = {k: task[k] for k in TASK_FIELDS if k in task}
    trimmed["status"] = _pick(trimmed.get("status"), STATUS_FIELDS)
    for key in ("list", "folder", "space"):
        if key in trimmed:
            trimmed[key] = _pick(trimmed[key], NAMED_FIELDS)
    if isinstance(trimmed.get("tags"), list):
        trimmed["tags"] = [_pick(t, ("name",)) for t in trimmed["tags"]]
    if isinstance(trimmed.get("assignees"), list):
        trimmed["assignees"] = [_pick(a, ASSIGNEE_FIELDS) for a in trimmed["assignees"]]
    return trimmed


def _lists(found: list[dict[str, Any]]) -> list[Any]:
    return [_pick(x, NAMED_FIELDS) for x in found]


def _all_tasks(client: ClickUpClient, list_id: str, filters: TaskFilter) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for page in range(PAGES_MAX):
        answered = client.tasks(list_id, page, filters)
        found += answered.tasks
        if answered.last_page:
            break
    return found


def record_list(
    client: ClickUpClient, workspace: str, space: str, list_id: str, recorded_at: str
) -> dict[str, Any]:
    """A fixture of one list of `space` in `workspace`, with the hierarchy above it."""
    every = TaskFilter(include_closed=True)
    tasks = _all_tasks(client, list_id, every)
    info = client.list_info(list_id)
    statuses = [_pick(s, STATUS_FIELDS) for s in info.get("statuses", []) if isinstance(s, dict)]
    folders = client.folders(space)
    doc: dict[str, Any] = {
        "synthetic": False,
        "recorded_at": recorded_at,
        "workspaces": [_pick(w, NAMED_FIELDS) for w in client.workspaces()],
        "workspace": workspace,
        "spaces": [_pick(s, NAMED_FIELDS) for s in client.spaces(workspace)],
        "space": space,
        "folders": [
            {**_pick(f, NAMED_FIELDS), "lists": _lists(client.folder_lists(f["id"]))}
            for f in folders
        ],
        "folderless_lists": [_pick(x, NAMED_FIELDS) for x in client.folderless_lists(space)],
        "list": list_id,
        "statuses": statuses,
        "tags": [_pick(t, ("name",)) for t in client.tags(space)],
        "members": [_pick(m, ASSIGNEE_FIELDS) for m in client.members(list_id)],
        "tasks": [trim_task(t) for t in sorted(tasks, key=lambda t: str(t["id"]))],
    }
    doc["probes"] = probes(client, list_id, statuses, tasks)
    return doc


def probes(
    client: ClickUpClient,
    list_id: str,
    statuses: list[Any],
    tasks: list[dict[str, Any]],
) -> dict[str, Any]:
    """What the documentation leaves open (module docstring), asked of the live API."""
    found: dict[str, Any] = {}
    if statuses and isinstance(statuses[0], dict):
        name = str(statuses[0].get("status", ""))
        bracketed = client.tasks(list_id, 0, TaskFilter(statuses=[name], include_closed=True))
        plain = client.http.get(
            f"/v2/list/{list_id}/task",
            params=[("statuses", name), ("include_closed", "true"), ("subtasks", "true")],
        )
        client.requests += 1
        plain_count = len(plain.json().get("tasks", [])) if plain.status_code == 200 else None
        found["statuses_param"] = {
            "status": name,
            "bracketed_count": len(bracketed.tasks),
            "plain_count": plain_count,
        }
    times = [int(t["date_updated"]) for t in tasks if str(t.get("date_updated", "")).isdigit()]
    if times:
        latest = max(times)
        after = client.tasks(list_id, 0, TaskFilter(include_closed=True), updated_after_ms=latest)
        found["date_updated_gt"] = {
            "latest": latest,
            "answered": len(after.tasks),
            "exclusive": not any(int(t.get("date_updated", 0)) == latest for t in after.tasks),
        }
    return found


def dumps(doc: Mapping[str, Any], token: str) -> str:
    """The recording as fixture text. Raises RecordingRefused if the token is in it."""
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if token and token in text:
        raise RecordingRefused("the recording contains the ClickUp token; nothing written")
    return text
