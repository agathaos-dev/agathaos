"""A ClickUp workspace answering the client's requests from a fixture (fixtures/README.md).

Tests never call the live API (CLAUDE.md). `Workspace` answers the endpoints the
client uses as the v2 documentation describes them, over the fixture, and
records every request. An unexpected request fails the test. `serve` answers the
same over HTTP on loopback, for a node started as a process (the e2e test).
"""

from __future__ import annotations

import copy
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import httpx2
from agatha_clickup import PAGE_SIZE, ClickUpClient

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "pk_test_token_not_a_secret"


@dataclass(frozen=True)
class Seen:
    """A request the workspace answered: its path and query, as sent."""

    method: str
    path: str
    query: list[tuple[str, str]]
    token: str
    body: Any = None

    def param(self, name: str) -> list[str]:
        return [v for k, v in self.query if k == name]


class Workspace:
    def __init__(self, name: str = "workspace.json") -> None:
        doc = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        self.synthetic: bool = doc["synthetic"]
        self.doc = doc
        self.tasks: dict[str, dict[str, Any]] = {t["id"]: t for t in doc["tasks"]}
        generated = doc.get("generated")
        if generated:
            for i in range(int(generated["count"])):
                task_id = f"9g{i:03d}"
                self.tasks[task_id] = {
                    "id": task_id,
                    "name": f"Backlog item {i}",
                    "markdown_description": "",
                    "description": "",
                    "status": {"status": "to do", "type": "open"},
                    "date_updated": str(1793000000000 + i),
                    "archived": False,
                    "parent": None,
                    "url": f"https://app.clickup.com/t/{task_id}",
                    "list": {"id": generated["list"], "name": "Backlog"},
                    "space": {"id": "7001"},
                    "tags": [],
                    "assignees": [],
                }
        self.seen: list[Seen] = []
        self.answers: list[int] = []  # statuses to answer before the workspace does (429, ...)
        self.clock = 1793800000000

    # -- what a person does in ClickUp ---------------------------------------------

    def edit(self, task_id: str, **fields: Any) -> None:
        """Change a task as ClickUp's app would: `date_updated` moves on."""
        task = self.tasks[task_id]
        if "markdown_description" in fields:
            fields.setdefault("description", fields["markdown_description"])
        task.update(fields)
        self.clock += 60_000
        task["date_updated"] = str(self.clock)

    # -- the API --------------------------------------------------------------------

    def answer(
        self,
        method: str,
        path: str,
        query: list[tuple[str, str]],
        token: str,
        body: Any = None,
    ) -> tuple[int, Any]:
        self.seen.append(Seen(method, path, query, token, body))
        if token != TOKEN:
            return 401, {"err": "Token invalid", "ECODE": "OAUTH_025"}
        if self.answers:
            return self.answers.pop(0), {"err": "Rate limit reached"}
        parts = path.removeprefix("/api/v2/").split("/")
        if method == "PUT":
            match parts:
                case ["task", task_id] if isinstance(body, dict):
                    return self._update(task_id, body)
            raise AssertionError(f"unexpected {method} {path}")
        assert method == "GET", f"unexpected {method} {path}"
        d = self.doc
        q = dict(query)
        match parts:
            case ["team"]:
                return 200, {"teams": d["workspaces"]}
            case ["team", workspace, "space"]:
                return 200, {"spaces": d["spaces"].get(workspace, [])}
            case ["space", space, "folder"]:
                return 200, {"folders": d["folders"].get(space, [])}
            case ["folder", folder, "list"]:
                return 200, {"lists": d["folder_lists"].get(folder, [])}
            case ["space", space, "list"]:
                return 200, {"lists": d["folderless_lists"].get(space, [])}
            case ["space", space, "tag"]:
                return 200, {"tags": d["tags"].get(space, [])}
            case ["list", list_id, "member"]:
                return 200, {"members": d["members"].get(list_id, [])}
            case ["list", list_id, "task"]:
                return 200, self._tasks(list_id, query)
            case ["list", list_id]:
                return 200, {"id": list_id, "statuses": d["statuses"].get(list_id, [])}
            case ["task", task_id]:
                task = self.tasks.get(task_id)
                if task is None:
                    return 404, {"err": "Task not found"}
                return 200, self._shown(task, q.get("include_markdown_description") == "true")
        raise AssertionError(f"unexpected request {method} {path}")

    def _update(self, task_id: str, body: dict[str, Any]) -> tuple[int, Any]:
        """Update Task with a `status`: the documentation lists no error answer, so an
        unknown task is 404 and a status its list does not have is 400, a guess the
        recording's probe replaces."""
        task = self.tasks.get(task_id)
        if task is None:
            return 404, {"err": "Task not found"}
        statuses = self.doc["statuses"].get(task["list"]["id"], [])
        wanted = str(body.get("status", ""))
        found = [s for s in statuses if s["status"].lower() == wanted.lower()]
        if not found:
            return 400, {"err": "Status does not exist", "ECODE": "ITEM_114"}
        self.edit(task_id, status={"status": found[0]["status"], "type": found[0]["type"]})
        return 200, self._shown(task, True)

    @staticmethod
    def _shown(task: dict[str, Any], markdown: bool) -> dict[str, Any]:
        shown = copy.deepcopy(task)
        if not markdown:
            shown.pop("markdown_description", None)
        return shown

    def _tasks(self, list_id: str, query: list[tuple[str, str]]) -> dict[str, Any]:
        q = dict(query)
        statuses = {v.lower() for k, v in query if k == "statuses[]"}
        tags = {v for k, v in query if k == "tags[]"}
        assignees = {v for k, v in query if k == "assignees[]"}
        since = int(q["date_updated_gt"]) if "date_updated_gt" in q else None
        found = []
        for task in sorted(self.tasks.values(), key=lambda t: t["id"]):
            if task["list"]["id"] != list_id:
                continue
            if task.get("archived") and q.get("archived") != "true":
                continue
            if task.get("parent") and q.get("subtasks") != "true":
                continue
            if task["status"]["type"] == "closed" and q.get("include_closed") != "true":
                continue
            if statuses and task["status"]["status"].lower() not in statuses:
                continue
            if tags and not tags & {t["name"] for t in task.get("tags", [])}:
                continue
            if assignees and not assignees & {str(a["id"]) for a in task.get("assignees", [])}:
                continue
            if since is not None and int(task["date_updated"]) <= since:
                continue
            found.append(self._shown(task, q.get("include_markdown_description") == "true"))
        page = int(q.get("page", "0"))
        chunk = found[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]
        return {"tasks": chunk, "last_page": (page + 1) * PAGE_SIZE >= len(found)}

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        status, body = self.answer(
            request.method,
            request.url.path,
            list(request.url.params.multi_items()),
            request.headers.get("authorization", ""),
            json.loads(request.content) if request.content else None,
        )
        return httpx2.Response(status, json=body)

    def client(self, budget: int = 40) -> ClickUpClient:
        return ClickUpClient(TOKEN, transport=httpx2.MockTransport(self.handle), budget=budget)

    def task_lists(self) -> list[str]:
        """The lists asked for their tasks, in order."""
        return [
            s.path.split("/")[4]
            for s in self.seen
            if s.path.endswith("/task") and "/list/" in s.path
        ]

    # -- over HTTP --------------------------------------------------------------------

    @contextmanager
    def serve(self) -> Iterator[str]:
        """The workspace on http://127.0.0.1:<port>/api, until the block ends."""
        workspace = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 (http.server's name)
                self._answer("GET")

            def do_PUT(self) -> None:  # noqa: N802
                self._answer("PUT")

            def _answer(self, method: str) -> None:
                url = urlsplit(self.path)
                length = int(self.headers.get("Content-Length") or 0)
                sent = self.rfile.read(length) if length else b""
                status, body = workspace.answer(
                    method,
                    url.path,
                    parse_qsl(url.query, keep_blank_values=True),
                    self.headers.get("Authorization", ""),
                    json.loads(sent) if sent else None,
                )
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}/api"
        finally:
            server.shutdown()
            server.server_close()


__all__ = ["FIXTURES", "TOKEN", "Seen", "Workspace"]
