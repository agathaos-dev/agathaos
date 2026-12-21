"""The server package: settings from the environment, no secret values, the deploy
key, joining the team, repository checkouts and `/health` (docs/decisions/0140)."""

import stat
from pathlib import Path

import psycopg
import pytest
from agatha_node.config import ConfigError, Home
from agatha_node.repos import read_link
from agatha_node.team import STORES
from agatha_server import main as server_main
from agatha_server.bootstrap import Preparer, ensure_home, github_auth_env, prepare_environment
from agatha_server.main import create_server_app
from agatha_server.settings import Settings, secret_values_in
from fastapi.testclient import TestClient
from nodekit import found_team, git

ORIGIN = "https://app.example.com"


def settings(tmp_path: Path, **env: str) -> Settings:
    return Settings.from_env({"AGATHA_ORIGIN": ORIGIN, "AGATHA_DATA": str(tmp_path), **env})


def test_settings_defaults_and_validation(tmp_path: Path) -> None:
    s = settings(tmp_path)
    assert (s.home, s.port, s.listen, s.ingest_interval) == (
        tmp_path / "home",
        7340,
        "0.0.0.0",
        300.0,
    )
    with pytest.raises(ConfigError, match="AGATHA_ORIGIN"):
        Settings.from_env({})
    with pytest.raises(ConfigError, match="hosted origin"):
        Settings.from_env({"AGATHA_ORIGIN": "https://app.example.com/path"})
    with pytest.raises(ConfigError, match="together"):
        settings(tmp_path, AGATHA_LOG_REMOTE="git@github.com:o/log.git")
    with pytest.raises(ConfigError, match="github.com"):
        settings(tmp_path, AGATHA_LOG_REMOTE="x", AGATHA_PERSON="p", AGATHA_REPOS="gitlab.com/o/r")
    with pytest.raises(ConfigError, match="AGATHA_PORT"):
        settings(tmp_path, AGATHA_PORT="http")
    s = settings(
        tmp_path,
        AGATHA_LOG_REMOTE="x",
        AGATHA_PERSON="p_server",
        AGATHA_REPOS="github.com/o/a, github.com/o/b",
    )
    assert s.repos == ("github.com/o/a", "github.com/o/b")
    assert not settings(tmp_path).passkey_only
    assert settings(tmp_path, AGATHA_PASSKEY_ONLY="1").passkey_only


def test_secret_values_in_the_environment_are_refused() -> None:
    assert secret_values_in({"GITHUB_TOKEN_FILE": "/run/secrets/t", "PATH": "/bin"}) == []
    assert secret_values_in({"GITHUB_TOKEN": "ghs_x", "AGATHA_DB_PASSWORD": "x"}) == [
        "AGATHA_DB_PASSWORD",
        "GITHUB_TOKEN",
    ]
    assert secret_values_in({"AGATHA_DATABASE_URL": "postgresql://u:pw@db/a"}) != []
    assert secret_values_in({"AGATHA_DATABASE_URL": "postgresql://u@db/a"}) == []


def test_a_database_url_with_a_password_needs_the_opt_in() -> None:
    """The exception of proposed decision 121eb700, kept narrow: only
    AGATHA_DATABASE_URL, only with AGATHA_DATABASE_URL_FROM_ENV=1."""
    with_password = {"AGATHA_DATABASE_URL": "postgresql://u:pw@db.internal/a"}
    keyword = {"AGATHA_DATABASE_URL": "host=db user=u password=pw dbname=a"}
    for url in (with_password, keyword):
        assert secret_values_in(url) == ["AGATHA_DATABASE_URL (a password in the URL)"]
        for other in ("true", "yes", "0", ""):
            assert secret_values_in({**url, "AGATHA_DATABASE_URL_FROM_ENV": other}) != []
        assert secret_values_in({**url, "AGATHA_DATABASE_URL_FROM_ENV": "1"}) == []
    opted_in = {**with_password, "AGATHA_DATABASE_URL_FROM_ENV": "1"}
    assert secret_values_in({**opted_in, "AGATHA_DB_PASSWORD": "x", "GITHUB_TOKEN": "t"}) == [
        "AGATHA_DB_PASSWORD",
        "GITHUB_TOKEN",
    ]


def test_build_args_never_reach_the_image() -> None:
    """Render passes env vars, AGATHA_DATABASE_URL included, as build args; an
    ARG would put the value in the image's history."""
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()
    assert not [line for line in dockerfile.splitlines() if line.strip().upper().startswith("ARG")]


def test_main_refuses_secret_values(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("AGATHA_ORIGIN", ORIGIN)
    monkeypatch.setenv("GITHUB_TOKEN", "ghs_secret")
    assert server_main.main(["serve"]) == 2
    err = capsys.readouterr().err
    assert "GITHUB_TOKEN" in err and "ghs_secret" not in err


def test_the_deploy_key_is_copied_private_and_used_by_git(tmp_path: Path) -> None:
    secret = tmp_path / "secret_key"
    secret.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\n")
    secret.chmod(0o444)  # as a container secret is mounted
    s = settings(
        tmp_path,
        AGATHA_GIT_SSH_KEY_FILE=str(secret),
        AGATHA_RUNTIME_DIR=str(tmp_path / "run"),
    )
    env: dict[str, str] = {}
    prepare_environment(s, env)
    copied = tmp_path / "run" / "deploy_key"
    assert stat.S_IMODE(copied.stat().st_mode) == 0o600
    assert copied.read_text() == secret.read_text()
    assert f"-i {copied}" in env["GIT_SSH_COMMAND"]
    assert "StrictHostKeyChecking=accept-new" in env["GIT_SSH_COMMAND"]
    assert env["AGATHA_HOME"] == str(tmp_path / "home")
    prepare_environment(s, env)  # a restart replaces the copy
    without: dict[str, str] = {}
    prepare_environment(settings(tmp_path), without)
    assert "GIT_SSH_COMMAND" not in without


def test_the_token_reaches_github_only_through_git_config() -> None:
    env = github_auth_env("ghs_example")
    assert env["GIT_CONFIG_KEY_0"] == "http.https://github.com/.extraheader"
    assert "ghs_example" not in env["GIT_CONFIG_VALUE_0"]  # base64, never in a URL
    assert github_auth_env(None) == {}


def test_home_is_created_once_in_hosted_mode(tmp_path: Path) -> None:
    s = settings(tmp_path, AGATHA_NODE="n_server")
    home = ensure_home(s)
    config = home.load()
    assert (config.node, config.hosted) == ("n_server", ORIGIN)
    again = ensure_home(settings(tmp_path, AGATHA_ORIGIN="https://agatha.example.org"))
    assert again.load().key == config.key and again.load().hosted == "https://agatha.example.org"


def test_the_clickup_token_file_reaches_the_home_privately(tmp_path: Path) -> None:
    """AGATHA_CLICKUP_TOKEN_FILE: the token every project's ClickUp connector reads
    (docs/decisions/0188), a 0600 file on the volume, never a value in the env."""
    from agatha_node.clickup import read_token

    secret = tmp_path / "clickup_token"
    secret.write_text("pk_server_token\n", encoding="utf-8")
    assert secret_values_in({"AGATHA_CLICKUP_TOKEN_FILE": str(secret)}) == []
    home = ensure_home(settings(tmp_path, AGATHA_CLICKUP_TOKEN_FILE=str(secret)))
    path = home.clickup_token_path()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert read_token(home, "tm_any") == "pk_server_token"
    assert "pk_server_token" not in home.config_path.read_text(encoding="utf-8")
    ensure_home(settings(tmp_path))  # the variable is gone: so is the token
    assert read_token(home, "tm_any") is None


def test_the_shortcut_token_file_reaches_the_home_privately(tmp_path: Path) -> None:
    """AGATHA_SHORTCUT_TOKEN_FILE: the token every project's Shortcut connector and
    picker read (docs/decisions/0192), a 0600 file on the volume."""
    from agatha_node.shortcut import read_token

    secret = tmp_path / "shortcut_token"
    secret.write_text("sc-server-token\n", encoding="utf-8")
    assert secret_values_in({"AGATHA_SHORTCUT_TOKEN_FILE": str(secret)}) == []
    home = ensure_home(settings(tmp_path, AGATHA_SHORTCUT_TOKEN_FILE=str(secret)))
    path = home.shortcut_token_path()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert read_token(home, "tm_any") == "sc-server-token"
    assert "sc-server-token" not in home.config_path.read_text(encoding="utf-8")
    ensure_home(settings(tmp_path))  # the variable is gone: so is the token
    assert read_token(home, "tm_any") is None


def test_the_server_joins_its_team_and_checks_out_repositories(tmp_path: Path) -> None:
    fleet = found_team(tmp_path / "fleet", nodes={"n_luis_mac": "p_luis"})
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    git(upstream, "init", "-q", "--initial-branch=main")
    (upstream / "README.md").write_text("api\n")
    git(upstream, "add", ".")
    git(upstream, "commit", "-q", "-m", "first")
    s = settings(
        tmp_path / "data",
        AGATHA_NODE="n_server",
        AGATHA_LOG_REMOTE=fleet.remote,
        AGATHA_PERSON="p_server",
        AGATHA_REPOS="github.com/acme/api",
    )
    home = ensure_home(s)
    clock = [0.0]
    preparer = Preparer(s, home, clock=lambda: clock[0], clone_url=lambda _: str(upstream))
    preparer()
    config = home.load()
    assert list(config.teams) == [fleet.team.team]
    assert config.teams[fleet.team.team].person == "p_server"
    root = s.repos_dir / "github.com" / "acme" / "api"
    assert (root / "README.md").read_text() == "api\n"
    assert read_link(root).repo == "github.com/acme/api"
    assert config.teams[fleet.team.team].repos == [str(root)]

    (upstream / "README.md").write_text("api v2\n")
    git(upstream, "commit", "-q", "-am", "second")
    preparer()  # not due yet: the checkout is pulled once per ingestion interval
    assert (root / "README.md").read_text() == "api\n"
    clock[0] += 301
    preparer()
    assert (root / "README.md").read_text() == "api v2\n"
    assert Home(s.home).load().teams[fleet.team.team].repos == [str(root)]


def test_a_team_log_not_reachable_yet_is_retried(tmp_path: Path) -> None:
    s = settings(
        tmp_path, AGATHA_LOG_REMOTE=str(tmp_path / "missing.git"), AGATHA_PERSON="p_server"
    )
    preparer = Preparer(s, ensure_home(s))
    assert preparer.ensure_team() is None
    preparer()  # logs and returns; the next round tries again
    assert Home(s.home).load().teams == {}


def test_health_answers_before_the_web_app(tmp_path: Path) -> None:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>Agatha</title>")
    home = ensure_home(settings(tmp_path))
    client = TestClient(create_server_app(home, web))
    response = client.get("/health")
    assert response.status_code == 200 and response.json()["status"] == "ok"
    assert "Agatha" in client.get("/").text


def test_health_reports_a_database_that_does_not_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = ensure_home(settings(tmp_path))
    url = "postgresql://agatha@127.0.0.1:1/none"
    monkeypatch.setenv("AGATHA_DATABASE_URL", url)
    monkeypatch.setattr(STORES, "failure", None)
    client = TestClient(create_server_app(home, None))
    # /health itself opens no connection (docs/decisions/0186): healthy until the
    # server's own use of the database fails, unhealthy until a store opens again.
    assert client.get("/health").status_code == 200
    with pytest.raises(psycopg.OperationalError):
        STORES.take(url, "tm_none", lambda: 0)
    response = client.get("/health")
    assert response.status_code == 503 and response.json() == {"status": "unavailable"}


def test_health_opens_no_database_connection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = ensure_home(settings(tmp_path))
    monkeypatch.setenv("AGATHA_DATABASE_URL", "postgresql://agatha@127.0.0.1:1/none")
    monkeypatch.setattr(STORES, "failure", None)

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("/health connected to the database")

    monkeypatch.setattr(psycopg, "connect", refuse)
    client = TestClient(create_server_app(home, None))
    assert client.get("/health").status_code == 200
