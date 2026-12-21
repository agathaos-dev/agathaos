"""How agent-facing code reaches the node (docs/decisions/0034).

MCP tools, hooks and `agatha session` build unsigned agent drafts. The gateway
redacts them and posts them to the daemon (`POST /api/t/{team}/agent/events`).
When the daemon is down, a `session.started` is signed in-process (its id is
needed at once for `.agatha/current-session` and the commit trailer) and every
other draft is queued in the outbox, emitted in file order by the next call
that reaches the daemon, or by `agatha sync`.

Only agent drafts pass here: `check_draft` refuses person-only types before
anything is sent or queued (CLAUDE.md, invariants 4 and 5).
"""

from __future__ import annotations

import copy
import json
import os
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2

from agatha_node import projects
from agatha_node.config import DEFAULT_PORT, Config, ConfigError, Home
from agatha_node.emit import EmitRefused, check_draft
from agatha_node.gitcmd import GitError, git
from agatha_node.redact import env_secrets, redact_value
from agatha_node.repos import RepoLink, link_path, main_checkout, read_link, repo_root
from agatha_node.team import TeamNode

API_URL_ENV = "AGATHA_API_URL"
DEFAULT_API_URL = f"http://127.0.0.1:{DEFAULT_PORT}"
# The daemon is down when it does not take the connection. Once it has a draft it
# answers after its SQLite commits, which can take seconds on a slow disk: a slow
# answer is not a down daemon, and queueing a draft it stores would record it twice
# (docs/decisions/0094).
CONNECT_TIMEOUT_S = 1.0
ANSWER_TIMEOUT_S = 10.0
IN_PROCESS_TYPES = frozenset({"session.started"})


class Unreachable(Exception):
    """The daemon did not answer."""


@dataclass(frozen=True)
class Repo:
    """A linked code repository: its root and `.agatha/repo.toml`."""

    root: Path
    link: RepoLink

    @property
    def agatha_dir(self) -> Path:
        return self.root / ".agatha"

    def head(self) -> str | None:
        try:
            return git(self.root, "rev-parse", "--verify", "--quiet", "HEAD").strip() or None
        except GitError:
            return None

    def file_anchor(self, path: str) -> dict[str, str] | None:
        """`file` anchor for a path in this repo at HEAD; None outside the repo."""
        absolute = (self.root / path).resolve() if not Path(path).is_absolute() else Path(path)
        try:
            relative = absolute.resolve().relative_to(self.root.resolve())
        except ValueError:
            return None
        head = self.head()
        if head is None:
            return None
        return {"kind": "file", "repo": self.link.repo, "path": relative.as_posix(), "commit": head}


def find_repo(path: Path | str | None) -> Repo | None:
    """The linked repository containing `path`, if any. A worktree's link is read from
    its main checkout (spec 08, "Project selection on a node"), else from its own."""
    if path is None:
        return None
    try:
        root = repo_root(Path(path))
    except ConfigError:
        return None
    try:
        main = main_checkout(root)
    except GitError:
        main = root
    for checkout in dict.fromkeys((main, root)):
        if link_path(checkout).exists():
            return Repo(root, read_link(checkout))
    return None


class Gateway:
    """Sends agent drafts of one person's node for one team."""

    def __init__(
        self,
        home: Home,
        team: str | None = None,
        repo: Repo | None = None,
        *,
        base_url: str | None = None,
        http: httpx2.Client | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self.home = home
        self.config = home.load()
        self.repo = repo
        env = os.environ if environ is None else environ
        link = (repo.link, repo.root) if repo is not None else None
        self.team, self.team_config = projects.select(self.config, team, env, link)
        self.base_url = base_url or env.get(API_URL_ENV) or DEFAULT_API_URL
        timeout = httpx2.Timeout(ANSWER_TIMEOUT_S, connect=CONNECT_TIMEOUT_S)
        self.http = http or httpx2.Client(base_url=self.base_url, timeout=timeout)
        self.http.headers["Authorization"] = f"Bearer {self.config.api_token}"
        self.secrets = env_secrets(env)

    @property
    def person(self) -> str:
        return self.team_config.person

    def with_repo(self, repo: Repo | None) -> Gateway:
        """This gateway acting in another repository (the agent's), on the same client."""
        if repo is not None and repo.link.team != self.team:
            raise ConfigError(f"{repo.root} is linked to team {repo.link.team}, not {self.team}")
        moved = copy.copy(self)
        moved.repo = repo
        return moved

    @property
    def outbox(self) -> Path:
        return outbox_dir(self.home, self.team, self.repo)

    def close(self) -> None:
        self.http.close()

    def node(self) -> TeamNode:
        """The team's node opened in-process (reads, and writes when the daemon is down)."""
        return TeamNode(self.home, self.team, self.config)

    # -- sending ---------------------------------------------------------------

    def _post(self, draft: Mapping[str, Any]) -> dict[str, Any]:
        try:
            response = self.http.post(f"/api/t/{self.team}/agent/events", json=dict(draft))
        except httpx2.TransportError as exc:
            raise Unreachable(str(exc)) from exc
        if response.status_code == 403:
            raise EmitRefused(response.json().get("detail", "refused"))
        if response.status_code >= 500 or response.status_code in (401, 404):
            raise Unreachable(f"daemon answered {response.status_code}")
        body: dict[str, Any] = response.json()
        return body

    def emit(
        self,
        type_: str,
        actor: Mapping[str, Any],
        data: Mapping[str, Any],
        content: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Send a draft; the daemon's answer, an in-process result, or None when queued.

        `content` holds only the hash, cipher and key scope of separable content
        already encrypted here (agatha_node.content): no free text is queued.
        """
        check_draft(type_, actor)
        draft = redact_value(
            {"type": type_, "actor": dict(actor), "data": dict(data)}, self.secrets
        )
        if content is not None:
            draft["content"] = dict(content)
        try:
            self.flush()
            return self._post(draft)
        except Unreachable:
            if type_ in IN_PROCESS_TYPES:
                return self._emit_here(draft)
            self._queue(draft)
            return None

    def _emit_here(self, draft: Mapping[str, Any]) -> dict[str, Any]:
        with self.node() as node:
            event, result = node.emitter.emit(
                draft["type"], self._actor(node, draft), draft["data"], draft.get("content")
            )
        return {"id": event["id"], "status": result.status.value, "reason": result.reason}

    @staticmethod
    def _actor(node: TeamNode, draft: Mapping[str, Any]) -> dict[str, Any]:
        actor = draft["actor"]
        if actor["kind"] == "agent":
            return node.emitter.agent_actor(actor["tool"], actor.get("role"))
        return node.emitter.system_actor(actor["source"])

    def _queue(self, draft: Mapping[str, Any]) -> Path:
        self.outbox.mkdir(parents=True, exist_ok=True)
        name = f"{time.time_ns():020d}-{secrets.token_hex(4)}.json"
        target = self.outbox / name
        tmp = self.outbox / f".{name}.tmp"
        tmp.write_text(json.dumps({"team": self.team, "draft": draft}, sort_keys=True))
        tmp.replace(target)
        return target

    def queued(self) -> list[Path]:
        if not self.outbox.exists():
            return []
        return sorted(self.outbox.glob("*.json"))

    def flush(self) -> int:
        """Post queued drafts to the daemon, oldest first. Raises Unreachable."""
        sent = 0
        for path in self.queued():
            entry = json.loads(path.read_text())
            try:
                self._post(entry["draft"])
            except EmitRefused:
                pass  # never retried: the daemon will refuse it again
            path.unlink()
            sent += 1
        return sent

    def flush_here(self) -> int:
        """Emit queued drafts in-process (used by `agatha sync`)."""
        paths = self.queued()
        if not paths:
            return 0
        with self.node() as node:
            for path in paths:
                draft = json.loads(path.read_text())["draft"]
                try:
                    check_draft(draft["type"], draft["actor"])
                    node.emitter.emit(
                        draft["type"], self._actor(node, draft), draft["data"], draft.get("content")
                    )
                except EmitRefused:
                    pass
                path.unlink()
        return len(paths)


def outbox_dir(home: Home, team: str, repo: Repo | None) -> Path:
    """Where drafts wait for the daemon: in the repository's `.agatha`, else the team's."""
    base = repo.agatha_dir if repo else home.team_dir(team)
    return base / "outbox"


def flush_outboxes(home: Home, team: str | None, config: Config | None = None) -> int:
    """Emit, in-process, the drafts queued for a team in its linked repositories. An
    empty outbox costs a directory listing, no client (docs/decisions/0186)."""
    config = config or home.load()
    name, team_config = config.team(team)
    flushed = 0
    for path in [None, *team_config.repos]:
        repo = find_repo(path) if path else None
        if path is not None and repo is None:
            continue
        outbox = outbox_dir(home, name, repo)
        if not outbox.is_dir() or not any(outbox.glob("*.json")):
            continue
        gateway = Gateway(home, name, repo)
        try:
            flushed += gateway.flush_here()
        finally:
            gateway.close()
    return flushed
