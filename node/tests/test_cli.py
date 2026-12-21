"""The `agatha` CLI end to end, in process, with a bare log remote on disk."""

import json
import tomllib
from pathlib import Path

import pytest
from agatha_core.store import SQLiteEventStore
from agatha_node import drafts
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.repos import repo_slug
from agatha_node.team import TeamNode
from nodekit import Team, bare_remote, git, seed_log


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.fixture
def remote(tmp_path: Path) -> tuple[str, Team]:
    """A log remote holding only the team's creation, as the web flow will leave it."""
    remote = bare_remote(tmp_path / "log.git")
    seed = SQLiteEventStore(":memory:")
    team = Team()
    team.create(seed)
    seed_log(remote, seed.valid_events(), tmp_path)
    return remote, team


def test_init_then_init_again(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    home = str(tmp_path / "h")
    code, stdout, _ = run(capsys, "--home", home, "init", "--node", "n_luis_mac")
    assert code == 0 and "node n_luis_mac created" in stdout and "k_luis_mac" in stdout
    code, _, stderr = run(capsys, "--home", home, "init")
    assert code == 2 and "already exists" in stderr


def test_home_comes_from_agatha_home(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, _ = run(capsys, "init", "--node", "n_env")
    assert code == 0
    assert (tmp_path / "default-home" / "config.toml").exists()


def test_commands_before_init_explain_what_to_do(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, stderr = run(capsys, "--home", str(tmp_path / "none"), "sync")
    assert code == 2 and "agatha init" in stderr


def test_team_create_drafts_the_creation_and_prints_the_register_url(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], remote: tuple[str, Team]
) -> None:
    home = str(tmp_path / "h")
    run(capsys, "--home", home, "init", "--node", "n_luis_mac")
    empty = bare_remote(tmp_path / "empty.git")
    create = ("team", "create", "--name", "Acme Corp", "--person", "p_luis", "--port", "1")
    code, stdout, stderr = run(capsys, "--home", home, *create, "--log-remote", empty)
    assert code == 0, stderr
    assert "team tm_acme_corp (Acme Corp)" in stdout
    assert "http://localhost:1/register#s=" in stdout
    assert "agatha serve is not running on port 1" in stderr
    pending = Home(home).pending_dir / "tm_acme_corp.json"
    doc = json.loads(pending.read_text())
    assert doc["log_remote"] == empty
    assert doc["body"]["data"]["webauthn_origins"] == ["http://localhost:1"]

    log_remote, _ = remote  # already holds a team log
    code, _, stderr = run(capsys, "--home", home, *create, "--log-remote", log_remote)
    assert code == 2 and "already has a main branch" in stderr
    code, _, stderr = run(
        capsys, "--home", home, *create, "--log-remote", str(tmp_path / "missing.git")
    )
    assert code == 1 and "cannot read the log remote" in stderr


def test_join_register_node_key_and_sync(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], remote: tuple[str, Team]
) -> None:
    log_remote, team = remote
    home = str(tmp_path / "h")
    run(capsys, "--home", home, "init", "--node", "n_luis_mac")
    code, stdout, _ = run(
        capsys, "--home", home, "team", "join", "--log-remote", log_remote, "--person", "p_luis"
    )
    assert code == 0
    assert "joined team tm_test" in stdout and "key register --node" in stdout

    code, stdout, _ = run(capsys, "--home", home, "key", "register", "--node", "--port", "1")
    assert code == 0
    [draft] = drafts.team_drafts(Home(home), "tm_test")
    assert f"draft {draft.short}  key.registered  k_luis_mac (node) of p_luis" in stdout
    assert "http://localhost:1/sign#s=" in stdout
    assert draft.body["data"]["node"] == "n_luis_mac" and draft.body["data"]["person"] == "p_luis"
    code, again, _ = run(capsys, "--home", home, "key", "register", "--node", "--port", "1")
    assert code == 0 and f"draft {draft.short}" in again  # the same draft, a new URL
    assert len(drafts.team_drafts(Home(home), "tm_test")) == 1

    # The person signs the draft with a passkey (test-only helper) on this node.
    luis = team.people["p_luis"]
    assert draft.id is not None
    event = drafts.signed_event(draft, luis.authenticator.signature_for(draft.id, luis.key))
    with TeamNode(Home(home), "tm_test") as node:
        assert node.submit(event).status.value == "valid"
    drafts.remove(Home(home), draft)
    code, stdout, _ = run(capsys, "--home", home, "sync")
    assert code == 0 and "pushed 1 events" in stdout
    code, stdout, _ = run(capsys, "--home", home, "key", "register", "--node")
    assert code == 0 and "already registered" in stdout

    code, stdout, _ = run(capsys, "--home", home, "state")
    state = json.loads(stdout)
    assert state["keys"]["k_luis_mac"]["node"] == "n_luis_mac"
    first = state["team"]["event"]
    code, stdout, _ = run(capsys, "--home", home, "state", "--at", first, "--canonical")
    assert code == 0 and "k_luis_mac" not in stdout and "\n" not in stdout.strip()
    code, _, stderr = run(capsys, "--home", home, "state", "--at", "sha256:" + "f" * 64)
    assert code == 2 and "unknown event" in stderr


def test_sync_failure_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], remote: tuple[str, Team]
) -> None:
    log_remote, _ = remote
    home = str(tmp_path / "h")
    run(capsys, "--home", home, "init")
    run(capsys, "--home", home, "team", "join", "--log-remote", log_remote, "--person", "p_luis")
    git(Path(home) / "teams" / "tm_test" / "log", "remote", "set-url", "origin", "/nonexistent")
    code, _, stderr = run(capsys, "--home", home, "sync")
    assert code == 1 and "sync failed" in stderr


def test_join_a_log_without_team_fails(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    home = str(tmp_path / "h")
    run(capsys, "--home", home, "init")
    empty = bare_remote(tmp_path / "empty.git")
    code, _, stderr = run(
        capsys, "--home", home, "team", "join", "--log-remote", empty, "--person", "p_luis"
    )
    assert code == 2 and "no team.created" in stderr
    assert not (Path(home) / "teams").exists() or not any((Path(home) / "teams").iterdir())


def test_repo_link_writes_repo_toml_and_config(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], remote: tuple[str, Team]
) -> None:
    log_remote, _ = remote
    home = str(tmp_path / "h")
    run(capsys, "--home", home, "init")
    run(capsys, "--home", home, "team", "join", "--log-remote", log_remote, "--person", "p_luis")
    code_repo = tmp_path / "api"
    code_repo.mkdir()
    git(code_repo, "init", "-q")
    code, _, stderr = run(capsys, "--home", home, "repo", "link", "--path", str(code_repo))
    assert code == 2 and "--repo" in stderr
    git(code_repo, "remote", "add", "origin", "git@github.com:Acme/API.git")
    code, stdout, _ = run(capsys, "--home", home, "repo", "link", "--path", str(code_repo))
    assert code == 0 and "github.com/acme/api" in stdout
    link = tomllib.loads((code_repo / ".agatha" / "repo.toml").read_text())
    assert link == {"team": "tm_test", "repo": "github.com/acme/api", "forge": "github"}
    assert Home(home).load().teams["tm_test"].repos == [str(code_repo.resolve())]
    code, _, stderr = run(
        capsys, "--home", home, "repo", "link", "--path", str(code_repo), "--repo", "Bad/Slug"
    )
    assert code == 2 and "lowercase" in stderr


@pytest.mark.parametrize(
    ("url", "slug"),
    [
        ("git@github.com:agathaos-dev/agathaos.git", "github.com/agathaos-dev/agathaos"),
        ("https://github.com/agathaos-dev/agathaos.git", "github.com/agathaos-dev/agathaos"),
        ("https://x-access-token:t@github.com/acme/api", "github.com/acme/api"),
        ("ssh://git@github.com:22/acme/api.git/", "github.com/acme/api"),
        ("git@gitlab.example.com:group/sub/proj.git", "gitlab.example.com/group/sub/proj"),
        ("/srv/git/api.git", None),
        ("file:///srv/git/api.git", None),
        ("../api", None),
        ("https://github.com/", None),
    ],
)
def test_repo_slug(url: str, slug: str | None) -> None:
    assert repo_slug(url) == slug
