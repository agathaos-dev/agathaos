"""GitHub REST API client for ingestion (docs/decisions/0032).

Endpoints, as documented for API version 2022-11-28
(https://docs.github.com/en/rest?apiVersion=2022-11-28):

- `GET /repos/{owner}/{repo}/pulls` (state, sort, direction, per_page <= 100, page);
- `GET /repos/{owner}/{repo}/pulls/{pull_number}/commits` (at most 250 commits);
- `GET /repos/{owner}/{repo}/pulls/{pull_number}/reviews` (per_page, page), in
  chronological order;
- `GET /repos/{owner}/{repo}/actions/runs` (created, per_page, page), an object
  with `total_count` and `workflow_runs`. A search filtered by actor, branch,
  check_suite_id, created, event, head_sha or status returns at most 1,000 results,
  so a listing by creation date is split into date windows (`created=A..B`, both
  ends inclusive, to the second) that stay under that cap.

Pages follow the `Link` header (`rel="next"`). The first page of a listing is
requested with `If-None-Match` when an ETag is known; a 304 means nothing
changed and costs no rate limit.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator, MutableMapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx2

from agatha_node import __version__

API_VERSION = "2022-11-28"
PER_PAGE = 100
RESULT_CAP = 1000  # results of a filtered workflow runs listing
_SECOND = timedelta(seconds=1)
_NEXT = re.compile(r'<([^>]+)>;\s*rel="next"')


class GitHubError(Exception):
    """The GitHub API answered with an error."""


def api_base(host: str) -> str:
    """REST API root for github.com or a GitHub Enterprise Server host."""
    return "https://api.github.com" if host == "github.com" else f"https://{host}/api/v3"


def split_slug(slug: str) -> tuple[str, str, str]:
    """`host/owner/name` -> (host, owner, name). Raises ValueError."""
    parts = slug.split("/")
    if len(parts) != 3 or not all(parts):
        raise ValueError(f"{slug} is not host/owner/name")
    return parts[0], parts[1], parts[2]


def token_from_environment() -> str | None:
    """`GITHUB_TOKEN`, else the file `GITHUB_TOKEN_FILE` names (a container secret,
    docs/decisions/0140), else `gh auth token` when the GitHub CLI is installed."""
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        return token
    token_file = os.environ.get("GITHUB_TOKEN_FILE")
    if token_file:
        return Path(token_file).read_text(encoding="utf-8").strip() or None
    gh = shutil.which("gh")
    if gh is None:
        return None
    result = subprocess.run([gh, "auth", "token"], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


class GitHubClient:
    """Reads one host's REST API. `etags` persists ETags between runs."""

    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        transport: httpx2.BaseTransport | None = None,
        etags: MutableMapping[str, str] | None = None,
    ) -> None:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": f"agathaos/{__version__}",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx2.Client(
            base_url=base_url, headers=headers, transport=transport, timeout=30.0
        )
        self.etags: MutableMapping[str, str] = {} if etags is None else etags

    def close(self) -> None:
        self.http.close()

    def _get(
        self, url: str, params: dict[str, Any] | None, etag_key: str | None
    ) -> httpx2.Response:
        headers = {}
        if etag_key is not None and etag_key in self.etags:
            headers["If-None-Match"] = self.etags[etag_key]
        response = self.http.get(url, params=params, headers=headers)
        if response.status_code == 304:
            return response
        if response.status_code != 200:
            raise GitHubError(f"GET {response.request.url} -> {response.status_code}")
        if etag_key is not None and "etag" in response.headers:
            self.etags[etag_key] = response.headers["etag"]
        return response

    def pages(
        self, path: str, params: dict[str, Any], *, conditional: bool = False
    ) -> Iterator[Any]:
        """Each page's JSON; nothing when the first page is unchanged (304)."""
        etag_key = f"{path}?{sorted(params.items())}" if conditional else None
        response = self._get(path, params, etag_key)
        if response.status_code == 304:
            return
        yield from self._follow(response)

    def _follow(self, response: httpx2.Response) -> Iterator[Any]:
        """The JSON of `response` and of the pages its `Link` header leads to."""
        while True:
            yield response.json()
            match = _NEXT.search(response.headers.get("link", ""))
            if match is None:
                return
            response = self._get(match.group(1), None, None)

    def pulls(self, owner: str, name: str, *, conditional: bool = True) -> Iterator[dict[str, Any]]:
        """Pull requests, most recently updated first; nothing when `conditional` and
        the first page is unchanged since the last listing."""
        params = {"state": "all", "sort": "updated", "direction": "desc", "per_page": PER_PAGE}
        path = f"/repos/{owner}/{name}/pulls"
        for page in self.pages(path, params, conditional=conditional):
            yield from page

    def pull_commits(self, owner: str, name: str, number: int) -> list[dict[str, Any]]:
        commits: list[dict[str, Any]] = []
        path = f"/repos/{owner}/{name}/pulls/{number}/commits"
        for page in self.pages(path, {"per_page": PER_PAGE}):
            commits.extend(page)
        return commits

    def pull_reviews(self, owner: str, name: str, number: int) -> list[dict[str, Any]]:
        """Reviews of a pull request, oldest first."""
        reviews: list[dict[str, Any]] = []
        path = f"/repos/{owner}/{name}/pulls/{number}/reviews"
        for page in self.pages(path, {"per_page": PER_PAGE}):
            reviews.extend(page)
        return reviews

    def runs(self, owner: str, name: str, created_since: str | None) -> Iterator[dict[str, Any]]:
        """Workflow runs created at or after `created_since` (an ISO 8601 UTC time),
        each once, newest first by window.

        A listing filtered by `created` stops at `RESULT_CAP` runs. When the first
        listing reaches it, the period from `created_since` to its newest run is
        listed again in windows, halving a window that reaches the cap. A run created
        after that newest one is listed by the next cycle, whose cursor is at most it.
        """
        path = f"/repos/{owner}/{name}/actions/runs"
        if not created_since:
            for page in self.pages(path, {"per_page": PER_PAGE}):
                yield from page["workflow_runs"]
            return
        response = self._get(path, {"per_page": PER_PAGE, "created": f">={created_since}"}, None)
        first = response.json()
        if int(first["total_count"]) < RESULT_CAP or not first["workflow_runs"]:
            for page in self._follow(response):
                yield from page["workflow_runs"]
            return
        # The listing is newest first: its first run bounds the period.
        newest = max(str(run["created_at"]) for run in first["workflow_runs"])
        yield from self._runs_between(path, _utc(created_since), _utc(newest))

    def _runs_between(self, path: str, start: datetime, end: datetime) -> Iterator[dict[str, Any]]:
        """Runs created from `start` to `end`, both included; a window that reaches
        the cap is halved, down to one second, which is listed as it is."""
        window = f"{_iso(start)}..{_iso(end)}"
        response = self._get(path, {"per_page": PER_PAGE, "created": window}, None)
        if int(response.json()["total_count"]) >= RESULT_CAP and start < end:
            middle = start + (end - start) // 2 // _SECOND * _SECOND
            yield from self._runs_between(path, middle + _SECOND, end)
            yield from self._runs_between(path, start, middle)
            return
        for page in self._follow(response):
            yield from page["workflow_runs"]

    def commit_runs(self, owner: str, name: str, sha: str) -> Iterator[dict[str, Any]]:
        """Workflow runs of one commit (`head_sha`), each in its latest attempt; nothing
        when unchanged since the last listing: a conditional request answered 304 does
        not count against an authorized client's primary rate limit. Filtered by
        `head_sha`, the listing also stops at `RESULT_CAP`; one commit does not have
        that many runs, so it is not split."""
        params: dict[str, Any] = {"head_sha": sha, "per_page": PER_PAGE}
        path = f"/repos/{owner}/{name}/actions/runs"
        for page in self.pages(path, params, conditional=True):
            yield from page["workflow_runs"]


def _utc(text: str) -> datetime:
    """An ISO 8601 UTC time (`...Z`), to the second."""
    return datetime.fromisoformat(text).astimezone(UTC).replace(microsecond=0)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


ClientFactory = Callable[[str, MutableMapping[str, str]], GitHubClient]


def make_client(host: str, etags: MutableMapping[str, str]) -> GitHubClient:
    """The client used by `agatha ingest`: token from the environment or `gh`."""
    return GitHubClient(api_base(host), token_from_environment(), etags=etags)
