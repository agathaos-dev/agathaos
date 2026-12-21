"""Agent sessions in a repository: whose session is current, kept per agent.

An agent with a key keeps its state in `.agatha/agents/<key>.json` (decision
0052), so parallel agents in one checkout or in its worktrees never share it.
An agent that started its session in one checkout and works on in another of the
same clone is found where it started (decision 0132).
For Claude Code the key is its session id: the hook payload's `session_id`, and
`CLAUDE_CODE_SESSION_ID` in the environment of its MCP server, Bash commands
and the git hooks they run. The file also holds Claude Code's `CLAUDE_PID` and
the other ids of the agent (after `/clear`), and may hold no session.

Without a key (a person's terminal, a tool without a session id) the state is
`.agatha/current-session`, the id read by the commit trailer hook, and
`current-session.json` (task, tool, trace level). An agent with a key never
reads it. All of it is local to the clone: `.agatha/.gitignore`, and a
`.gitignore` of its own in `agents/`.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from agatha_core.ids import is_event_id

from agatha_node.content import Content, ContentNotRecorded
from agatha_node.gateway import Gateway, Repo
from agatha_node.redact import redact
from agatha_node.repos import checkouts, current_branch, default_branches, git_dirs

CURRENT = "current-session"
CURRENT_META = "current-session.json"
GITIGNORE = "current-session\ncurrent-session.json\noutbox/\n"
AGENTS = "agents"
AGENT_ENV = "CLAUDE_CODE_SESSION_ID"
PID_ENV = "CLAUDE_PID"
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
DEFAULT_TRACE_LEVEL = 2
WORKTREE_ADVICE = (
    "Work in a worktree: open the chat with a worktree, or create one before starting."
)


class SessionError(Exception):
    """A session could not be started or ended."""


@dataclass(frozen=True)
class CurrentSession:
    id: str
    task: str
    tool: str
    trace_level: int


@dataclass(frozen=True)
class Agent:
    """Who acts: an agent key (None for a person's terminal) and, for Claude Code,
    the process id that its hooks and Bash commands share across `/clear`."""

    key: str | None
    pid: str | None = None

    def __post_init__(self) -> None:
        if self.key is not None and KEY.fullmatch(self.key) is None:
            raise SessionError(f"agent key {self.key!r} is not a plain identifier")


NO_AGENT = Agent(None)


def agent_from_env(environ: Mapping[str, str]) -> Agent:
    """The agent a process runs for, from the environment Claude Code gives it."""
    key = environ.get(AGENT_ENV) or None
    pid = environ.get(PID_ENV) or None
    if key is not None and KEY.fullmatch(key) is None:
        key = None
    return Agent(key, pid if pid and pid.isdigit() else None)


# -- per-agent files ------------------------------------------------------------------


def agents_dir(repo: Repo) -> Path:
    return repo.agatha_dir / AGENTS


def _records(repo: Repo) -> Iterator[tuple[Path, dict[str, Any]]]:
    return _records_in(agents_dir(repo))


def _records_in(folder: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("*.json")):
        try:
            record: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            yield path, record


def _find(repo: Repo, key: str) -> tuple[Path, dict[str, Any]] | None:
    """The record of the agent known by `key` in this checkout, else in the one other
    checkout of the clone that holds it (decision 0132): Claude Code session ids are
    unique, so the same key there is the same agent, which started its session there."""
    found = _find_in(agents_dir(repo), key)
    if found is not None:
        return found
    here = repo.root.resolve()
    elsewhere = [
        record
        for root in checkouts(repo.root)
        if root.resolve() != here
        and (record := _find_in(root / ".agatha" / AGENTS, key)) is not None
    ]
    return elsewhere[0] if len(elsewhere) == 1 else None


def _find_in(folder: Path, key: str) -> tuple[Path, dict[str, Any]] | None:
    """The record of the agent known by `key`: its own file, or one listing it as an alias."""
    own = folder / f"{key}.json"
    records = list(_records_in(folder))
    for path, record in records:
        if path == own:
            return path, record
    for path, record in records:
        if key in record.get("aliases", []):
            return path, record
    return None


def _save(path: Path, record: Mapping[str, Any]) -> None:
    folder = path.parent
    folder.mkdir(parents=True, exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")  # the folder ignores itself
    tmp = folder / f".{path.name}.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _session_of(record: Mapping[str, Any]) -> CurrentSession | None:
    found = record.get("session")
    if not isinstance(found, dict) or not is_event_id(str(found.get("id", ""))):
        return None
    return CurrentSession(
        id=str(found["id"]),
        task=str(found.get("task", "")),
        tool=str(found.get("tool", "")),
        trace_level=int(found.get("trace_level", 2)),
    )


def _update(repo: Repo, agent: Agent, **fields: Any) -> None:
    assert agent.key is not None
    found = _find(repo, agent.key)
    path, record = found or (agents_dir(repo) / f"{agent.key}.json", {"agent": agent.key})
    if agent.pid is not None:
        record["pid"] = agent.pid
    record.update(fields)
    _save(path, record)


def ensure_agent(repo: Repo, agent: Agent) -> None:
    """Record that this agent works here (its `CLAUDE_PID`), with or without a session."""
    if agent.key is not None:
        _update(repo, agent)


def forget_agent(repo: Repo, agent: Agent) -> None:
    if agent.key is not None and (found := _find(repo, agent.key)) is not None:
        found[0].unlink(missing_ok=True)


def mark_cleared(repo: Repo, agent: Agent) -> bool:
    """`SessionEnd` with reason `clear`: keep the session for the agent's next id.

    False when the agent cannot be linked to its next id (no key or no pid).
    """
    if agent.key is None or agent.pid is None:
        return False
    _update(repo, agent, cleared=True)
    return True


def link_after_clear(repo: Repo, agent: Agent) -> bool:
    """`SessionStart` with source `clear`: the new id joins the cleared record of the
    same Claude Code process, which its MCP server still knows by the old id."""
    if agent.key is None or agent.pid is None:
        return False
    for path, record in _records(repo):
        if record.get("cleared") and record.get("pid") == agent.pid:
            aliases = [a for a in record.get("aliases", []) if a != agent.key]
            if record.get("agent") != agent.key:
                aliases.append(agent.key)
            record.update(aliases=aliases, cleared=False)
            _save(path, record)
            return True
    return False


def session_of_process(repo: Repo, pid: int | None) -> CurrentSession | None:
    """The session of the agent whose Claude Code process is `pid`, if exactly one."""
    if pid is None:
        return None
    found = [
        s
        for _, record in _records(repo)
        if record.get("pid") == str(pid) and (s := _session_of(record)) is not None
    ]
    return found[0] if len(found) == 1 else None


# -- the current session of an agent ---------------------------------------------------


def read_current(repo: Repo, agent: Agent = NO_AGENT) -> CurrentSession | None:
    if agent.key is not None:
        found = _find(repo, agent.key)
        return _session_of(found[1]) if found else None
    path = repo.agatha_dir / CURRENT
    if not path.exists():
        return None
    session_id = path.read_text(encoding="utf-8").strip()
    if not is_event_id(session_id):
        return None
    try:
        meta: dict[str, Any] = json.loads((repo.agatha_dir / CURRENT_META).read_text())
    except (OSError, ValueError):
        meta = {}
    if meta.get("id") != session_id:
        meta = {}
    return CurrentSession(
        id=session_id,
        task=str(meta.get("task", "")),
        tool=str(meta.get("tool", "")),
        trace_level=int(meta.get("trace_level", 2)),
    )


def ensure_gitignore(repo: Repo) -> None:
    target = repo.agatha_dir / ".gitignore"
    if not target.exists():
        repo.agatha_dir.mkdir(parents=True, exist_ok=True)
        target.write_text(GITIGNORE, encoding="utf-8")


def write_current(repo: Repo, session: CurrentSession, agent: Agent = NO_AGENT) -> None:
    ensure_gitignore(repo)
    if agent.key is not None:
        _update(repo, agent, session=asdict(session))
        return
    (repo.agatha_dir / CURRENT_META).write_text(json.dumps(asdict(session), sort_keys=True))
    (repo.agatha_dir / CURRENT).write_text(session.id + "\n", encoding="utf-8")


def clear_current(repo: Repo, agent: Agent = NO_AGENT) -> None:
    if agent.key is not None:
        if _find(repo, agent.key) is not None:
            _update(repo, agent, session=None)
        return
    for name in (CURRENT, CURRENT_META):
        (repo.agatha_dir / name).unlink(missing_ok=True)


def forget_session(repo: Repo, session_id: str) -> None:
    """Drop every local marker naming `session_id`, an agent's or the checkout's."""
    for path, record in _records(repo):
        if (current := _session_of(record)) is not None and current.id == session_id:
            record["session"] = None
            _save(path, record)
    checkout = read_current(repo)
    if checkout is not None and checkout.id == session_id:
        clear_current(repo)


# -- starting and ending -----------------------------------------------------------------


def checkout_warning(repo: Repo) -> str | None:
    """A warning when `repo` is the main checkout of its clone, on its default branch
    (decision 0132): sessions belong in worktrees. None anywhere else."""
    dirs = git_dirs(repo.root)
    if dirs is None or dirs[0] != dirs[1]:
        return None  # a linked worktree
    branch = current_branch(repo.root)
    if branch is None or branch not in default_branches(repo.root):
        return None
    return f"{repo.root} is the main checkout, on its default branch {branch}. {WORKTREE_ADVICE}"


def level_in_force(doc: Mapping[str, Any], task: str) -> int:
    """The trace level a person set (`trace_level.changed`) for the task's initiative,
    else for the team, else `DEFAULT_TRACE_LEVEL` (decision 0127)."""
    levels: Mapping[str, int] = doc["trace_levels"]
    initiative = doc["tasks"].get(task, {}).get("initiative")
    for scope in (initiative, "team"):
        if scope in levels:
            return int(levels[scope])
    return DEFAULT_TRACE_LEVEL


def start(
    gateway: Gateway,
    task: str,
    tool: str,
    trace_level: int | None = None,
    agent: Agent = NO_AGENT,
) -> CurrentSession:
    """Emit `session.started` and, in a linked repository, make it the agent's session.

    Without `trace_level`, the session starts at the level in force for its task.
    """
    if trace_level is None:
        with gateway.node() as node:
            trace_level = level_in_force(node.state().doc, task)
    result = gateway.emit(
        "session.started",
        {"kind": "agent", "tool": tool},
        {"task": task, "trace_level": trace_level},
    )
    if result is None or result.get("status") != "valid":
        reason = "" if result is None else f"{result.get('reason')} {result.get('detail', '')}"
        raise SessionError(f"session.started was not accepted: {reason.strip()}")
    session = CurrentSession(str(result["id"]), task, tool, trace_level)
    if gateway.repo is not None:
        write_current(gateway.repo, session, agent)
    return session


@dataclass(frozen=True)
class Ended:
    """An ended session and what happened to its summary: `recorded`,
    `not recorded: <reason>` or `none` (no summary given)."""

    id: str
    summary: str


def seal_summary(gateway: Gateway, session_id: str, summary: str) -> tuple[dict[str, str], str]:
    """Redact, then encrypt a summary into separable content (decision 0047)."""
    text = redact(summary.strip(), gateway.secrets)
    try:
        with gateway.node() as node:
            fields = Content(node, node.state().doc).seal_summary(session_id, text)
    except ContentNotRecorded as exc:
        return {}, f"not recorded: {exc}"
    return fields, "recorded"


def _emit_end(gateway: Gateway, session_id: str, tool: str, summary: str) -> Ended:
    fields, status = seal_summary(gateway, session_id, summary) if summary.strip() else ({}, "none")
    actor = {"kind": "agent", "tool": tool}
    gateway.emit("session.ended", actor, {"session": session_id}, fields or None)
    return Ended(session_id, status)


def end(
    gateway: Gateway, tool: str | None = None, summary: str = "", agent: Agent = NO_AGENT
) -> Ended | None:
    """Emit `session.ended` for the agent's current session and clear it; None when
    there is none.

    A summary goes, redacted and encrypted, into the event's separable content.
    """
    if gateway.repo is None:
        raise SessionError("no linked repository here; run inside a repo after `agatha repo link`")
    current = read_current(gateway.repo, agent)
    if current is None:
        return None
    ended = _emit_end(gateway, current.id, tool or current.tool or "claude-code", summary)
    clear_current(gateway.repo, agent)
    return ended


def end_by_id(
    gateway: Gateway, session_id: str, tool: str | None = None, summary: str = ""
) -> Ended:
    """End a started session of this node's person by id, wherever it was started.

    Only the session's own agent identity (person and tool) may end it, so the
    event is emitted with that tool. Local markers naming it are dropped.
    """
    with gateway.node() as node:
        found = node.state().doc["sessions"].get(session_id)
    if found is None:
        raise SessionError(f"no session {session_id} in this team")
    if found["state"] != "started":
        raise SessionError(f"session {session_id} is {found['state']}, not started")
    actor = found["actor"]
    if actor.get("kind") != "agent" or actor.get("person") != gateway.person:
        raise SessionError(f"session {session_id} is not an agent session of {gateway.person}")
    if tool is not None and tool != actor["tool"]:
        raise SessionError(f"session {session_id} was started by {actor['tool']}, not {tool}")
    ended = _emit_end(gateway, session_id, str(actor["tool"]), summary)
    if gateway.repo is not None:
        forget_session(gateway.repo, session_id)
    return ended
