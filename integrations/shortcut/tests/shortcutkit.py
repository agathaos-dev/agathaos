"""A Shortcut workspace answering the client's requests from a fixture (fixtures/README.md).

Tests never call the live API (CLAUDE.md). `Workspace` answers the endpoints the
client uses as the v3 documentation describes them, over the stories of a
fixture, and records every request. An unexpected request fails the test.
`serve` answers the same over HTTP on loopback, for the node's routes and a node
started as a process (the e2e test).
"""

from __future__ import annotations

import copy
import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx2
from agatha_shortcut import ShortcutClient

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "test-token-not-a-secret"


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


class Workspace:
    """Stories of a fixture; `labels_semantics` says what `PUT labels` does with them:
    `replace` the story's labels, or `merge` (add to them)."""

    def __init__(
        self, name: str | Path = "workspace.json", labels_semantics: str | None = None
    ) -> None:
        doc = json.loads((FIXTURES / name).read_text(encoding="utf-8"))  # a Path stays itself
        self.synthetic: bool = doc["synthetic"]
        self.stories: dict[int, dict[str, Any]] = {s["id"]: s for s in doc["stories"]}
        self.workspace: dict[str, Any] = doc.get("workspace", {})
        self.labels_semantics = labels_semantics or doc["labels_semantics"]
        assert self.labels_semantics in ("replace", "merge"), "pass labels_semantics"
        self.requests: list[httpx2.Request] = []
        self.answers: list[int] = []  # statuses to answer before the workspace does (429, ...)
        self.next_label_id = 9100
        self.clock = _time("2026-10-26T09:00:00Z")

    # -- what a person does in Shortcut ------------------------------------------

    def edit(self, story_id: int, **fields: Any) -> None:
        """Change a story as its web app would: `updated_at` moves on."""
        self.stories[story_id].update(fields)
        self._touch(self.stories[story_id])

    def _touch(self, story: dict[str, Any]) -> None:
        self.clock += timedelta(minutes=1)
        story["updated_at"] = self.clock.strftime("%Y-%m-%dT%H:%M:%SZ")

    def labels_of(self, story_id: int) -> list[str]:
        return [label["name"] for label in self.stories[story_id]["labels"]]

    # -- the API ------------------------------------------------------------------

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.headers["shortcut-token"] != TOKEN:  # a missing header fails the test
            return httpx2.Response(401, json={"message": "Unauthorized"})
        if self.answers:
            return httpx2.Response(self.answers.pop(0), json={"message": "Too Many Requests"})
        path = request.url.path
        params = dict(request.url.params)
        if request.method == "POST" and path == "/api/v3/stories/search":
            return httpx2.Response(201, json=self._search(json.loads(request.content)))
        if request.method == "GET" and path == "/api/v3/search/stories":
            return httpx2.Response(200, json=self._full_text(params))
        listed = {
            "/api/v3/member": "member",
            "/api/v3/groups": "groups",
            "/api/v3/epics": "epics",
            "/api/v3/iterations": "iterations",
            "/api/v3/workflows": "workflows",
            "/api/v3/labels": "labels",
            "/api/v3/members": "members",
        }
        if request.method == "GET" and path in listed:
            found = copy.deepcopy(self.workspace[listed[path]])
            if path == "/api/v3/groups" and params.get("archived") == "false":
                found = [g for g in found if not g["archived"]]
            return httpx2.Response(200, json=found)
        if path.startswith("/api/v3/stories/"):
            story = self.stories.get(int(path.rsplit("/", 1)[1]))
            if story is None:
                return httpx2.Response(404)
            if request.method == "GET":
                return httpx2.Response(200, json=story)
            if request.method == "PUT":
                self._put(story, json.loads(request.content))
                return httpx2.Response(200, json=story)
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    def _state_type(self, state_id: Any) -> str | None:
        for workflow in self.workspace.get("workflows", []):
            for state in workflow["states"]:
                if state["id"] == state_id:
                    return str(state["type"])
        return None

    def _matches(self, story: dict[str, Any], body: dict[str, Any]) -> bool:
        """`SearchStories`: each filter given narrows the stories (an array is "may be
        associated with" any of its values)."""
        since = body.get("updated_at_start")
        checks = [
            ("epic_ids", story.get("epic_id") in body.get("epic_ids", [])),
            ("group_ids", story.get("group_id") in body.get("group_ids", [])),
            ("iteration_ids", story.get("iteration_id") in body.get("iteration_ids", [])),
            ("workflow_state_id", story.get("workflow_state_id") == body.get("workflow_state_id")),
            (
                "workflow_state_types",
                self._state_type(story.get("workflow_state_id"))
                in body.get("workflow_state_types", []),
            ),
            (
                "label_name",
                body.get("label_name") in [label["name"] for label in story["labels"]],
            ),
            ("owner_ids", bool(set(story.get("owner_ids", [])) & set(body.get("owner_ids", [])))),
            ("archived", story["archived"] == body.get("archived")),
            (
                "updated_at_start",
                since is not None and _time(story["updated_at"]) >= _time(str(since)),
            ),
        ]
        return all(ok for name, ok in checks if name in body)

    def _search(self, body: dict[str, Any]) -> list[dict[str, Any]]:
        found = []
        for story in self.stories.values():
            if not self._matches(story, body):
                continue
            slim = copy.deepcopy(story)
            if not body.get("includes_description"):
                slim.pop("description", None)
            found.append(slim)
        return found

    def _full_text(self, params: dict[str, str]) -> dict[str, Any]:
        """`GET /search/stories`: here a case-insensitive match of every word of the
        query in the name or description (Shortcut ranks; the fixture keeps id
        order), `page_size` a page, `next` an offset token of this fake."""
        words = params["query"].lower().split()
        hits = [
            s
            for s in sorted(self.stories.values(), key=lambda s: s["id"])
            if all(w in (s["name"] + " " + s.get("description", "")).lower() for w in words)
        ]
        size = int(params["page_size"])
        start = int(params.get("next", "0"))
        page = [copy.deepcopy(s) for s in hits[start : start + size]]
        if params.get("detail") == "slim":
            for story in page:
                story.pop("description", None)
        following = None
        if start + size < len(hits):
            query = urlencode({**params, "next": str(start + size)})
            following = f"/api/v3/search/stories?{query}"
        return {"data": page, "total": len(hits), "next": following}

    def _put(self, story: dict[str, Any], body: dict[str, Any]) -> None:
        assert set(body) == {"labels"}, body
        by_name = {label["name"]: label for label in story["labels"]}
        sent = []
        for params in body["labels"]:
            label = by_name.get(params["name"])
            if label is None:
                self.next_label_id += 1
                label = {"entity_type": "label", "id": self.next_label_id, "name": params["name"]}
            sent.append(label)
        if self.labels_semantics == "replace":
            story["labels"] = sent
        else:
            story["labels"] = story["labels"] + [s for s in sent if s["name"] not in by_name]
        story["label_ids"] = [label["id"] for label in story["labels"]]
        self._touch(story)

    def client(self, budget: int = 100) -> ShortcutClient:
        return ShortcutClient(TOKEN, transport=httpx2.MockTransport(self.handle), budget=budget)

    @contextmanager
    def serve(self) -> Iterator[str]:
        """The workspace on http://127.0.0.1:<port>, until the block ends."""
        workspace = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                request = httpx2.Request(
                    self.command,
                    f"http://shortcut.test{self.path}",
                    headers=dict(self.headers.items()),
                    content=self.rfile.read(length),
                )
                try:
                    response = workspace.handle(request)
                    status, data = response.status_code, response.content
                except AssertionError as exc:  # an unexpected request: a 418 the test sees
                    status, data = 418, json.dumps({"message": str(exc)}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = do_PUT = _answer  # noqa: N815 (http.server's names)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()
            server.server_close()


__all__ = ["FIXTURES", "TOKEN", "Workspace"]
