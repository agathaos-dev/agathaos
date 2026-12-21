"""Shortcut REST API v3 client for the tracker connector (docs/decisions/0123).

Endpoints, as documented on 2026-10-27 at https://developer.shortcut.com/api/rest/v3
(its OpenAPI description `shortcut.openapi.json`, server `https://api.app.shortcut.com`):

- `POST /api/v3/stories/search`, body `SearchStories` (`epic_ids`,
  `updated_at_start`: "Stories should have been updated on or after this date",
  `includes_description`: "Whether to include the story description in the
  response"); 201 with an array of `StorySlim`. The endpoint takes no page
  parameters and its answer has no next page;
- `GET /api/v3/stories/{story-public-id}`; 200 with a `Story`;
- `PUT /api/v3/stories/{story-public-id}`, body `UpdateStory`, whose `labels` is
  "An array of labels attached to the story" of `CreateLabelParams` (`name`
  required); 200 with the `Story`. Whether `labels` replaces the story's labels
  or adds to them is not documented: the caller sends the whole set and checks
  the story the API answers with (`agatha_shortcut.labels.check_relabel`).

The picker of Settings > Integrations (docs/decisions/0192) also reads, as
documented on 2026-11-04:

- `GET /api/v3/member` (`MemberInfo`, whose `workspace2.name` names the token's
  workspace: a token belongs to one workspace);
- `GET /api/v3/groups?archived=false` (a group "maps to a Team within the
  Shortcut Product"), `GET /api/v3/epics`, `GET /api/v3/iterations`,
  `GET /api/v3/workflows` (each `Workflow`'s `states`, of type `unstarted`,
  `started` or `done`), `GET /api/v3/labels?slim=true` and
  `GET /api/v3/members?disabled=false`; each answers an array;
- `POST /api/v3/stories/search` with any `SearchStories` filter (`group_ids`,
  `iteration_ids`, `workflow_state_id`, `workflow_state_types`, `label_name`,
  `owner_ids`, `archived`), and `GET /api/v3/search/stories?query=&page_size=&detail=slim`
  (full text, a page at a time: `StorySearchResults` with `data`, `total` and
  `next`, "the URL path and query string for the next page", whose `next`
  parameter the client sends back).

Auth is the `Shortcut-Token` header. "The Shortcut REST API limits requests to
200 per minute"; above it the API answers 429. A client spends at most `budget`
requests; the connector polls every few minutes and makes one client per poll,
so it stays under the limit, and a 429 ends the poll: the next one goes on from
where it stopped.

The token is never part of an error message.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx2

API = "https://api.app.shortcut.com"
BUDGET = 100  # requests per poll (the API allows 200 per minute)


class ShortcutError(Exception):
    """The Shortcut API answered with an error, or could not be reached."""


class RateLimited(ShortcutError):
    """The API answered 429: over 200 requests per minute."""


class BudgetSpent(ShortcutError):
    """This client made its `budget` requests; the next poll goes on."""


class ShortcutClient:
    """Reads stories of epics and writes a story's labels. `transport` replaces the
    network (tests answer from recorded fixtures)."""

    def __init__(
        self,
        token: str,
        transport: httpx2.BaseTransport | None = None,
        base_url: str = API,
        budget: int = BUDGET,
    ) -> None:
        headers = {"Shortcut-Token": token, "Content-Type": "application/json"}
        self.http = httpx2.Client(
            base_url=base_url, headers=headers, transport=transport, timeout=30.0
        )
        self.budget = budget
        self.requests = 0

    def close(self) -> None:
        self.http.close()

    def __enter__(self) -> ShortcutClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def remaining(self) -> int:
        return self.budget - self.requests

    def _call(
        self,
        method: str,
        path: str,
        body: Any = None,
        ok: tuple[int, ...] = (200,),
        params: dict[str, Any] | None = None,
    ) -> Any:
        if self.requests >= self.budget:
            raise BudgetSpent(f"{self.budget} requests made; the next poll goes on")
        self.requests += 1
        try:
            response = self.http.request(method, path, json=body, params=params)
        except httpx2.HTTPError as exc:
            raise ShortcutError(f"{method} {path}: {type(exc).__name__}") from None
        if response.status_code == 429:
            raise RateLimited(f"{method} {path} -> 429, over 200 requests per minute")
        if response.status_code in (401, 403):
            raise ShortcutError(
                f"{method} {path} -> {response.status_code}: the Shortcut token was refused; "
                "set it again with `agatha shortcut token`"
            )
        if response.status_code not in ok:
            raise ShortcutError(f"{method} {path} -> {response.status_code}")
        return response.json()

    def search_stories(self, epic_id: int, updated_since: str | None) -> list[dict[str, Any]]:
        """The stories of an epic updated at or after `updated_since` (ISO 8601; all
        of them when None), with their descriptions."""
        body: dict[str, Any] = {"epic_ids": [epic_id], "includes_description": True}
        if updated_since is not None:
            body["updated_at_start"] = updated_since
        found = self._call("POST", "/api/v3/stories/search", body, ok=(200, 201))
        if not isinstance(found, list):
            raise ShortcutError("POST /api/v3/stories/search did not answer with a list")
        return [s for s in found if isinstance(s, dict)]

    def query_stories(self, filters: dict[str, Any]) -> list[dict[str, Any]]:
        """`POST /stories/search` with `filters` (`SearchStories` fields), no
        description: the picker's listing of a team, an epic or an iteration, and the
        poll's stories updated since a time (`updated_at_start`, with descriptions)."""
        found = self._call("POST", "/api/v3/stories/search", filters, ok=(200, 201))
        if not isinstance(found, list):
            raise ShortcutError("POST /api/v3/stories/search did not answer with a list")
        return [s for s in found if isinstance(s, dict)]

    def search(
        self, query: str, page_size: int, next_token: str | None = None
    ) -> tuple[list[dict[str, Any]], str | None]:
        """A page of the full-text story search, and the token of the next page."""
        params: dict[str, Any] = {"query": query, "page_size": page_size, "detail": "slim"}
        if next_token:
            params["next"] = next_token
        found = self._call("GET", "/api/v3/search/stories", params=params)
        if not isinstance(found, dict) or not isinstance(found.get("data"), list):
            raise ShortcutError("GET /api/v3/search/stories did not answer with results")
        following = found.get("next")
        token = None
        if isinstance(following, str) and following:
            token = next(iter(parse_qs(urlsplit(following).query).get("next", [])), None)
        return [s for s in found["data"] if isinstance(s, dict)], token

    def _array(self, path: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        found = self._call("GET", path, params=params)
        if not isinstance(found, list):
            raise ShortcutError(f"GET {path} did not answer with a list")
        return [item for item in found if isinstance(item, dict)]

    def member(self) -> dict[str, Any]:
        """The token's member, with its workspace (`workspace2`)."""
        found = self._call("GET", "/api/v3/member")
        if not isinstance(found, dict):
            raise ShortcutError("GET /api/v3/member did not answer with a member")
        return found

    def groups(self) -> list[dict[str, Any]]:
        return self._array("/api/v3/groups", {"archived": "false"})

    def epics(self) -> list[dict[str, Any]]:
        return self._array("/api/v3/epics")

    def iterations(self) -> list[dict[str, Any]]:
        return self._array("/api/v3/iterations")

    def workflows(self) -> list[dict[str, Any]]:
        return self._array("/api/v3/workflows")

    def labels(self) -> list[dict[str, Any]]:
        return self._array("/api/v3/labels", {"slim": "true"})

    def members(self) -> list[dict[str, Any]]:
        return self._array("/api/v3/members", {"disabled": "false"})

    def story(self, story_id: int) -> dict[str, Any]:
        found = self._call("GET", f"/api/v3/stories/{story_id}")
        if not isinstance(found, dict):
            raise ShortcutError(f"GET /api/v3/stories/{story_id} did not answer with a story")
        return found

    def set_labels(self, story_id: int, names: list[str]) -> dict[str, Any]:
        """Send `names` as the story's `labels`; the story as the API answers it."""
        body = {"labels": [{"name": name} for name in names]}
        found = self._call("PUT", f"/api/v3/stories/{story_id}", body)
        if not isinstance(found, dict):
            raise ShortcutError(f"PUT /api/v3/stories/{story_id} did not answer with a story")
        return found
