"""Agent hooks and git hooks (docs/specs/03-mcp-and-hooks.md, docs/decisions/0034).

`agatha hook claude-code <Event>` reads the Claude Code hook payload from stdin
(https://code.claude.com/docs/en/hooks) and records what it means for the
agent its `session_id` names (docs/decisions/0052); it always exits 0 and logs
failures to `$AGATHA_HOME/hooks.log`, so Agatha never blocks the agent.
`agatha hook git prepare-commit-msg` appends the `Agatha-Session` trailer of
the agent whose Bash command commits (`CLAUDE_CODE_SESSION_ID`); `agatha hook
git commit-msg` rejects a message without it (only where installed with
`--enforce`). `agatha hooks install` writes per-developer config
(docs/decisions/0045).
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agatha_core.ids import is_event_id

from agatha_node import session
from agatha_node.config import Home
from agatha_node.gateway import Gateway, Repo, find_repo
from agatha_node.gitcmd import GitError, git
from agatha_node.ingest import SESSION_TRAILER, parse_session_trailers
from agatha_node.projects import PROJECT_ENV
from agatha_node.repos import main_checkout
from agatha_node.task_context import digest, task_context

TOOL = "claude-code"
FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
READ_TOOLS = ("Read", "Grep", "Glob")  # decision 0131
POST_TOOL_MATCHER = "|".join(("Bash", *FILE_TOOLS, *READ_TOOLS))
MARKER = "# agatha hook"
SESSION_ENV = "AGATHA_SESSION"
MCP_SERVER = "agatha"
LOCAL_SETTINGS = ".claude/settings.local.json"


def log_failure(home: Home, where: str) -> None:
    try:
        home.root.mkdir(parents=True, exist_ok=True)
        with (home.root / "hooks.log").open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {where}\n{traceback.format_exc()}\n")
    except OSError:
        pass


# -- Claude Code ----------------------------------------------------------------


def _context(gateway: Gateway, current: session.CurrentSession) -> str:
    """The digest of the session's task (`task_context.digest`, decision 0108)."""
    with gateway.node() as node:
        doc = node.state().doc
        if current.task not in doc["tasks"]:
            return (
                f"Agatha session {current.id} is active on task {current.task}, which this "
                "node's log does not show yet; run `agatha sync`."
            )
        context = task_context(node, doc, current.task)
    return digest(context, current.id)


def _offer(gateway: Gateway, task: str) -> str:
    """The digest of the next queued task, offered and not started (decision 0127)."""
    with gateway.node() as node:
        doc = node.state().doc
        context = task_context(node, doc, task)
    return digest(context, None)


def _open_tasks(gateway: Gateway) -> list[tuple[str, str, str]]:
    with gateway.node() as node:
        doc = node.state().doc
    return [
        (t, d.get("title", ""), d["state"])
        for t, d in sorted(doc["tasks"].items())
        if d["state"] in ("open", "in_progress", "blocked")
    ][:10]


def _next_queued_task(gateway: Gateway) -> str | None:
    with gateway.node() as node:
        doc = node.state().doc
    queue = doc["queues"].get(gateway.person)
    for task in queue["tasks"] if queue else []:
        if doc["tasks"].get(task, {}).get("state") in ("open", "in_progress"):
            return str(task)
    return None


def _session_ended(gateway: Gateway, session_id: str) -> bool:
    with gateway.node() as node:
        found = node.state().doc["sessions"].get(session_id)
    return found is None or found.get("state") == "ended"


def session_start(gateway: Gateway, payload: dict[str, Any], agent: session.Agent) -> str:
    assert gateway.repo is not None
    if payload.get("source") == "clear":
        session.link_after_clear(gateway.repo, agent)
    session.ensure_agent(gateway.repo, agent)
    current = session.read_current(gateway.repo, agent)
    if current is not None and not _session_ended(gateway, current.id):
        text = _context(gateway, current)
    else:
        if current is not None:
            session.clear_current(gateway.repo, agent)
        # Any chat opened here runs this hook: offer the next task, never claim it.
        task = _next_queued_task(gateway)
        if task is not None:
            text = _offer(gateway, task)
        else:
            listed = "\n".join(
                f"- {t} {title} ({state})" for t, title, state in _open_tasks(gateway)
            )
            text = (
                "No Agatha session is active in this repository. Call the MCP tool "
                "agatha_start_session with the task you work on, so your commits are linked to it."
                + (f"\nOpen tasks:\n{listed}" if listed else "")
            )
        warning = session.checkout_warning(gateway.repo)
        if warning is not None:
            text += f"\n{warning}"
    return json.dumps(
        {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
    )


def _shown_path(repo: Repo, path: Path) -> str:
    """`path` relative to the repository root, else absolute with the home directory as ~."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(repo.root.resolve()).as_posix()
    except ValueError:
        pass
    try:
        return "~/" + resolved.relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def _read(
    repo: Repo, payload: Mapping[str, Any], tool_name: str, tool_input: Mapping[str, Any]
) -> dict[str, Any] | None:
    """What a Read, Grep or Glob step records (decision 0131): `access: read`, the path
    read or searched, Grep's and Glob's `pattern` and Grep's `glob`, and a `file` anchor
    when the path is inside the repository. Never what the tool returned.

    Read's `file_path` is absolute; Grep's and Glob's optional `path` is relative to the
    payload's `cwd`, where they search without one (recorded from Claude Code 2.1.309).
    """
    cwd = Path(str(payload.get("cwd") or repo.root))
    given = tool_input.get("file_path" if tool_name == "Read" else "path")
    if tool_name == "Read" and not given:
        return None
    target = cwd / str(given) if given else cwd
    found: dict[str, Any] = {"access": "read", "path": _shown_path(repo, target), "anchors": []}
    if tool_name != "Read":
        found["pattern"] = str(tool_input.get("pattern", ""))
    if tool_name == "Grep" and tool_input.get("glob"):
        found["glob"] = str(tool_input["glob"])
    anchor = repo.file_anchor(str(target)) if found["path"] != "." else None
    if anchor is not None:
        found["anchors"] = [anchor]
    return found


def post_tool_use(gateway: Gateway, payload: dict[str, Any], agent: session.Agent) -> str:
    assert gateway.repo is not None
    current = session.read_current(gateway.repo, agent)
    if current is None or current.trace_level < 3:
        return ""
    tool_name = str(payload.get("tool_name", ""))
    tool_input = payload.get("tool_input") or {}
    data: dict[str, Any] = {"session": current.id, "anchors": [], "tool": tool_name}
    if tool_name == "Bash":
        data["command"] = str(tool_input.get("command", ""))
    elif tool_name in FILE_TOOLS:
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        anchor = gateway.repo.file_anchor(str(path)) if path else None
        if anchor is None:
            return ""
        data["anchors"] = [anchor]
    elif tool_name in READ_TOOLS:
        read = _read(gateway.repo, payload, tool_name, tool_input)
        if read is None:
            return ""
        data.update(read)
    else:
        return ""
    gateway.emit("step.recorded", {"kind": "agent", "tool": current.tool or TOOL}, data)
    return ""


def stop(gateway: Gateway, payload: dict[str, Any], agent: session.Agent) -> str:
    # Stop runs after every response: only deliver queued drafts.
    try:
        gateway.flush()
    except Exception:  # daemon still down: keep the outbox
        pass
    return ""


def session_end(gateway: Gateway, payload: dict[str, Any], agent: session.Agent) -> str:
    assert gateway.repo is not None
    if payload.get("reason") == "clear" and session.mark_cleared(gateway.repo, agent):
        return ""  # the agent goes on under its next id (SessionStart, source clear)
    session.end(gateway, None, agent=agent)
    session.forget_agent(gateway.repo, agent)
    return ""


Handler = Callable[[Gateway, dict[str, Any], session.Agent], str]
CLAUDE_CODE_EVENTS: dict[str, Handler] = {
    "SessionStart": session_start,
    "PostToolUse": post_tool_use,
    "Stop": stop,
    "SessionEnd": session_end,
}


def hook_agent(payload: Mapping[str, Any], environ: Mapping[str, str]) -> session.Agent:
    """The agent of a hook: the payload's `session_id` and Claude Code's `CLAUDE_PID`."""
    claude_session = payload.get("session_id")
    return session.agent_from_env(
        {
            session.AGENT_ENV: claude_session if isinstance(claude_session, str) else "",
            session.PID_ENV: environ.get(session.PID_ENV, ""),
        }
    )


def run_claude_code(
    home: Home, event: str, stdin_text: str, environ: Mapping[str, str] | None = None
) -> str:
    """Handle one Claude Code hook; return what to print on stdout."""
    handler = CLAUDE_CODE_EVENTS.get(event)
    if handler is None:
        return ""
    payload = json.loads(stdin_text) if stdin_text.strip() else {}
    repo = find_repo(payload.get("cwd") or ".")
    if repo is None:
        return ""  # not a linked repository: nothing to record
    agent = hook_agent(payload, os.environ if environ is None else environ)
    gateway = Gateway(home, repo=repo)
    try:
        return handler(gateway, payload, agent)
    finally:
        gateway.close()


# -- git ------------------------------------------------------------------------


def session_for_commit(repo_dir: Path, environ: Mapping[str, str]) -> str | None:
    """`AGATHA_SESSION`, else the committing agent's session, else (no agent) the
    checkout's `.agatha/current-session`."""
    value = environ.get(SESSION_ENV)
    if value and is_event_id(value):
        return value
    repo = find_repo(repo_dir)
    current = session.read_current(repo, session.agent_from_env(environ)) if repo else None
    return current.id if current else None


def prepare_commit_msg(message_file: Path, environ: dict[str, str]) -> None:
    session_id = session_for_commit(Path.cwd(), environ)
    if session_id is None:
        return
    git(
        Path.cwd(),
        "interpret-trailers",
        "--in-place",
        "--if-exists",
        "addIfDifferent",
        "--trailer",
        f"{SESSION_TRAILER}: {session_id}",
        str(message_file),
    )


def commit_msg_has_trailer(message_file: Path) -> bool:
    text = message_file.read_text(encoding="utf-8", errors="replace")
    return any(is_event_id(v) for v in parse_session_trailers(text, Path.cwd()))


# -- installation ---------------------------------------------------------------


def interpreter_command() -> str:
    return f"{shlex.quote(sys.executable)} -m agatha_node"


def _merge_hook(settings: dict[str, Any], event: str, command: str, matcher: str | None) -> None:
    """Make `command` under `matcher` the only Agatha handler of `event`; other handlers
    stay. An Agatha handler with another command (an install with another --command) or
    under another matcher (an install of an earlier version) is replaced."""
    suffix = f" hook claude-code {event}"

    def stale(group: dict[str, Any], handler: dict[str, Any]) -> bool:
        found = handler.get("command")
        if not isinstance(found, str) or not found.endswith(suffix):
            return False
        return found != command or group.get("matcher") != matcher

    groups = settings.setdefault("hooks", {}).setdefault(event, [])
    kept = []
    for existing in groups:
        handlers = existing.get("hooks", [])
        if any(stale(existing, h) for h in handlers):
            existing["hooks"] = [h for h in handlers if not stale(existing, h)]
            if not existing["hooks"]:
                continue
        kept.append(existing)
    groups[:] = kept
    for existing in groups:
        for handler in existing.get("hooks", []):
            if handler.get("command") == command:
                return
    entry: dict[str, Any] = {"hooks": [{"type": "command", "command": command, "timeout": 30}]}
    if matcher is not None:
        entry = {"matcher": matcher, **entry}
    groups.append(entry)


def ensure_excluded(root: Path, relative: str) -> Path | None:
    """Add `relative` to the clone's `info/exclude` unless git already ignores it."""
    try:
        git(root, "check-ignore", "--quiet", relative)
        return None
    except GitError as exc:
        if exc.returncode != 1:
            raise
    exclude = Path(git(root, "rev-parse", "--git-path", "info/exclude").strip())
    exclude = exclude if exclude.is_absolute() else root / exclude
    exclude.parent.mkdir(parents=True, exist_ok=True)
    text = exclude.read_text() if exclude.exists() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    exclude.write_text(f"{text}/{relative}\n")
    return exclude


@dataclass(frozen=True)
class ClaudeCodeInstall:
    """What `install_claude_code` wrote, and how the MCP server was registered."""

    written: list[Path]
    mcp_command: str  # registers the MCP server; to run by hand unless `mcp_registered`
    mcp_registered: bool
    mcp_error: str = ""  # output of a failed `claude mcp add`


def install_claude_code(
    repo: Repo, command: str = "agatha", claude: str | None = None, project: str | None = None
) -> ClaudeCodeInstall:
    """Per-developer config: hooks in `.claude/settings.local.json`, MCP in local scope.

    Both go to the main checkout, so one install serves every worktree. `claude`
    is the Claude Code CLI that registers the server; without it the result
    carries the command to run. `~/.claude.json` is never edited here. `project`
    pins the hooks (`AGATHA_PROJECT`) and the MCP server (`--project`) to a project
    other than the one the repository's `repo.toml` selects (spec 08).
    """
    root = main_checkout(repo.root)
    settings_path = root / LOCAL_SETTINGS
    settings: dict[str, Any] = (
        json.loads(settings_path.read_text()) if settings_path.exists() else {}
    )
    for event in CLAUDE_CODE_EVENTS:
        matcher = POST_TOOL_MATCHER if event == "PostToolUse" else None
        pinned = f"{PROJECT_ENV}={shlex.quote(project)} " if project else ""
        _merge_hook(settings, event, f"{pinned}{command} hook claude-code {event}", matcher)
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(json.dumps(settings, indent=2) + "\n")
    written = [settings_path]
    excluded = ensure_excluded(root, LOCAL_SETTINGS)
    if excluded is not None:
        written.append(excluded)
    session.ensure_gitignore(repo)

    program, *rest = shlex.split(command)
    add = ["mcp", "add", "--scope", "local", MCP_SERVER, "--", program, *rest]
    add += ["mcp", "--tool", TOOL] + (["--project", project] if project else [])
    shown = f"cd {shlex.quote(str(root))} && {shlex.join(['claude', *add])}"
    if claude is None:
        return ClaudeCodeInstall(written, shown, mcp_registered=False)
    # `add` refuses a name the local scope already has: replace Agatha's entry.
    remove = [claude, "mcp", "remove", "--scope", "local", MCP_SERVER]
    subprocess.run(remove, cwd=root, capture_output=True, text=True, check=False)
    result = subprocess.run([claude, *add], cwd=root, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        error = (result.stderr or result.stdout).strip() or f"exit {result.returncode}"
        return ClaudeCodeInstall(written, shown, mcp_registered=False, mcp_error=error)
    return ClaudeCodeInstall(written, shown, mcp_registered=True)


class HookConflict(Exception):
    """A git hook that Agatha did not write is already installed."""


def install_git(repo: Repo, enforce: bool = False) -> list[Path]:
    hooks_dir = Path(git(repo.root, "rev-parse", "--git-path", "hooks").strip())
    if not hooks_dir.is_absolute():
        hooks_dir = repo.root / hooks_dir
    hooks_dir.mkdir(parents=True, exist_ok=True)
    names = ["prepare-commit-msg"] + (["commit-msg"] if enforce else [])
    written = []
    for name in names:
        target = hooks_dir / name
        if target.exists() and MARKER not in target.read_text(errors="replace"):
            raise HookConflict(f"{target} exists and was not written by Agatha")
        target.write_text(
            f'#!/bin/sh\n{MARKER}\nexec {interpreter_command()} hook git {name} "$@"\n'
        )
        target.chmod(0o755)
        written.append(target)
    session.ensure_gitignore(repo)
    return written
