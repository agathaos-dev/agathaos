"""CLA check for pull requests (decision 0025).

Run by .github/workflows/cla.yml on `pull_request_target` and `issue_comment`.
It reads the authors of the pull request's commits, records signatures made by
comment on the signatures branch, sets the `cla` commit status on the pull
request head and keeps one explanatory comment on the pull request.

Standard library only. It never checks out or runs code from the pull request:
event fields and comment bodies are only compared and stored.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

HERE = Path(__file__).resolve().parent
API_VERSION = "2026-03-10"
COMMENT_MARKER = "<!-- agatha-cla -->"
STATUS_DESCRIPTION_LIMIT = 140
SAVE_ATTEMPTS = 3

Json = dict[str, Any]


class NotFound(Exception):
    """The API returned 404."""


class Conflict(Exception):
    """The API returned 409: the stored file changed since it was read."""


class Api(Protocol):
    def request(self, method: str, path: str, body: Json | None = None) -> Any: ...


class GitHub:
    """Minimal REST client authenticated with the workflow token."""

    def __init__(self, token: str, base_url: str) -> None:
        self.token = token
        self.base_url = base_url.rstrip("/")

    def request(self, method: str, path: str, body: Json | None = None) -> Any:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "X-GitHub-Api-Version": API_VERSION,
                "User-Agent": "agatha-cla-check",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise NotFound(path) from exc
            if exc.code == 409:
                raise Conflict(path) from exc
            raise
        return json.loads(raw) if raw else None


@dataclass(frozen=True)
class Config:
    phrase: str
    branch: str
    file: str
    context: str
    allowlist: tuple[str, ...]

    @classmethod
    def load(cls, path: Path) -> Config:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            phrase=data["phrase"],
            branch=data["branch"],
            file=data["file"],
            context=data["context"],
            allowlist=tuple(data["allowlist"]),
        )


@dataclass(frozen=True)
class Author:
    """A commit author. `login` and `user_id` are None when the email is not linked."""

    login: str | None
    user_id: int | None
    name: str
    email: str

    @property
    def label(self) -> str:
        return f"@{self.login}" if self.login else f"{self.name} <{self.email}>"


# --------------------------------------------------------------------------
# Pure logic
# --------------------------------------------------------------------------


def commit_authors(commits: list[Json]) -> list[Author]:
    """Distinct commit authors in first-seen order. Co-authored-by trailers are ignored."""
    seen: dict[str, Author] = {}
    for commit in commits:
        account = commit.get("author")
        git_author = commit["commit"]["author"]
        if account:
            key = f"id:{account['id']}"
            author = Author(
                account["login"], account["id"], git_author["name"], git_author["email"]
            )
        else:
            key = f"email:{git_author['email'].lower()}"
            author = Author(None, None, git_author["name"], git_author["email"])
        seen.setdefault(key, author)
    return list(seen.values())


def is_allowlisted(author: Author, allowlist: tuple[str, ...]) -> bool:
    """Exact logins, or `*suffix` for a literal suffix such as `*[bot]` (no glob classes)."""
    login = author.login
    if login is None:
        return False
    return any(login.endswith(p[1:]) if p.startswith("*") else login == p for p in allowlist)


def unsigned_authors(
    authors: list[Author], signatures: list[Json], allowlist: tuple[str, ...]
) -> list[Author]:
    signed = {s["id"] for s in signatures}
    return [
        a
        for a in authors
        if not is_allowlisted(a, allowlist) and (a.user_id is None or a.user_id not in signed)
    ]


def signature_from_comment(
    comment: Json, phrase: str, pending: list[Author], pr_number: int, cla_sha256: str
) -> Json | None:
    """A signature if the comment is exactly the phrase and its author still has to sign."""
    if comment["body"].strip() != phrase:
        return None
    user = comment["user"]
    if not any(a.user_id == user["id"] for a in pending):
        return None
    return {
        "login": user["login"],
        "id": user["id"],
        "pull_request": pr_number,
        "comment_id": comment["id"],
        "comment_url": comment["html_url"],
        "signed_at": comment["created_at"],
        "cla_sha256": cla_sha256,
    }


def status_for(pending: list[Author], context: str, target_url: str) -> Json:
    if not pending:
        state, description = "success", "All commit authors have signed the CLA."
    else:
        state = "failure"
        description = "CLA not signed by: " + ", ".join(a.label for a in pending)
        if len(description) > STATUS_DESCRIPTION_LIMIT:
            description = description[: STATUS_DESCRIPTION_LIMIT - 1] + "…"
    return {
        "state": state,
        "context": context,
        "description": description,
        "target_url": target_url,
    }


def comment_body(pending: list[Author], phrase: str, cla_url: str) -> str:
    if not pending:
        return f"{COMMENT_MARKER}\nAll commit authors have signed the [CLA]({cla_url}). Thank you."
    lines = [
        COMMENT_MARKER,
        "Thank you for your contribution. Before it can be merged, every commit author "
        f"must sign the [Contributor License Agreement]({cla_url}).",
        "",
        "To sign, read it and post a comment on this pull request with exactly this text:",
        "",
        "```",
        phrase,
        "```",
        "",
        "Not signed yet:",
    ]
    for a in pending:
        note = "" if a.login else " (commit email not linked to a GitHub account)"
        lines.append(f"- {a.label}{note}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# GitHub I/O
# --------------------------------------------------------------------------


def paginate(api: Api, path: str) -> list[Json]:
    items: list[Json] = []
    page = 1
    while True:
        batch: list[Json] = api.request("GET", f"{path}?per_page=100&page={page}")
        items.extend(batch)
        if len(batch) < 100:
            return items
        page += 1


def load_signatures(api: Api, repo: str, config: Config) -> tuple[list[Json], str | None]:
    """Stored signatures and the blob sha needed to update them (None if absent)."""
    try:
        data = api.request("GET", f"/repos/{repo}/contents/{config.file}?ref={config.branch}")
    except NotFound:
        return [], None
    stored = json.loads(base64.b64decode(data["content"]))
    signatures: list[Json] = stored["signatures"]
    return signatures, data["sha"]


def ensure_branch(api: Api, repo: str, branch: str) -> None:
    """Create the signatures branch as an orphan commit if it does not exist."""
    try:
        api.request("GET", f"/repos/{repo}/git/ref/heads/{branch}")
        return
    except NotFound:
        pass
    readme = "CLA signatures for this repository. Written only by .github/cla/cla_check.py.\n"
    tree = api.request(
        "POST",
        f"/repos/{repo}/git/trees",
        {"tree": [{"path": "README.md", "mode": "100644", "type": "blob", "content": readme}]},
    )
    commit = api.request(
        "POST",
        f"/repos/{repo}/git/commits",
        {"message": "Start CLA signature record", "tree": tree["sha"], "parents": []},
    )
    api.request(
        "POST", f"/repos/{repo}/git/refs", {"ref": f"refs/heads/{branch}", "sha": commit["sha"]}
    )


def record_signature(api: Api, repo: str, config: Config, signature: Json) -> list[Json]:
    for _ in range(SAVE_ATTEMPTS):
        signatures, sha = load_signatures(api, repo, config)
        if any(s["id"] == signature["id"] for s in signatures):
            return signatures
        updated = [*signatures, signature]
        text = json.dumps({"signatures": updated}, indent=2, sort_keys=True) + "\n"
        body: Json = {
            "message": f"CLA signed by @{signature['login']} on #{signature['pull_request']}",
            "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
            "branch": config.branch,
        }
        if sha is None:
            ensure_branch(api, repo, config.branch)
        else:
            body["sha"] = sha
        try:
            api.request("PUT", f"/repos/{repo}/contents/{config.file}", body)
        except Conflict:
            continue
        return updated
    raise RuntimeError(f"could not record the signature after {SAVE_ATTEMPTS} attempts")


def upsert_comment(api: Api, repo: str, number: int, body: str, create: bool) -> None:
    comments = paginate(api, f"/repos/{repo}/issues/{number}/comments")
    for existing in comments:
        if existing["body"].startswith(COMMENT_MARKER):
            if existing["body"] != body:
                api.request(
                    "PATCH", f"/repos/{repo}/issues/comments/{existing['id']}", {"body": body}
                )
            return
    if create:
        api.request("POST", f"/repos/{repo}/issues/{number}/comments", {"body": body})


def run(
    event_name: str,
    event: Json,
    api: Api,
    config: Config,
    repo: str,
    cla_sha256: str,
    server_url: str,
) -> int:
    """Check one event. Returns the process exit code."""
    comment: Json | None = None
    if event_name == "pull_request_target":
        pr: Json = event["pull_request"]
    elif event_name == "issue_comment":
        if event.get("action") != "created" or "pull_request" not in event["issue"]:
            return 0
        pr = api.request("GET", f"/repos/{repo}/pulls/{event['issue']['number']}")
        comment = event["comment"]
    else:
        raise ValueError(f"unsupported event {event_name}")

    number: int = pr["number"]
    authors = commit_authors(paginate(api, f"/repos/{repo}/pulls/{number}/commits"))
    signatures, _ = load_signatures(api, repo, config)
    pending = unsigned_authors(authors, signatures, config.allowlist)

    if comment is not None:
        signature = signature_from_comment(comment, config.phrase, pending, number, cla_sha256)
        if signature is None:
            return 0
        signatures = record_signature(api, repo, config, signature)
        pending = unsigned_authors(authors, signatures, config.allowlist)

    cla_url = f"{server_url}/{repo}/blob/{pr['base']['ref']}/CLA.md"
    status = status_for(pending, config.context, cla_url)
    api.request("POST", f"/repos/{repo}/statuses/{pr['head']['sha']}", status)
    upsert_comment(api, repo, number, comment_body(pending, config.phrase, cla_url), bool(pending))

    for line in [status["description"], *(f"unsigned: {a.label}" for a in pending)]:
        print(line)
    return 1 if pending and event_name == "pull_request_target" else 0


def main() -> int:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    api = GitHub(
        os.environ["GITHUB_TOKEN"], os.environ.get("GITHUB_API_URL", "https://api.github.com")
    )
    cla_sha256 = hashlib.sha256((HERE.parent.parent / "CLA.md").read_bytes()).hexdigest()
    return run(
        os.environ["GITHUB_EVENT_NAME"],
        event,
        api,
        Config.load(HERE / "config.json"),
        os.environ["GITHUB_REPOSITORY"],
        cla_sha256,
        os.environ.get("GITHUB_SERVER_URL", "https://github.com"),
    )


if __name__ == "__main__":
    sys.exit(main())
