"""CLA check (.github/cla/cla_check.py) against recorded GitHub payloads and a fake API."""

import base64
import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import cla_check
import pytest
from cla_check import Author, Config

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures" / "github"
REPO = "agathaos-dev/agathaos"
SERVER = "https://github.com"
CONFIG = Config.load(ROOT / ".github" / "cla" / "config.json")
CLA_SHA256 = hashlib.sha256((ROOT / "CLA.md").read_bytes()).hexdigest()

Json = dict[str, Any]


def fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def commits_by(*logins: str | None) -> list[Json]:
    """Commits from the recorded list whose author login is in `logins` (None = unlinked)."""
    commits: list[Json] = fixture("pulls_commits.json")
    return [c for c in commits if (c["author"] or {}).get("login") in logins]


def commit_by(login: str, user_id: int) -> Json:
    commit = copy.deepcopy(commits_by("ana-dev")[0])
    commit["author"] = {"login": login, "id": user_id, "type": "User"}
    return commit


def comment_event(body: str | None = None, user: Json | None = None) -> Json:
    event: Json = fixture("issue_comment.created.json")
    if body is not None:
        event["comment"]["body"] = body
    if user is not None:
        event["comment"]["user"] = user
    return event


class FakeGitHub:
    """In-memory stand-in for the REST endpoints the check uses."""

    def __init__(self, commits: list[Json]) -> None:
        self.commits = commits
        self.pull: Json = fixture("pull.json")
        self.branches: set[str] = set()
        self.files: dict[str, tuple[str, str]] = {}
        self.comments: list[Json] = []
        self.statuses: list[Json] = []
        self.conflicts_left = 0
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, path: str, body: Json | None = None) -> Any:
        self.calls.append((method, path))
        url = urlsplit(path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        prefix = f"/repos/{REPO}"
        assert url.path.startswith(prefix), path
        route = url.path.removeprefix(prefix)

        if method == "GET" and route == "/pulls/12":
            return self.pull
        if method == "GET" and route == "/pulls/12/commits":
            return self._page(self.commits, query)
        if method == "GET" and route.startswith("/contents/"):
            name = route.removeprefix("/contents/")
            if query["ref"] not in self.branches or name not in self.files:
                raise cla_check.NotFound(path)
            text, sha = self.files[name]
            return {"content": base64.b64encode(text.encode()).decode(), "sha": sha}
        if method == "PUT" and route.startswith("/contents/"):
            assert body is not None
            return self._put(route.removeprefix("/contents/"), body, path)
        if method == "GET" and route.startswith("/git/ref/heads/"):
            if route.removeprefix("/git/ref/heads/") not in self.branches:
                raise cla_check.NotFound(path)
            return {"ref": route.removeprefix("/git/")}
        if method == "POST" and route == "/git/trees":
            return {"sha": "tree-1"}
        if method == "POST" and route == "/git/commits":
            assert body is not None and body["parents"] == [], "signatures branch must be orphan"
            return {"sha": "commit-1"}
        if method == "POST" and route == "/git/refs":
            assert body is not None
            self.branches.add(body["ref"].removeprefix("refs/heads/"))
            return {"ref": body["ref"]}
        if method == "POST" and route.startswith("/statuses/"):
            assert body is not None
            self.statuses.append({"sha": route.removeprefix("/statuses/"), **body})
            return body
        if method == "GET" and route == "/issues/12/comments":
            return self._page(self.comments, query)
        if method == "POST" and route == "/issues/12/comments":
            assert body is not None
            self.comments.append({"id": len(self.comments) + 1, "body": body["body"]})
            return self.comments[-1]
        if method == "PATCH" and (m := re.fullmatch(r"/issues/comments/(\d+)", route)):
            assert body is not None
            (target,) = [c for c in self.comments if c["id"] == int(m.group(1))]
            target["body"] = body["body"]
            return target
        raise AssertionError(f"unexpected request {method} {path}")

    def _page(self, items: list[Json], query: dict[str, str]) -> list[Json]:
        size, page = int(query["per_page"]), int(query["page"])
        return items[(page - 1) * size : page * size]

    def _put(self, name: str, body: Json, path: str) -> Json:
        if body["branch"] not in self.branches:
            raise cla_check.NotFound(path)
        if self.conflicts_left:
            self.conflicts_left -= 1
            raise cla_check.Conflict(path)
        current = self.files.get(name)
        if current is not None and body.get("sha") != current[1]:
            raise cla_check.Conflict(path)
        text = base64.b64decode(body["content"]).decode()
        sha = hashlib.sha1(text.encode()).hexdigest()
        self.files[name] = (text, sha)
        return {"content": {"sha": sha}}

    def signatures(self) -> list[Json]:
        if CONFIG.file not in self.files:
            return []
        stored: list[Json] = json.loads(self.files[CONFIG.file][0])["signatures"]
        return stored

    def writes(self) -> int:
        return sum(1 for method, path in self.calls if method == "PUT" and "/contents/" in path)


def run(event_name: str, event: Json, api: FakeGitHub) -> int:
    return cla_check.run(event_name, event, api, CONFIG, REPO, CLA_SHA256, SERVER)


def opened() -> Json:
    event: Json = fixture("pull_request_target.opened.json")
    return event


# --------------------------------------------------------------------------


def test_commit_authors_are_distinct_and_ignore_co_authors() -> None:
    authors = cla_check.commit_authors(fixture("pulls_commits.json"))
    assert [a.label for a in authors] == [
        "@ana-dev",
        "Carla <carla@laptop.local>",
        "@dependabot[bot]",
    ]


def test_allowlist_matches_owner_and_bots_only() -> None:
    def author(login: str | None) -> Author:
        return Author(login, None if login is None else 1, "n", "e@example.com")

    assert cla_check.is_allowlisted(author("radix1001"), CONFIG.allowlist)
    assert cla_check.is_allowlisted(author("dependabot[bot]"), CONFIG.allowlist)
    assert not cla_check.is_allowlisted(author("ana-dev"), CONFIG.allowlist)
    assert not cla_check.is_allowlisted(author(None), CONFIG.allowlist)
    # `[bot]` is a literal suffix, not a glob class matching logins ending in b, o or t.
    assert not cla_check.is_allowlisted(author("robot"), CONFIG.allowlist)
    assert not cla_check.is_allowlisted(author("radix1001-alt"), CONFIG.allowlist)


def test_unsigned_authors_fail_and_get_instructions() -> None:
    api = FakeGitHub(fixture("pulls_commits.json"))

    assert run("pull_request_target", opened(), api) == 1

    (status,) = api.statuses
    assert status["sha"] == "1111111111111111111111111111111111111111"
    assert status["state"] == "failure"
    assert status["context"] == "cla"
    assert status["description"] == "CLA not signed by: @ana-dev, Carla <carla@laptop.local>"
    (comment,) = api.comments
    assert comment["body"].startswith(cla_check.COMMENT_MARKER)
    assert CONFIG.phrase in comment["body"]
    assert "commit email not linked to a GitHub account" in comment["body"]
    assert api.writes() == 0


def test_signing_comment_records_signature_and_passes() -> None:
    api = FakeGitHub(commits_by("ana-dev"))
    assert run("pull_request_target", opened(), api) == 1

    assert run("issue_comment", comment_event(), api) == 0

    assert CONFIG.branch in api.branches
    assert api.signatures() == [
        {
            "login": "ana-dev",
            "id": 5001,
            "pull_request": 12,
            "comment_id": 9001,
            "comment_url": "https://github.com/agathaos-dev/agathaos/pull/12#issuecomment-9001",
            "signed_at": "2026-10-21T20:15:00Z",
            "cla_sha256": CLA_SHA256,
        }
    ]
    assert [s["state"] for s in api.statuses] == ["failure", "success"]
    (comment,) = api.comments
    assert "All commit authors have signed" in comment["body"]

    # New commits later: the stored signature still counts, nothing is written again.
    assert run("pull_request_target", opened(), api) == 0
    assert api.statuses[-1]["state"] == "success"
    assert api.writes() == 1


def test_other_comment_text_changes_nothing() -> None:
    api = FakeGitHub(commits_by("ana-dev"))

    assert run("issue_comment", comment_event(body="I agree"), api) == 0

    assert api.statuses == []
    assert api.writes() == 0


def test_comment_by_someone_who_is_not_an_author_does_not_sign() -> None:
    api = FakeGitHub(commits_by("ana-dev"))
    stranger = {"login": "someone-else", "id": 7777, "type": "User"}

    assert run("issue_comment", comment_event(user=stranger), api) == 0

    assert api.signatures() == []
    assert api.statuses == []


def test_unlinked_author_keeps_the_check_failing_after_others_sign() -> None:
    api = FakeGitHub(commits_by("ana-dev", None))

    assert run("issue_comment", comment_event(), api) == 0

    assert [s["login"] for s in api.signatures()] == ["ana-dev"]
    assert api.statuses[-1]["state"] == "failure"
    assert api.statuses[-1]["description"] == "CLA not signed by: Carla <carla@laptop.local>"


def test_owner_and_bots_pass_without_a_comment() -> None:
    api = FakeGitHub([commit_by("radix1001", 101), *commits_by("dependabot[bot]")])

    assert run("pull_request_target", opened(), api) == 0

    assert api.statuses[-1]["state"] == "success"
    assert api.comments == []


def test_signature_write_is_retried_after_a_conflict() -> None:
    api = FakeGitHub(commits_by("ana-dev"))
    api.conflicts_left = 1

    assert run("issue_comment", comment_event(), api) == 0

    assert [s["login"] for s in api.signatures()] == ["ana-dev"]
    assert api.writes() == 2


def test_commits_are_read_across_pages() -> None:
    commits = [commit_by(f"dev-{i}", 10_000 + i) for i in range(150)]
    api = FakeGitHub(commits)

    run("pull_request_target", opened(), api)

    assert ("GET", f"/repos/{REPO}/pulls/12/commits?per_page=100&page=2") in api.calls
    assert api.statuses[-1]["description"].startswith("CLA not signed by: @dev-0, @dev-1")
    assert len(api.statuses[-1]["description"]) == cla_check.STATUS_DESCRIPTION_LIMIT


def test_comment_on_a_plain_issue_is_ignored() -> None:
    api = FakeGitHub(commits_by("ana-dev"))
    event = comment_event()
    del event["issue"]["pull_request"]

    assert run("issue_comment", event, api) == 0

    assert api.calls == []


def test_unsupported_event_is_an_error() -> None:
    with pytest.raises(ValueError):
        run("push", {}, FakeGitHub([]))


def test_signing_phrase_matches_cla_md() -> None:
    text = (ROOT / "CLA.md").read_text(encoding="utf-8")
    assert f"```\n{CONFIG.phrase}\n```" in text


def test_workflow_never_checks_out_pull_request_code() -> None:
    workflow = (ROOT / ".github" / "workflows" / "cla.yml").read_text(encoding="utf-8")
    assert "pull_request_target" in workflow
    assert "github.event.pull_request.head" not in workflow
    assert "ref:" not in workflow
    assert "persist-credentials: false" in workflow
