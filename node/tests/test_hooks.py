"""A scripted Claude Code session (phase 3 acceptance, items 2 and 3).

The hooks run as Claude Code would run them: the commands written to
`.claude/settings.local.json` are executed in a shell with the recorded payloads
(fixtures/claude-code) on stdin, against a live daemon. Commits go through the
installed git hooks. The MCP server is registered through a fake `claude`
(fake_claude.py) that replays the recorded CLI.
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import anyio
import pytest
from agatha_core.validate import Status
from agatha_node.cli import main
from agatha_node.gateway import Gateway, find_repo
from agatha_node.ingest import Ingestor, IngestReport
from agatha_node.mcp_server import build_server
from agatha_node.session import Agent
from mcp import Client
from nodekit import FIXTURES, Cassette, Fleet, found_team, git, running_daemon

FAKE_KEY = "AK" + "IA" + "Q3EXAMPLE7FAKE12"  # assembled: no token-shaped literal in the repo
ENV_SECRET = "deploy-" + "s3cr3t-" + "0123456789"
AGATHA = f"{sys.executable} -m agatha_node"
FAKE_CLAUDE = Path(__file__).parent / "fake_claude.py"
LOCAL_SETTINGS = Path(".claude") / "settings.local.json"
EVENTS = ("SessionStart", "PostToolUse", "Stop", "SessionEnd")
MATCHER = "Bash|Edit|Write|MultiEdit|NotebookEdit|Read|Grep|Glob"  # decision 0131


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})


@pytest.fixture
def daemon(fleet: Fleet) -> Iterator[str]:
    with running_daemon(fleet.homes["n_luis_mac"]) as url:
        yield url


@pytest.fixture
def claude_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fake `claude` first on PATH; returns its state file (see fake_claude.py)."""
    bin_dir = tmp_path / "claude-bin"
    bin_dir.mkdir()
    wrapper = bin_dir / "claude"
    wrapper.write_text(
        f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(FAKE_CLAUDE))} "$@"\n'
    )
    wrapper.chmod(0o755)
    state = tmp_path / "fake-claude.json"
    monkeypatch.setenv("FAKE_CLAUDE_STATE", str(state))
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return state


def linked_repo(fleet: Fleet, path: Path) -> Path:
    path.mkdir()
    git(path, "init", "-q", "--initial-branch=main")
    git(path, "remote", "add", "origin", "git@github.com:acme/api.git")
    git(path, "commit", "-q", "--allow-empty", "-m", "Initial commit")
    home = str(fleet.homes["n_luis_mac"].root)
    assert main(["--home", home, "repo", "link", "--path", str(path)]) == 0
    return path


def install_claude_code(fleet: Fleet, path: Path) -> int:
    home = str(fleet.homes["n_luis_mac"].root)
    argv = ["--home", home, "hooks", "install", "--tool", "claude-code", "--path", str(path)]
    return main([*argv, "--command", AGATHA])


@pytest.fixture
def repo(fleet: Fleet, tmp_path: Path, claude_cli: Path) -> Path:
    path = linked_repo(fleet, tmp_path / "api")
    home = str(fleet.homes["n_luis_mac"].root)
    assert install_claude_code(fleet, path) == 0
    assert main(["--home", home, "hooks", "install", "--tool", "git", "--path", str(path)]) == 0
    return path


def environment(fleet: Fleet, api_url: str) -> dict[str, str]:
    return {
        **os.environ,
        "AGATHA_HOME": str(fleet.homes["n_luis_mac"].root),
        "AGATHA_API_URL": api_url,
        "DEPLOY_TOKEN": ENV_SECRET,
        "GIT_AUTHOR_NAME": "Dev",
        "GIT_AUTHOR_EMAIL": "dev@example.com",
        "GIT_COMMITTER_NAME": "Dev",
        "GIT_COMMITTER_EMAIL": "dev@example.com",
    }


def hook(repo: Path, env: dict[str, str], event: str, fixture: str, **values: str) -> str:
    """Run the command installed for `event` with a recorded payload on stdin."""
    settings = json.loads((repo / LOCAL_SETTINGS).read_text())
    (command,) = [h["command"] for g in settings["hooks"][event] for h in g["hooks"]]
    payload = (FIXTURES / "claude-code" / fixture).read_text()
    for key, value in {"cwd": str(repo), "claude_session": "cc-1", **values}.items():
        payload = payload.replace("{{" + key + "}}", value)
    result = subprocess.run(
        command, shell=True, cwd=repo, env=env, input=payload, capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def commit(repo: Path, env: dict[str, str], message: str) -> tuple[str, str]:
    subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", message], cwd=repo, env=env, check=True
    )
    sha = git(repo, "rev-parse", "HEAD")
    return sha, git(repo, "log", "-1", "--format=%B")


def mcp_call(gateway: Gateway, name: str, args: dict[str, Any]) -> Any:
    """A tool call to the MCP server of Claude Code session cc-1."""

    async def run() -> Any:
        async with Client(build_server(lambda: gateway, "claude-code", Agent("cc-1"))) as client:
            result = await client.call_tool(name, args)
            assert not result.is_error, result.content
            return result.structured_content

    return anyio.run(run)


def test_scripted_claude_code_session(
    fleet: Fleet, repo: Path, daemon: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGATHA_API_URL", daemon)  # for the in-process CLI calls
    env = environment(fleet, daemon)
    home = fleet.homes["n_luis_mac"]
    with fleet.node("n_luis_mac") as node:
        second = fleet.team.task(node.store, fleet.initiative, "Second task")
        node.refresh()

    out = json.loads(hook(repo, env, "SessionStart", "session-start.json"))
    context = out["hookSpecificOutput"]["additionalContext"]
    assert "agatha_start_session" in context and fleet.task in context

    # The agent starts a session through MCP, on the first task, at trace level 3.
    gateway = Gateway(home, repo=find_repo(repo), base_url=daemon)
    started = mcp_call(gateway, "agatha_start_session", {"task": fleet.task, "trace_level": 3})
    session = started["session"]
    record = repo / ".agatha" / "agents" / "cc-1.json"
    assert json.loads(record.read_text())["session"]["id"] == session
    assert not (repo / ".agatha" / "current-session").exists()
    agent_env = {**env, "CLAUDE_CODE_SESSION_ID": "cc-1"}  # Bash commands of cc-1

    out = json.loads(hook(repo, env, "SessionStart", "session-start.json"))
    assert session in out["hookSpecificOutput"]["additionalContext"]

    command = f"AWS_ACCESS_KEY_ID={FAKE_KEY} DEPLOY={ENV_SECRET} uv run pytest"
    hook(repo, env, "PostToolUse", "post-tool-use-bash.json", command=command)
    hook(repo, env, "PostToolUse", "post-tool-use-write.json", content=f"KEY = '{FAKE_KEY}'")
    first_sha, message = commit(repo, agent_env, "Add the limiter")
    assert f"Agatha-Session: {session}" in message
    hook(repo, env, "Stop", "stop.json")
    hook(repo, env, "SessionEnd", "session-end.json")
    assert not record.exists()
    _, message = commit(repo, agent_env, "After the session")
    assert "Agatha-Session" not in message

    # A second session on the other task, started from a person's terminal.
    code = main(
        ["--home", str(home.root), "session", "start", "--task", second, "--path", str(repo)]
    )
    assert code == 0
    second_session = (repo / ".agatha" / "current-session").read_text().strip()
    second_sha, message = commit(repo, env, "Second task work")
    assert f"Agatha-Session: {second_session}" in message
    assert main(["--home", str(home.root), "session", "end", "--path", str(repo)]) == 0

    with fleet.node("n_luis_mac") as node:
        events = node.store.valid_events()
        state = node.state().doc
        stored = b"".join(row.body for row in node.store.rows())
    mine = [e for e in events if e["actor"].get("tool") == "claude-code"]
    assert [e["type"] for e in mine] == [
        "session.started",
        "step.recorded",
        "step.recorded",
        "session.ended",
        "session.started",
        "session.ended",
    ]
    steps = [e["data"] for e in mine if e["type"] == "step.recorded"]
    assert "[REDACTED]" in steps[0]["command"] and "uv run pytest" in steps[0]["command"]
    assert steps[1]["anchors"][0]["path"] == "src/limiter.py"
    assert FAKE_KEY.encode() not in stored and ENV_SECRET.encode() not in stored
    assert state["sessions"][session]["state"] == "ended"
    assert state["sessions"][session]["steps"] == 2
    assert state["invalid_by_authority"] == []

    # Item 3: commits with the trailer link each PR to the right task.
    interactions = []
    for number, sha in ((21, first_sha), (22, second_sha)):
        pr = {
            "number": number,
            "state": "closed",
            "updated_at": f"2026-10-22T10:{number}:00Z",
            "merged_at": f"2026-10-22T10:{number}:00Z",
            "merge_commit_sha": "f" * 39 + str(number % 10),
        }
        interactions.append(
            {
                "request": {"method": "GET", "path": f"/repos/acme/api/pulls/{number}/commits"},
                "response": {
                    "status": 200,
                    "headers": {},
                    "body": [{"sha": sha, "commit": {"message": "squashed"}}],
                },
            }
        )
        interactions.append(
            {
                "request": {"method": "GET", "path": f"/repos/acme/api/pulls/{number}/reviews"},
                "response": {"status": 200, "headers": {}, "body": []},
            }
        )
        interactions.append(pr)
    pulls = [i for i in interactions if "request" not in i]
    cassette = Cassette("two_repos_before.json")
    cassette.doc["interactions"] = [
        {
            "request": {"method": "GET", "path": "/repos/acme/api/pulls"},
            "response": {"status": 200, "headers": {}, "body": pulls},
        },
        *[i for i in interactions if "request" in i],
    ]
    with fleet.node("n_luis_mac") as node:
        ingestor = Ingestor(node, cassette.client)
        report = IngestReport()
        linked = find_repo(repo)
        assert linked is not None
        ingestor.git_repo(repo, report)
        ingestor.github_repo(linked.link, report)
        assert report.emitted["commit"] == 2 and report.emitted["pr_merged"] == 2
        tasks = node.state().doc["tasks"]
    assert [pr["number"] for pr in tasks[fleet.task]["prs"]] == [21]
    assert [pr["number"] for pr in tasks[second]["prs"]] == [22]
    assert tasks[fleet.task]["state"] == tasks[second]["state"] == "done"


def test_with_the_daemon_down_drafts_wait_in_the_outbox(
    fleet: Fleet, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env = environment(fleet, "http://127.0.0.1:9")  # nothing listens on the discard port
    home = fleet.homes["n_luis_mac"]
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "cc-1")  # run from the agent's Bash
    code = main(
        [
            "--home",
            str(home.root),
            "session",
            "start",
            "--task",
            fleet.task,
            "--trace-level",
            "3",
            "--path",
            str(repo),
        ]
    )
    assert code == 0  # signed in-process: its id is needed for the trailer
    hook(repo, env, "PostToolUse", "post-tool-use-bash.json", command="make test")
    hook(repo, env, "SessionEnd", "session-end.json")
    queued = sorted((repo / ".agatha" / "outbox").glob("*.json"))
    assert len(queued) == 2
    assert main(["--home", str(home.root), "sync"]) == 0
    assert not list((repo / ".agatha" / "outbox").glob("*.json"))
    with fleet.node("n_luis_mac") as node:
        types = [e["type"] for e in node.store.valid_events() if e["actor"]["kind"] == "agent"]
        sessions = node.state().doc["sessions"]
    assert types == ["session.started", "step.recorded", "session.ended"]
    assert [s["state"] for s in sessions.values()] == ["ended"]


def test_hooks_never_block_and_log_failures(fleet: Fleet, repo: Path) -> None:
    env = environment(fleet, "http://127.0.0.1:9")
    settings = json.loads((repo / LOCAL_SETTINGS).read_text())
    command = settings["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    result = subprocess.run(
        command, shell=True, cwd=repo, env=env, input="{not json", capture_output=True, text=True
    )
    assert result.returncode == 0
    assert "Traceback" in (fleet.homes["n_luis_mac"].root / "hooks.log").read_text()
    # Outside a linked repository a hook does nothing.
    payload = (FIXTURES / "claude-code" / "session-start.json").read_text().replace("{{cwd}}", "/")
    result = subprocess.run(
        command, shell=True, cwd=repo, env=env, input=payload, capture_output=True, text=True
    )
    assert result.returncode == 0 and result.stdout == ""


def test_commit_msg_enforcement(fleet: Fleet, repo: Path) -> None:
    home = str(fleet.homes["n_luis_mac"].root)
    assert (
        main(
            ["--home", home, "hooks", "install", "--tool", "git", "--path", str(repo), "--enforce"]
        )
        == 0
    )
    env = environment(fleet, "http://127.0.0.1:9")
    refused = subprocess.run(
        ["git", "commit", "-q", "--allow-empty", "-m", "No session"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
    )
    assert refused.returncode != 0 and "Agatha-Session" in refused.stderr
    session = "sha256:" + "ab" * 32
    _, message = commit(repo, {**env, "AGATHA_SESSION": session}, "With session")
    assert f"Agatha-Session: {session}" in message


def mcp_add(command: str) -> list[str]:
    server = [*shlex.split(command), "mcp", "--tool", "claude-code"]
    return ["mcp", "add", "--scope", "local", "agatha", "--", *server]


def test_install_writes_local_settings_and_registers_mcp(
    fleet: Fleet, repo: Path, claude_cli: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = str(repo.resolve())
    assert not (repo / ".claude" / "settings.json").exists()
    assert not (repo / ".mcp.json").exists()
    state = json.loads(claude_cli.read_text())
    remove = ["mcp", "remove", "--scope", "local", "agatha"]
    assert state["calls"] == [{"argv": remove, "cwd": root}, {"argv": mcp_add(AGATHA), "cwd": root}]
    agatha = {
        "type": "stdio",
        "command": sys.executable,
        "args": ["-m", "agatha_node", "mcp", "--tool", "claude-code"],
        "env": {},
    }
    assert state["projects"][root] == {"agatha": agatha}
    # The settings file stays out of commits: the clone's info/exclude covers it.
    assert git(repo, "status", "--porcelain", "--untracked-files=all", ".claude") == ""

    # Installing again merges with what the developer has and replaces the server.
    settings_path = repo / LOCAL_SETTINGS
    settings = json.loads(settings_path.read_text())
    settings["permissions"] = {"allow": ["Bash(make test)"]}
    settings_path.write_text(json.dumps(settings))
    capsys.readouterr()
    assert install_claude_code(fleet, repo) == 0
    printed = capsys.readouterr().out
    assert f"wrote {repo.resolve() / LOCAL_SETTINGS}" in printed
    assert "registered the agatha MCP server in Claude Code's local scope" in printed
    merged = json.loads(settings_path.read_text())
    assert merged["permissions"] == {"allow": ["Bash(make test)"]}
    assert all(len(merged["hooks"][e]) == 1 for e in EVENTS)
    assert merged["hooks"]["PostToolUse"][0]["matcher"] == MATCHER
    state = json.loads(claude_cli.read_text())
    assert [c["argv"][1] for c in state["calls"]] == ["remove", "add", "remove", "add"]
    assert state["projects"][root] == {"agatha": agatha}
    exclude = Path(git(repo, "rev-parse", "--git-path", "info/exclude"))
    exclude = exclude if exclude.is_absolute() else repo / exclude
    assert exclude.read_text().splitlines().count("/.claude/settings.local.json") == 1
    assert (repo / ".agatha" / ".gitignore").read_text().splitlines() == [
        "current-session",
        "current-session.json",
        "outbox/",
    ]


def test_install_with_another_command_replaces_agatha_hooks(
    fleet: Fleet, repo: Path, claude_cli: Path
) -> None:
    settings_path = repo / LOCAL_SETTINGS
    settings = json.loads(settings_path.read_text())
    mine = {"hooks": [{"type": "command", "command": "echo started"}]}
    settings["hooks"]["SessionStart"].append(mine)
    settings_path.write_text(json.dumps(settings))
    home = str(fleet.homes["n_luis_mac"].root)
    runtime = "/opt/agatha-runtime/bin/agatha"
    argv = ["--home", home, "hooks", "install", "--tool", "claude-code", "--path", str(repo)]
    assert main([*argv, "--command", runtime]) == 0

    hooks = json.loads(settings_path.read_text())["hooks"]
    for event in EVENTS:
        commands = [h["command"] for g in hooks[event] for h in g["hooks"]]
        agatha = [c for c in commands if c.endswith(f" hook claude-code {event}")]
        assert agatha == [f"{runtime} hook claude-code {event}"]
    assert mine in hooks["SessionStart"]
    assert hooks["PostToolUse"] == [
        {
            "matcher": MATCHER,
            "hooks": [
                {
                    "type": "command",
                    "command": f"{runtime} hook claude-code PostToolUse",
                    "timeout": 30,
                }
            ],
        }
    ]
    state = json.loads(claude_cli.read_text())
    assert state["projects"][str(repo.resolve())]["agatha"]["command"] == runtime


def test_installing_again_upgrades_an_earlier_matcher(
    fleet: Fleet, repo: Path, claude_cli: Path
) -> None:
    # An install of an earlier version recorded no reads; installing again adds them.
    settings_path = repo / LOCAL_SETTINGS
    settings = json.loads(settings_path.read_text())
    [group] = settings["hooks"]["PostToolUse"]
    group["matcher"] = "Bash|Edit|Write|MultiEdit|NotebookEdit"
    mine = {"matcher": "Read", "hooks": [{"type": "command", "command": "echo read"}]}
    settings["hooks"]["PostToolUse"].append(mine)
    settings_path.write_text(json.dumps(settings))
    assert install_claude_code(fleet, repo) == 0

    groups = json.loads(settings_path.read_text())["hooks"]["PostToolUse"]
    assert groups == [
        mine,
        {
            "matcher": MATCHER,
            "hooks": [
                {
                    "type": "command",
                    "command": f"{AGATHA} hook claude-code PostToolUse",
                    "timeout": 30,
                }
            ],
        },
    ]


def test_install_without_the_claude_cli_prints_the_command(
    fleet: Fleet,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    repo = linked_repo(fleet, tmp_path / "api")
    git_only = tmp_path / "git-only"
    git_only.mkdir()
    found_git = shutil.which("git")
    assert found_git is not None
    (git_only / "git").symlink_to(found_git)
    monkeypatch.setenv("PATH", str(git_only))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    capsys.readouterr()
    assert install_claude_code(fleet, repo) == 0
    printed = capsys.readouterr().out
    expected = f"cd {shlex.quote(str(repo.resolve()))} && " + shlex.join(
        ["claude", *mcp_add(AGATHA)]
    )
    assert expected in printed.splitlines()[-1]
    settings = json.loads((repo / LOCAL_SETTINGS).read_text())
    assert all(len(settings["hooks"][e]) == 1 for e in EVENTS)
    # Nothing touched Claude Code's own configuration.
    assert not (tmp_path / "home").exists()
    assert not (tmp_path / "claude-config").exists()


def test_install_from_a_worktree_targets_the_main_checkout(
    fleet: Fleet, repo: Path, claude_cli: Path, tmp_path: Path
) -> None:
    git(repo, "add", ".agatha")
    git(repo, "commit", "-q", "-m", "Link the repository")
    worktree = tmp_path / "api-wt"
    git(repo, "worktree", "add", "-q", str(worktree), "-b", "feature")
    claude_cli.unlink()
    assert install_claude_code(fleet, worktree) == 0
    assert not (worktree / LOCAL_SETTINGS).exists()
    settings = json.loads((repo / LOCAL_SETTINGS).read_text())
    assert all(len(settings["hooks"][e]) == 1 for e in EVENTS)
    state = json.loads(claude_cli.read_text())
    assert {c["cwd"] for c in state["calls"]} == {str(repo.resolve())}


def test_install_reports_a_failed_mcp_registration(
    fleet: Fleet,
    repo: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    broken = tmp_path / "broken-bin"
    broken.mkdir()
    (broken / "claude").write_text("#!/bin/sh\necho 'config is locked' >&2\nexit 1\n")
    (broken / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{broken}{os.pathsep}{os.environ['PATH']}")
    capsys.readouterr()
    assert install_claude_code(fleet, repo) == 1
    captured = capsys.readouterr()
    assert "config is locked" in captured.err
    assert shlex.join(["claude", *mcp_add(AGATHA)]) in captured.err


def test_install_refuses_foreign_git_hooks(fleet: Fleet, repo: Path) -> None:
    home = str(fleet.homes["n_luis_mac"].root)
    hook_path = Path(git(repo, "rev-parse", "--git-path", "hooks"))
    hook_path = hook_path if hook_path.is_absolute() else repo / hook_path
    (hook_path / "commit-msg").write_text("#!/bin/sh\nexit 0\n")
    assert (
        main(
            ["--home", home, "hooks", "install", "--tool", "git", "--path", str(repo), "--enforce"]
        )
        == 2
    )
    assert main(["--home", home, "hooks", "install", "--tool", "codex", "--path", str(repo)]) == 2
    with fleet.node("n_luis_mac") as node:
        assert all(r.status is not Status.INVALID for r in node.store.rows())
