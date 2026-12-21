"""Per-agent session state (docs/decisions/0052, Agatha decision 40b80c99).

Several Claude Code sessions work in one checkout or in worktrees of it. Each
agent is keyed by its Claude Code session id: the hooks get it in the payload,
the MCP server, Bash commands and git hooks get it as CLAUDE_CODE_SESSION_ID.
The MCP server runs in the main checkout and finds the agent's worktree from
the client's roots (fixtures/claude-code/mcp-roots.json, recorded from Claude
Code 2.1.308).
"""

import json
import os
import subprocess
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

import anyio
import pytest
from agatha_node import hooks, session
from agatha_node.cli import main
from agatha_node.gateway import Gateway, find_repo
from agatha_node.mcp_server import build_server
from agatha_node.session import Agent
from mcp import Client
from mcp_types import ListRootsResult
from nodekit import FIXTURES, Fleet, found_team, git, running_daemon

TOOL = "claude-code"
PID = "4242"


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})


@pytest.fixture
def daemon(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    with running_daemon(fleet.homes["n_luis_mac"]) as url:
        monkeypatch.setenv("AGATHA_API_URL", url)  # hooks and CLI calls run in-process
        yield url


def home_arg(fleet: Fleet) -> list[str]:
    return ["--home", str(fleet.homes["n_luis_mac"].root)]


def linked_repo(fleet: Fleet, path: Path, origin: str = "acme/api") -> Path:
    path.mkdir()
    git(path, "init", "-q", "--initial-branch=main")
    git(path, "remote", "add", "origin", f"git@github.com:{origin}.git")
    (path / "src").mkdir()
    (path / "src" / "limiter.py").write_text("RATE = 10\n")
    assert main([*home_arg(fleet), "repo", "link", "--path", str(path)]) == 0
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "Initial commit")  # .agatha/repo.toml is tracked
    return path


@pytest.fixture
def repo(fleet: Fleet, tmp_path: Path) -> Path:
    path = linked_repo(fleet, tmp_path / "api")
    assert main([*home_arg(fleet), "hooks", "install", "--tool", "git", "--path", str(path)]) == 0
    git(path, "add", ".agatha/.gitignore")
    git(path, "commit", "-q", "-m", "Ignore local Agatha state")
    return path


@pytest.fixture
def worktree(repo: Path, tmp_path: Path) -> Path:
    path = tmp_path / "api" / ".claude" / "worktrees" / "feature"
    git(repo, "worktree", "add", "-q", "-b", "feature", str(path))
    (path / "src" / "limiter.py").write_text("RATE = 20\n")
    git(path, "commit", "-q", "-am", "Raise the rate")
    return path


def second_task(fleet: Fleet) -> str:
    with fleet.node("n_luis_mac") as node:
        task = fleet.team.task(node.store, fleet.initiative, "Second task")
        node.refresh()
    return task


# -- Claude Code, as recorded ----------------------------------------------------


def hook(fleet: Fleet, event: str, fixture: str, cwd: Path, claude_session: str) -> str:
    """Run a hook in-process with a recorded payload and Claude Code's CLAUDE_PID."""
    payload = (FIXTURES / "claude-code" / fixture).read_text()
    payload = payload.replace("{{cwd}}", str(cwd)).replace("{{claude_session}}", claude_session)
    return hooks.run_claude_code(fleet.homes["n_luis_mac"], event, payload, {"CLAUDE_PID": PID})


def recorded_roots(worktree: Path, add_dir: Path) -> ListRootsResult:
    """The roots Claude Code 2.1.308 answered in a worktree session, for these paths."""
    recorded = json.loads((FIXTURES / "claude-code" / "mcp-roots.json").read_text())
    answer = json.dumps(recorded["modern"]["retry"]["params"]["inputResponses"]["roots"])
    answer = answer.replace("{{worktree}}", quote(str(worktree)))
    answer = answer.replace("{{add_dir}}", quote(str(add_dir)))
    return ListRootsResult.model_validate(json.loads(answer))


def recorded_add_dir_roots(worktree: Path, main: Path, add_dir: Path) -> ListRootsResult:
    """The roots Claude Code 2.1.308 answered for a worktree session with an `--add-dir`
    inside the main checkout (`{{main}}/node`) and another outside it."""
    recorded = json.loads((FIXTURES / "claude-code" / "mcp-roots.json").read_text())
    answer = json.dumps(recorded["add_dir_in_main"]["roots_list_result"]["result"])
    for name, path in (("worktree", worktree), ("main", main), ("add_dir", add_dir)):
        answer = answer.replace("{{" + name + "}}", quote(str(path)))
    return ListRootsResult.model_validate(json.loads(answer))


def roots_of(*paths: Path) -> ListRootsResult:
    return ListRootsResult.model_validate({"roots": [{"uri": p.as_uri()} for p in paths]})


class Mcp:
    """`agatha mcp` of one Claude Code session: the server runs in `cwd` (the main
    checkout) with that session's CLAUDE_CODE_SESSION_ID; the client lists `roots`."""

    def __init__(
        self,
        fleet: Fleet,
        daemon: str,
        cwd: Path,
        claude_session: str | None,
        roots: ListRootsResult | None,
        mode: str = "auto",
        parent_pid: int | None = None,
    ) -> None:
        home = fleet.homes["n_luis_mac"]
        repo = find_repo(cwd)
        agent = Agent(claude_session)
        self.server = build_server(
            lambda: Gateway(home, repo=repo, base_url=daemon), TOOL, agent, parent_pid
        )
        self.roots = roots
        self.mode = mode

    def call(self, name: str, args: dict[str, Any] | None = None) -> tuple[bool, Any]:
        async def list_roots(context: Any) -> ListRootsResult:
            assert self.roots is not None
            return self.roots

        async def run() -> tuple[bool, Any]:
            callback = list_roots if self.roots is not None else None
            async with Client(self.server, list_roots_callback=callback, mode=self.mode) as c:
                result = await c.call_tool(name, args or {})
            if result.is_error:
                return False, " ".join(getattr(b, "text", "") for b in result.content)
            return True, result.structured_content

        return anyio.run(run)

    def ok(self, name: str, args: dict[str, Any] | None = None) -> Any:
        succeeded, value = self.call(name, args)
        assert succeeded, value
        return value


def commit(path: Path, message: str, claude_session: str | None = None) -> list[str]:
    """Commit as a Bash command of that Claude Code session; the trailers it got."""
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "Dev",
        "GIT_AUTHOR_EMAIL": "dev@example.com",
        "GIT_COMMITTER_NAME": "Dev",
        "GIT_COMMITTER_EMAIL": "dev@example.com",
    }
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    if claude_session is not None:
        env |= {"CLAUDE_CODE_SESSION_ID": claude_session, "CLAUDE_PID": PID}
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", message], cwd=path, env=env, check=True
    )
    body = git(path, "log", "-1", "--format=%(trailers:key=Agatha-Session,valueonly)")
    return [line for line in body.splitlines() if line]


def state(fleet: Fleet) -> dict[str, Any]:
    with fleet.node("n_luis_mac") as node:
        doc: dict[str, Any] = node.state().doc
    return doc


def agent_events(fleet: Fleet, type_: str) -> list[dict[str, Any]]:
    with fleet.node("n_luis_mac") as node:
        return [e for e in node.store.valid_events() if e["type"] == type_]


def agent_files(path: Path) -> Sequence[str]:
    folder = path / ".agatha" / "agents"
    return sorted(p.name for p in folder.glob("*.json")) if folder.exists() else []


# -- parallel agents -------------------------------------------------------------


def test_parallel_agents_in_one_checkout_keep_their_own_sessions(
    fleet: Fleet, repo: Path, daemon: str
) -> None:
    other_task = second_task(fleet)
    for claude_session in ("cc-a", "cc-b"):
        out = json.loads(hook(fleet, "SessionStart", "session-start.json", repo, claude_session))
        assert "agatha_start_session" in out["hookSpecificOutput"]["additionalContext"]
    a = Mcp(fleet, daemon, repo, "cc-a", roots_of(repo))
    b = Mcp(fleet, daemon, repo, "cc-b", roots_of(repo))
    session_a = a.ok("agatha_start_session", {"task": fleet.task})["session"]
    session_b = b.ok("agatha_start_session", {"task": other_task})["session"]
    assert session_a != session_b
    assert not (repo / ".agatha" / "current-session").exists()
    assert agent_files(repo) == ["cc-a.json", "cc-b.json"]
    assert git(repo, "status", "--porcelain", "--untracked-files=all") == ""

    # Each agent's SessionStart, commits and MCP records land on its own session.
    out = json.loads(hook(fleet, "SessionStart", "session-start.json", repo, "cc-b"))
    assert session_b in out["hookSpecificOutput"]["additionalContext"]
    assert commit(repo, "Work of a", "cc-a") == [session_a]
    assert commit(repo, "Work of b", "cc-b") == [session_b]
    a.ok("agatha_record_evidence", {"kind": "tests", "result": "pass"})
    b.ok("agatha_record_attempt", {"result": "discarded", "note": "too slow"})
    [evidence] = agent_events(fleet, "evidence.recorded")
    [attempt] = agent_events(fleet, "attempt.recorded")
    assert evidence["data"]["session"] == session_a
    assert attempt["data"]["session"] == session_b

    # a's SessionEnd ends a's session only.
    hook(fleet, "SessionEnd", "session-end.json", repo, "cc-a")
    sessions = state(fleet)["sessions"]
    assert sessions[session_a]["state"] == "ended"
    assert sessions[session_b]["state"] == "started"
    assert agent_files(repo) == ["cc-b.json"]
    assert commit(repo, "Later work of b", "cc-b") == [session_b]
    assert commit(repo, "a is gone", "cc-a") == []
    assert state(fleet)["invalid_by_authority"] == []


def test_an_agent_never_reads_the_checkout_marker(
    fleet: Fleet, repo: Path, daemon: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A person's terminal (no agent key) keeps using .agatha/current-session.
    start = [*home_arg(fleet), "session", "start", "--task", fleet.task, "--path", str(repo)]
    assert main(start) == 0
    marker = (repo / ".agatha" / "current-session").read_text().strip()
    assert commit(repo, "From the terminal") == [marker]

    # An agent with a key and no session of its own gets nothing from it.
    assert commit(repo, "From an agent", "cc-z") == []
    out = json.loads(hook(fleet, "SessionStart", "session-start.json", repo, "cc-z"))
    assert marker not in out["hookSpecificOutput"]["additionalContext"]
    succeeded, error = Mcp(fleet, daemon, repo, "cc-z", roots_of(repo)).call(
        "agatha_record_evidence", {"kind": "tests", "result": "pass"}
    )
    assert not succeeded and "no Agatha session for this agent" in error
    hook(fleet, "SessionEnd", "session-end.json", repo, "cc-z")
    assert state(fleet)["sessions"][marker]["state"] == "started"

    # `agatha session` run by the agent from Bash uses the agent's own state.
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cc-z")
    assert main(start) == 0
    assert agent_files(repo) == ["cc-z.json"]
    [mine] = commit(repo, "Agent work", "cc-z")
    assert mine != marker
    assert main([*home_arg(fleet), "session", "end", "--path", str(repo)]) == 0
    sessions = state(fleet)["sessions"]
    assert sessions[mine]["state"] == "ended" and sessions[marker]["state"] == "started"
    assert (repo / ".agatha" / "current-session").read_text().strip() == marker


# -- the MCP server's repository --------------------------------------------------


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_mcp_server_in_the_main_checkout_acts_on_the_worktree_of_its_roots(
    fleet: Fleet, repo: Path, worktree: Path, daemon: str, tmp_path: Path, mode: str
) -> None:
    # "auto" opens 2026-07-28, where roots come back in an input_required round;
    # "legacy" is the initialize handshake, where the server sends roots/list.
    add_dir = tmp_path / "Application Support" / "notes"
    add_dir.mkdir(parents=True)
    agent = Mcp(fleet, daemon, repo, "cc-w", recorded_roots(worktree, add_dir), mode)
    session_id = agent.ok("agatha_start_session", {"task": fleet.task})["session"]
    assert agent_files(worktree) == ["cc-w.json"]
    assert agent_files(repo) == [] and not (repo / ".agatha" / "current-session").exists()

    out = json.loads(hook(fleet, "SessionStart", "session-start.json", worktree / "src", "cc-w"))
    assert session_id in out["hookSpecificOutput"]["additionalContext"]
    assert commit(worktree, "Worktree work", "cc-w") == [session_id]

    proposed = agent.ok(
        "agatha_propose_decision",
        {
            "subject": "Rate",
            "alternatives": ["10", "20"],
            "recommended": 1,
            "files": ["src/limiter.py"],
        },
    )
    [event] = [e for e in agent_events(fleet, "decision.proposed") if e["id"] == proposed["id"]]
    assert event["data"]["anchors"][0]["commit"] == git(worktree, "rev-parse", "HEAD")
    assert event["data"]["anchors"][0]["commit"] != git(repo, "rev-parse", "HEAD")

    ended = agent.ok("agatha_end_session")
    assert ended["session"] == session_id
    assert state(fleet)["sessions"][session_id]["state"] == "ended"


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_roots_inside_one_repository_are_one_the_sessions_worktree(
    fleet: Fleet, repo: Path, worktree: Path, daemon: str, tmp_path: Path, mode: str
) -> None:
    # Decision 0108: the desktop app added the main checkout's node/ directory to a
    # worktree session; both roots resolve to linked checkouts of one repository.
    (repo / "node").mkdir()
    add_dir = tmp_path / "Application Support" / "notes"
    add_dir.mkdir(parents=True)
    roots = recorded_add_dir_roots(worktree, repo, add_dir)
    assert str(roots.roots[1].uri).endswith("/api/node")
    agent = Mcp(fleet, daemon, repo, "cc-d", roots, mode)
    session_id = agent.ok("agatha_start_session", {"task": fleet.task})["session"]
    assert agent_files(worktree) == ["cc-d.json"] and agent_files(repo) == []
    assert commit(worktree, "Worktree work", "cc-d") == [session_id]
    evidence = agent.ok(
        "agatha_record_evidence", {"kind": "tests", "result": "passed", "files": ["src/limiter.py"]}
    )
    [event] = [e for e in agent_events(fleet, "evidence.recorded") if e["id"] == evidence["id"]]
    assert event["data"]["session"] == session_id
    assert event["data"]["refs"][0]["commit"] == git(worktree, "rev-parse", "HEAD")
    ended = agent.ok("agatha_end_session", {"summary": "done"})
    assert ended["session"] == session_id
    assert state(fleet)["sessions"][session_id]["state"] == "ended"


def test_roots_of_one_checkout_or_one_remote_are_one_the_first(
    fleet: Fleet, repo: Path, daemon: str, tmp_path: Path
) -> None:
    (repo / "src" / "deep").mkdir()
    main_only = Mcp(fleet, daemon, repo, "cc-m", roots_of(repo / "src" / "deep", repo))
    session_id = main_only.ok("agatha_start_session", {"task": fleet.task})["session"]
    assert agent_files(repo) == ["cc-m.json"]
    main_only.ok("agatha_end_session")
    # Two clones of the same remote, linked to the same team: one repository.
    clone = linked_repo(fleet, tmp_path / "api-clone")
    both = Mcp(fleet, daemon, repo, "cc-c", roots_of(clone, repo))
    other = both.ok("agatha_start_session", {"task": fleet.task})["session"]
    assert other != session_id
    assert agent_files(clone) == ["cc-c.json"] and agent_files(repo) == ["cc-m.json"]


def test_roots_without_exactly_one_linked_repository_fail_visibly(
    fleet: Fleet, repo: Path, daemon: str, tmp_path: Path
) -> None:
    elsewhere = tmp_path / "notes"
    elsewhere.mkdir()
    web = linked_repo(fleet, tmp_path / "web", origin="acme/web")
    none = Mcp(fleet, daemon, repo, "cc-1", roots_of(elsewhere))
    succeeded, error = none.call("agatha_start_session", {"task": fleet.task})
    assert not succeeded and "no linked repository among the client's roots" in error
    two = Mcp(fleet, daemon, repo, "cc-1", roots_of(repo, web))
    succeeded, error = two.call("agatha_start_session", {"task": fleet.task})
    assert not succeeded and "more than one linked repository" in error
    assert agent_events(fleet, "session.started") == []
    assert agent_files(repo) == [] and agent_files(web) == []
    # A proposal without files needs no repository.
    assert none.ok("agatha_propose_task", {"initiative": fleet.initiative, "title": "Later"})

    # A client without roots: the server's own repository, as before.
    legacy = Mcp(fleet, daemon, repo, "cc-1", None)
    session_id = legacy.ok("agatha_start_session", {"task": fleet.task})["session"]
    assert (
        json.loads((repo / ".agatha" / "agents" / "cc-1.json").read_text())["session"]["id"]
        == session_id
    )


def test_after_continue_the_error_names_the_session_of_this_claude_code_process(
    fleet: Fleet, repo: Path, daemon: str
) -> None:
    hook(fleet, "SessionStart", "session-start.json", repo, "cc-resumed")
    started = Mcp(fleet, daemon, repo, "cc-resumed", roots_of(repo))
    session_id = started.ok("agatha_start_session", {"task": fleet.task})["session"]
    # The MCP server kept the startup id; its parent is the Claude Code process.
    stale = Mcp(fleet, daemon, repo, "cc-startup", roots_of(repo), parent_pid=int(PID))
    succeeded, error = stale.call("agatha_record_evidence", {"kind": "tests", "result": "pass"})
    assert not succeeded
    assert "--continue" in error and session_id in error
    assert "agatha session end --session" in error


# -- /clear --------------------------------------------------------------------


def test_clear_keeps_the_agatha_session_for_mcp_bash_and_hooks(
    fleet: Fleet, repo: Path, daemon: str
) -> None:
    hook(fleet, "SessionStart", "session-start.json", repo, "cc-0")
    mcp = Mcp(fleet, daemon, repo, "cc-0", roots_of(repo))  # keeps its spawn id after /clear
    session_id = mcp.ok("agatha_start_session", {"task": fleet.task})["session"]

    hook(fleet, "SessionEnd", "session-end-clear.json", repo, "cc-0")
    assert state(fleet)["sessions"][session_id]["state"] == "started"
    out = json.loads(hook(fleet, "SessionStart", "session-start-clear.json", repo, "cc-1"))
    assert session_id in out["hookSpecificOutput"]["additionalContext"]
    assert agent_files(repo) == ["cc-0.json"]

    assert commit(repo, "After clear", "cc-1") == [session_id]
    mcp.ok("agatha_record_attempt", {"result": "accepted"})
    [attempt] = agent_events(fleet, "attempt.recorded")
    assert attempt["data"]["session"] == session_id

    hook(fleet, "SessionEnd", "session-end.json", repo, "cc-1")
    assert state(fleet)["sessions"][session_id]["state"] == "ended"
    assert agent_files(repo) == []
    assert commit(repo, "After exit", "cc-1") == []


def test_clear_without_a_session_still_links_the_mcp_server(
    fleet: Fleet, repo: Path, daemon: str
) -> None:
    hook(fleet, "SessionStart", "session-start.json", repo, "cc-0")
    hook(fleet, "SessionEnd", "session-end-clear.json", repo, "cc-0")
    hook(fleet, "SessionStart", "session-start-clear.json", repo, "cc-1")
    session_id = Mcp(fleet, daemon, repo, "cc-0", roots_of(repo)).ok(
        "agatha_start_session", {"task": fleet.task}
    )["session"]
    assert commit(repo, "Started after clear", "cc-1") == [session_id]


# -- ending sessions by id ---------------------------------------------------------


def test_cli_ends_a_session_by_id_with_a_summary(
    fleet: Fleet, repo: Path, daemon: str, capsys: pytest.CaptureFixture[str]
) -> None:
    hook(fleet, "SessionStart", "session-start.json", repo, "cc-gone")
    session_id = Mcp(fleet, daemon, repo, "cc-gone", roots_of(repo)).ok(
        "agatha_start_session", {"task": fleet.task}
    )["session"]
    capsys.readouterr()
    argv = [*home_arg(fleet), "session", "end", "--session", session_id[7:19], "--path", str(repo)]
    assert main([*argv, "--summary", "Left open by a crashed session."]) == 0
    out = capsys.readouterr().out
    assert f"session {session_id} ended" in out
    assert "summary not recorded" in out  # this node has no registered encryption key
    assert state(fleet)["sessions"][session_id]["state"] == "ended"
    assert commit(repo, "No longer linked", "cc-gone") == []

    assert main(argv) == 2
    assert "is ended, not started" in capsys.readouterr().err
    unknown = [*home_arg(fleet), "session", "end", "--session", "0123abcd", "--path", str(repo)]
    assert main(unknown) == 2
    assert "no session 0123abcd" in capsys.readouterr().err


# -- the main checkout and worktrees (decision 0132) ------------------------------

WORKTREE = "Work in a worktree: open the chat with a worktree, or create one before starting."


def test_starting_in_the_main_checkout_on_its_default_branch_warns(
    fleet: Fleet, repo: Path, worktree: Path, daemon: str
) -> None:
    # SessionStart, with or without a queue to offer from, in the main checkout on main.
    out = json.loads(hook(fleet, "SessionStart", "session-start.json", repo, "cc-main"))
    text = out["hookSpecificOutput"]["additionalContext"]
    assert text.startswith("No Agatha session is active in this repository.")
    assert (
        text.splitlines()[-1]
        == f"{repo} is the main checkout, on its default branch main. {WORKTREE}"
    )
    out = json.loads(hook(fleet, "SessionStart", "session-start.json", worktree, "cc-wt"))
    assert WORKTREE not in out["hookSpecificOutput"]["additionalContext"]

    # agatha_start_session warns, and the session starts all the same.
    started = Mcp(fleet, daemon, repo, "cc-main", roots_of(repo)).ok(
        "agatha_start_session", {"task": fleet.task}
    )
    assert (
        started["warning"] == f"{repo} is the main checkout, on its default branch main. {WORKTREE}"
    )
    assert state(fleet)["sessions"][started["session"]]["state"] == "started"
    started = Mcp(fleet, daemon, repo, "cc-wt", roots_of(worktree)).ok(
        "agatha_start_session", {"task": second_task(fleet)}
    )
    assert "warning" not in started

    # Another branch of the main checkout, or a default branch that is not main: no warning.
    git(repo, "switch", "-q", "-c", "topic")
    out = json.loads(hook(fleet, "SessionStart", "session-start.json", repo, "cc-topic"))
    assert WORKTREE not in out["hookSpecificOutput"]["additionalContext"]
    git(repo, "switch", "-q", "main")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk")
    out = json.loads(hook(fleet, "SessionStart", "session-start.json", repo, "cc-trunk"))
    assert WORKTREE not in out["hookSpecificOutput"]["additionalContext"]


def test_a_session_started_in_the_main_checkout_follows_its_agent_into_a_worktree(
    fleet: Fleet, repo: Path, daemon: str
) -> None:
    # The criterion 5 run: the chat began in the main checkout, started its session
    # there, then created a worktree and worked in it.
    hook(fleet, "SessionStart", "session-start.json", repo, "cc-b2")
    agent = Mcp(fleet, daemon, repo, "cc-b2", roots_of(repo))
    session_id = agent.ok("agatha_start_session", {"task": fleet.task, "trace_level": 3})["session"]
    assert agent_files(repo) == ["cc-b2.json"]
    worktree = repo / ".claude" / "worktrees" / "b2"
    git(repo, "worktree", "add", "-q", "-b", "b2", str(worktree))

    # Its hooks and git hooks in the worktree find its session where it started.
    hook(fleet, "PostToolUse", "post-tool-use-write.json", worktree, "cc-b2")
    assert commit(worktree, "First commit", "cc-b2") == [session_id]
    assert agent_files(worktree) == []
    [step] = agent_events(fleet, "step.recorded")
    assert step["data"]["session"] == session_id
    assert step["data"]["anchors"][0]["path"] == "src/limiter.py"
    # Another agent in the worktree does not.
    assert commit(worktree, "Another agent", "cc-other") == []

    # Its SessionEnd in the worktree ends the session and drops its record.
    hook(fleet, "SessionEnd", "session-end.json", worktree, "cc-b2")
    assert state(fleet)["sessions"][session_id]["state"] == "ended"
    assert agent_files(repo) == [] and agent_files(worktree) == []
    assert commit(worktree, "After the session", "cc-b2") == []


def test_an_agent_recorded_in_two_other_checkouts_has_no_session(
    repo: Path, worktree: Path, tmp_path: Path
) -> None:
    # Never a guess: one record of the agent elsewhere in the clone, or none.
    other = tmp_path / "api" / ".claude" / "worktrees" / "other"
    git(repo, "worktree", "add", "-q", "-b", "other", str(other))
    found = find_repo(repo)
    assert found is not None
    for n, path in enumerate((worktree, other)):
        record = {"agent": "cc-x", "session": {"id": "sha256:" + str(n) * 64, "task": "t"}}
        (path / ".agatha" / "agents").mkdir(parents=True)
        (path / ".agatha" / "agents" / "cc-x.json").write_text(json.dumps(record))
    assert session.read_current(found, Agent("cc-x")) is None
    (other / ".agatha" / "agents" / "cc-x.json").unlink()
    current = session.read_current(found, Agent("cc-x"))
    assert current is not None and current.id == "sha256:" + "0" * 64
