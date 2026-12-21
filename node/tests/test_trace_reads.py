"""Reads in a level-3 trace (decision 0131).

At trace level 3 the `PostToolUse` hook records Claude Code's Read, Grep and Glob
calls as `step.recorded`: the path read or searched, Grep's and Glob's pattern
(and Grep's glob), and a `file` anchor when the path is inside the repository.
What the tool returned is never recorded. The payloads are those Claude Code
2.1.309 sent (fixtures/claude-code/post-tool-use-reads.json).
"""

import json
from pathlib import Path
from typing import Any

import pytest
from agatha_node import hooks, session
from agatha_node.cli import main
from agatha_node.gateway import Gateway, find_repo
from nodekit import FIXTURES, Fleet, found_team, git

LUIS = "n_luis_mac"
FAKE_KEY = "AK" + "IA" + "Q3EXAMPLE7FAKE12"  # assembled: no token-shaped literal in the repo
RECORDED = json.loads((FIXTURES / "claude-code" / "post-tool-use-reads.json").read_text())


@pytest.fixture(autouse=True)
def no_daemon(monkeypatch: pytest.MonkeyPatch) -> None:
    """Gateways reach no daemon: steps wait in the outbox and are emitted in-process."""
    monkeypatch.setenv("AGATHA_API_URL", "http://127.0.0.1:1")


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, nodes={LUIS: "p_luis"})


def linked_repo(fleet: Fleet, path: Path) -> Path:
    """The repository the payloads were recorded in: notes, docs and src."""
    path.mkdir()
    git(path, "init", "-q", "--initial-branch=main")
    git(path, "remote", "add", "origin", "git@github.com:acme/api.git")
    (path / "docs").mkdir()
    (path / "docs" / "PHASES.md").write_text("# Phases\nphase 6\n")
    (path / "src").mkdir()
    (path / "src" / "limiter.py").write_text("def limit():\n    return 10  # TODO fix\n")
    (path / "notes.txt").write_text("a\nb\nc\nd\ne\nf\n")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "init")
    home = str(fleet.homes[LUIS].root)
    assert main(["--home", home, "repo", "link", "--path", str(path)]) == 0
    return path


def start(fleet: Fleet, repo: Path, agent: str, level: int) -> str:
    gateway = Gateway(fleet.homes[LUIS], repo=find_repo(repo))
    try:
        return session.start(gateway, fleet.task, "claude-code", level, session.Agent(agent)).id
    finally:
        gateway.close()


def post_tool_use(
    fleet: Fleet, name: str, repo: Path, agent: str, cwd: Path | None = None, **tool_input: Any
) -> str:
    """Run the hook with a recorded payload, in `repo` (or `cwd`), changing `tool_input`."""
    text = json.dumps(RECORDED[name]).replace("{{cwd}}", str(repo))
    payload = json.loads(text.replace("{{claude_session}}", agent))
    payload["cwd"] = str(cwd or repo)
    payload["tool_input"].update(tool_input)
    return hooks.run_claude_code(fleet.homes[LUIS], "PostToolUse", json.dumps(payload), {})


def recorded_steps(fleet: Fleet, repo: Path) -> list[dict[str, Any]]:
    gateway = Gateway(fleet.homes[LUIS], repo=find_repo(repo))
    try:
        gateway.flush_here()
    finally:
        gateway.close()
    with fleet.node(LUIS) as node:
        return [e["data"] for e in node.store.valid_events() if e["type"] == "step.recorded"]


def test_a_level_3_session_records_reads_greps_and_globs_with_file_anchors(
    fleet: Fleet, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = linked_repo(fleet, tmp_path / "api")
    linked = find_repo(repo)
    assert linked is not None
    head = git(repo, "rev-parse", "HEAD")
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    session_id = start(fleet, repo, "cc-r", 3)
    quiet = start(fleet, repo, "cc-quiet", 2)

    for name in RECORDED:  # as recorded: Read gives absolute paths, Grep and Glob relative ones
        assert post_tool_use(fleet, name, repo, "cc-r") == ""
    # Grep from a subdirectory with no path searches that directory.
    post_tool_use(fleet, "grep_glob_content", repo, "cc-r", cwd=repo / "src")
    # A file outside the repository: its path, the home directory shown as ~, and no anchor.
    plan = home / ".claude" / "plans" / "plan.md"
    post_tool_use(fleet, "read", repo, "cc-r", file_path=str(plan))
    # Patterns are redacted like commands.
    post_tool_use(fleet, "grep_path", repo, "cc-r", pattern=FAKE_KEY)
    # A level-2 session records no read.
    post_tool_use(fleet, "read", repo, "cc-quiet")

    def anchor(path: str) -> dict[str, str]:
        return {"kind": "file", "repo": linked.link.repo, "path": path, "commit": head}

    read = {"tool": "Read", "access": "read"}
    grep = {"tool": "Grep", "access": "read"}
    glob = {"tool": "Glob", "access": "read"}
    steps = recorded_steps(fleet, repo)
    assert {s["session"] for s in steps} == {session_id} and quiet != session_id
    assert [{k: v for k, v in s.items() if k != "session"} for s in steps] == [
        {**read, "path": "notes.txt", "anchors": [anchor("notes.txt")]},
        {**read, "path": "docs/PHASES.md", "anchors": [anchor("docs/PHASES.md")]},
        {**grep, "pattern": "TODO", "path": "src", "anchors": [anchor("src")]},
        {**grep, "pattern": "phase", "glob": "*.md", "path": ".", "anchors": []},
        {**glob, "pattern": "**/*.py", "path": ".", "anchors": []},
        {**glob, "pattern": "*.md", "path": "docs", "anchors": [anchor("docs")]},
        {**grep, "pattern": "phase", "glob": "*.md", "path": "src", "anchors": [anchor("src")]},
        {**read, "path": "~/.claude/plans/plan.md", "anchors": []},
        {**grep, "pattern": "[REDACTED]", "path": "src", "anchors": [anchor("src")]},
    ]
    with fleet.node(LUIS) as node:
        stored = b"".join(row.body for row in node.store.rows())
        doc = node.state().doc
    assert b"phase 6" not in stored  # what Read and Grep returned
    assert FAKE_KEY.encode() not in stored
    assert doc["sessions"][session_id]["steps"] == 9
    assert doc["sessions"][quiet]["steps"] == 0
    assert doc["invalid_by_authority"] == []
