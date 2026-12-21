"""Trace levels set by a person and honored when sessions start (decision 0127).

`agatha trace set --scope S --level N` drafts `trace_level.changed` for the
person's passkey. A session started without an explicit level starts at the
level in force for its task's initiative, else the team's, else 2: from the CLI,
the MCP tool and `session.start`. An explicit level still wins.
"""

import json
import re
from pathlib import Path
from typing import Any

import anyio
import pytest
from agatha_core.validate import Status
from agatha_node import drafts, hooks, session
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.gateway import Gateway, find_repo
from agatha_node.mcp_server import build_server
from mcp import Client
from nodekit import FIXTURES, Fleet, found_team, git

LUIS = "n_luis_mac"
ANA = "n_ana_mac"
PORT = "1"  # nothing listens there: the CLI warns that serve is not running


@pytest.fixture(autouse=True)
def no_daemon(monkeypatch: pytest.MonkeyPatch) -> None:
    """Gateways reach no daemon: `session.started` is signed in-process."""
    monkeypatch.setenv("AGATHA_API_URL", "http://127.0.0.1:1")


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, nodes={LUIS: "p_luis", ANA: "p_ana"})


def linked_repo(home: Home, path: Path) -> Path:
    path.mkdir()
    git(path, "init", "-q", "--initial-branch=main")
    git(path, "remote", "add", "origin", "git@github.com:acme/api.git")
    (path / "README.md").write_text("api\n")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "init")
    assert main(["--home", str(home.root), "repo", "link", "--path", str(path)]) == 0
    return path


def cli(home: Home, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(["--home", str(home.root), *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def sign_drafts(fleet: Fleet) -> None:
    """Sign p_luis's drafts as the page does, with his software passkey (test-only)."""
    person = fleet.team.people["p_luis"]
    with fleet.node(LUIS) as node:
        for draft in drafts.team_drafts(node.home, node.team):
            assert draft.id is not None
            event = drafts.signed_event(
                draft, person.authenticator.signature_for(draft.id, person.key)
            )
            assert node.submit(event).status is Status.VALID
            drafts.remove(node.home, draft)
        node.refresh()


def start(fleet: Fleet, repo: Path, task: str, agent: str, level: int | None = None) -> int:
    gateway = Gateway(fleet.homes[LUIS], repo=find_repo(repo))
    try:
        return session.start(gateway, task, "claude-code", level, session.Agent(agent)).trace_level
    finally:
        gateway.close()


def test_sessions_start_at_the_level_in_force_for_their_task(
    fleet: Fleet, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = fleet.homes[LUIS]
    repo = linked_repo(home, tmp_path / "api")
    with fleet.node(LUIS) as node:
        other = fleet.team.task(node.store, fleet.team.initiative(node.store, []), "Other")
        node.refresh()
    assert start(fleet, repo, fleet.task, "cc-0") == 2  # nothing set: level 2

    code, stdout, stderr = cli(home, capsys, "trace", "set", "--level", "1", "--port", PORT)
    assert code == 0, stderr
    assert re.search(r"^draft [0-9a-f]{8}  trace_level\.changed  level 1 \(team\)$", stdout, re.M)
    assert re.search(r"http://localhost:1/sign#s=[A-Za-z0-9_-]+", stdout)
    argv = ["trace", "set", "--scope", fleet.initiative[7:15], "--level", "3", "--port", PORT]
    code, stdout, stderr = cli(home, capsys, *argv)
    assert code == 0, stderr
    assert f"level 3 (initiative {fleet.initiative[7:15]})" in stdout
    sign_drafts(fleet)
    with fleet.node(LUIS) as node:
        doc = node.state().doc
    assert doc["trace_levels"] == {"team": 1, fleet.initiative: 3}
    assert doc["invalid_by_authority"] == []

    # The initiative's level, else the team's; an explicit level still wins.
    assert start(fleet, repo, fleet.task, "cc-1") == 3
    assert start(fleet, repo, other, "cc-2") == 1
    assert start(fleet, repo, fleet.task, "cc-3", level=2) == 2

    # The CLI says the level it started at.
    argv = ["session", "start", "--task", other, "--path", str(repo)]
    code, stdout, stderr = cli(home, capsys, *argv)
    assert code == 0, stderr
    assert re.search(r"^session sha256:[0-9a-f]{64} started on task .* at trace level 1$", stdout)
    code, stdout, _ = cli(home, capsys, *argv, "--trace-level", "3")
    assert code == 0 and stdout.rstrip().endswith("at trace level 3")

    # The MCP tool, without a level: level 3, so its commands are recorded as steps.
    gateway = Gateway(home, repo=find_repo(repo))
    server = build_server(lambda: gateway, "claude-code", session.Agent("cc-mcp"))

    async def call() -> dict[str, Any]:
        async with Client(server) as client:
            result = await client.call_tool("agatha_start_session", {"task": fleet.task})
            assert not result.is_error, result.content
            content: dict[str, Any] = result.structured_content or {}
            return content

    started = anyio.run(call)
    assert started["trace_level"] == 3
    payload = (FIXTURES / "claude-code" / "post-tool-use-bash.json").read_text()
    payload = payload.replace("{{cwd}}", str(repo)).replace("{{claude_session}}", "cc-mcp")
    hooks.run_claude_code(home, "PostToolUse", payload.replace("{{command}}", "uv run pytest"), {})
    assert gateway.flush_here() == 1  # the daemon is down: the step waited in the outbox
    with fleet.node(LUIS) as node:
        steps = [e for e in node.store.valid_events() if e["type"] == "step.recorded"]
    assert [s["data"]["session"] for s in steps] == [started["session"]]
    gateway.close()


def test_trace_set_needs_admin_or_decider_and_a_known_scope(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    ana = fleet.homes[ANA]  # p_ana holds dev only
    code, _, stderr = cli(ana, capsys, "trace", "set", "--level", "3", "--port", PORT)
    assert code == 2
    assert "p_ana is not an admin or a decider of team: trace_level.changed needs one" in stderr
    luis = fleet.homes[LUIS]
    code, _, stderr = cli(luis, capsys, "trace", "set", "--scope", "0000", "--level", "3")
    assert code == 2 and "no initiative 0000" in stderr
    with pytest.raises(SystemExit) as exited:
        cli(luis, capsys, "trace", "set", "--level", "4")
    assert exited.value.code == 2 and "invalid choice" in capsys.readouterr().err
    with fleet.node(ANA) as node:
        assert drafts.team_drafts(node.home, node.team) == []


def test_the_hook_records_steps_only_for_a_level_3_session(fleet: Fleet, tmp_path: Path) -> None:
    home = fleet.homes[LUIS]
    repo = linked_repo(home, tmp_path / "api")
    assert start(fleet, repo, fleet.task, "cc-two") == 2
    payload = (FIXTURES / "claude-code" / "post-tool-use-bash.json").read_text()
    payload = payload.replace("{{cwd}}", str(repo)).replace("{{claude_session}}", "cc-two")
    out = hooks.run_claude_code(home, "PostToolUse", payload.replace("{{command}}", "ls"), {})
    assert out == ""
    assert not (repo / ".agatha" / "outbox").exists() or not any(
        (repo / ".agatha" / "outbox").iterdir()
    )
    with fleet.node(LUIS) as node:
        assert [e for e in node.store.valid_events() if e["type"] == "step.recorded"] == []
    record = json.loads((repo / ".agatha" / "agents" / "cc-two.json").read_text())
    assert record["session"]["trace_level"] == 2
