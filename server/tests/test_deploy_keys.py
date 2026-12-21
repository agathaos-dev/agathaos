"""One deploy key per log remote (docs/decisions/0148).

GitHub refuses a deploy key on a second repository, so the server's
organization log and project log each have their own key. The remotes here are
local repositories reached over a stand-in `ssh` on PATH: it reads the key git
passes with `-i`, refuses with ssh's message unless it is the repository's own
(`authorized_key` in the bare repository), and otherwise runs the remote
command locally. No GitHub behavior is assumed beyond "one key, one repository".
"""

import json
import os
import stat
import sys
from pathlib import Path

import pytest
from agatha_node import cli
from agatha_node.config import ConfigError, Home
from agatha_node.team import TeamNode, join
from agatha_server import ssh
from agatha_server.bootstrap import Preparer, ensure_home, prepare_environment
from agatha_server.settings import Settings
from nodekit import bare_remote, heads_of, seed_log
from test_organization import HOSTED, ORG, PAYMENTS, Logs

FAKE_SSH = f"""#!{sys.executable}
import os, pathlib, shlex, sys
args = sys.argv[1:]
key = args[args.index("-i") + 1] if "-i" in args else None
repo = pathlib.Path(shlex.split(args[-1])[1])
offered = pathlib.Path(key).read_text() if key else None
with open(os.environ["FAKE_SSH_LOG"], "a") as log:
    log.write(f"{{repo.name}} {{key}}\\n")
if offered != (repo / "authorized_key").read_text():
    print(f"{{args[-2]}}: Permission denied (publickey).", file=sys.stderr)
    sys.exit(255)
os.execvp("sh", ["sh", "-c", args[-1]])
"""


@pytest.fixture
def fake_ssh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "ssh"
    script.write_text(FAKE_SSH)
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    calls = tmp_path / "ssh.log"
    monkeypatch.setenv("FAKE_SSH_LOG", str(calls))
    return calls


def log_remote(tmp_path: Path, logs: Logs, log: str) -> tuple[str, Path]:
    """A bare repository holding `log`, its deploy key (a secret file, mode 0444
    as a container secret is mounted) and its ssh URL."""
    bare = tmp_path / f"{log}.git"
    bare_remote(bare)
    (tmp_path / log).mkdir()
    seed_log(str(bare), logs.stores[log].valid_events(), tmp_path / log)
    secret = tmp_path / "secrets" / f"{log}_deploy_key"
    secret.parent.mkdir(exist_ok=True)
    secret.write_text(f"-----BEGIN OPENSSH PRIVATE KEY----- {log}\n")
    secret.chmod(0o444)
    (bare / "authorized_key").write_text(secret.read_text())
    return f"git@localhost:{bare}", secret


def test_each_log_syncs_with_its_own_deploy_key(
    tmp_path: Path, fake_ssh: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    logs = Logs()
    logs.build()
    project_url, project_key = log_remote(tmp_path, logs, PAYMENTS)
    org_url, org_key = log_remote(tmp_path, logs, ORG)
    s = Settings.from_env(
        {
            "AGATHA_ORIGIN": HOSTED,
            "AGATHA_DATA": str(tmp_path / "data"),
            "AGATHA_RUNTIME_DIR": str(tmp_path / "run"),
            "AGATHA_LOG_REMOTE": project_url,
            "AGATHA_LOG_REMOTES": org_url,
            "AGATHA_PERSON": "p_server",
            "AGATHA_GIT_SSH_KEY_FILE": str(project_key),
            "AGATHA_GIT_SSH_KEY_FILES": str(org_key),
        }
    )
    env: dict[str, str] = {}
    prepare_environment(s, env)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    copies = {PAYMENTS: tmp_path / "run" / "deploy_key", ORG: tmp_path / "run" / "deploy_key_1"}
    assert all(stat.S_IMODE(c.stat().st_mode) == 0o600 for c in copies.values())

    home = ensure_home(s)
    assert Preparer(s, home).ensure_team() == PAYMENTS
    assert sorted(home.load().teams) == sorted([ORG, PAYMENTS])
    used = {line.split()[0]: line.split()[1] for line in fake_ssh.read_text().splitlines()}
    assert used == {f"{log}.git": str(copies[log]) for log in (ORG, PAYMENTS)}

    # An event lands in each remote; the next sync fetches both, each with its key.
    for log in (ORG, PAYMENTS):
        logs.add(log, f"p_new_{log}", ())
        (tmp_path / f"{log}-again").mkdir()
        seed_log(
            f"{tmp_path / log}.git", logs.stores[log].valid_events(), tmp_path / f"{log}-again"
        )
    fake_ssh.write_text("")
    for log in (ORG, PAYMENTS):
        with TeamNode(home, log) as node:
            node.sync()
            assert f"p_new_{log}" in node.state().doc["persons"], log
            assert heads_of(node.store) == heads_of(logs.stores[log])
        assert cli.main(["--home", str(home.root), "verify", "--team", log]) == 0
    lines = fake_ssh.read_text().splitlines()
    assert lines and all(
        line.split()[1] == str(copies[ORG if line.startswith(ORG) else PAYMENTS]) for line in lines
    )


def test_a_log_refuses_the_other_logs_key(
    tmp_path: Path, fake_ssh: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stand-in is strict: with one key for both (the setup GitHub refuses),
    the organization log is not joined, and retried."""
    logs = Logs()
    logs.build()
    project_url, project_key = log_remote(tmp_path, logs, PAYMENTS)
    org_url, _ = log_remote(tmp_path, logs, ORG)
    s = Settings.from_env(
        {
            "AGATHA_ORIGIN": HOSTED,
            "AGATHA_DATA": str(tmp_path / "data"),
            "AGATHA_RUNTIME_DIR": str(tmp_path / "run"),
            "AGATHA_LOG_REMOTE": project_url,
            "AGATHA_LOG_REMOTES": org_url,
            "AGATHA_PERSON": "p_server",
            "AGATHA_GIT_SSH_KEY_FILE": str(project_key),
        }
    )
    env: dict[str, str] = {}
    prepare_environment(s, env)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    home = ensure_home(s)
    assert Preparer(s, home).ensure_team() == PAYMENTS
    assert list(home.load().teams) == [PAYMENTS]


def test_key_files_match_the_log_remotes(tmp_path: Path) -> None:
    base = {
        "AGATHA_ORIGIN": HOSTED,
        "AGATHA_DATA": str(tmp_path),
        "AGATHA_LOG_REMOTE": "git@github.com:o/project-log.git",
        "AGATHA_PERSON": "p_server",
        "AGATHA_LOG_REMOTES": "git@github.com:o/org-log.git git@github.com:o/other-log.git",
    }
    s = Settings.from_env({**base, "AGATHA_GIT_SSH_KEY_FILES": "/etc/secrets/a, /etc/secrets/b"})
    assert s.deploy_key_files == (Path("/etc/secrets/a"), Path("/etc/secrets/b"))
    with pytest.raises(ConfigError, match="one key file per log"):
        Settings.from_env({**base, "AGATHA_GIT_SSH_KEY_FILES": "/etc/secrets/a"})
    with pytest.raises(ConfigError, match="absolute paths"):
        Settings.from_env({**base, "AGATHA_GIT_SSH_KEY_FILES": "a b"})


def test_the_wrapper_picks_the_key_by_host_and_path(tmp_path: Path) -> None:
    keys = tmp_path / "ssh_keys.json"
    ssh.write_map(
        keys,
        [
            ("git@github.com:example-org/agatha-log.git", Path("/run/k0")),
            ("ssh://git@github.com:22/example-org/agatha-org-log.git", Path("/run/k1")),
            ("/local/path.git", Path("/run/k2")),
        ],
        Path("/run/k0"),
        ["-o", "BatchMode=yes"],
    )
    assert stat.S_IMODE(keys.stat().st_mode) == 0o600
    body = json.loads(keys.read_text())
    assert [e["path"] for e in body["remotes"]] == [
        "example-org/agatha-log.git",
        "example-org/agatha-org-log.git",
    ]
    org = [
        "-o",
        "SendEnv=GIT_PROTOCOL",
        "git@github.com",
        "git-upload-pack 'example-org/agatha-org-log.git'",
    ]
    assert ssh.key_for(body, org) == "/run/k1"
    push = ["git@github.com", "git-receive-pack '/example-org/agatha-log.git'"]
    assert ssh.key_for(body, push) == "/run/k0"
    other_host = ["git@gitlab.com", "git-upload-pack 'example-org/agatha-org-log.git'"]
    assert ssh.key_for(body, other_host) == "/run/k0"  # the default key
    assert ssh.key_for(body, ["-G", "github.com"]) == "/run/k0"
    assert ssh.ssh_remote("/local/path.git") is None
    assert ssh.ssh_remote("https://github.com/o/r.git") is None


def test_one_key_keeps_the_plain_ssh_command(tmp_path: Path) -> None:
    secret = tmp_path / "deploy_key"
    secret.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\n")
    s = Settings.from_env(
        {
            "AGATHA_ORIGIN": HOSTED,
            "AGATHA_DATA": str(tmp_path),
            "AGATHA_RUNTIME_DIR": str(tmp_path / "run"),
            "AGATHA_LOG_REMOTE": "git@github.com:o/project-log.git",
            "AGATHA_LOG_REMOTES": "git@github.com:o/org-log.git",
            "AGATHA_PERSON": "p_server",
            "AGATHA_GIT_SSH_KEY_FILE": str(secret),
        }
    )
    env: dict[str, str] = {}
    prepare_environment(s, env)
    assert env["GIT_SSH_COMMAND"].startswith(f"ssh -i {tmp_path / 'run' / 'deploy_key'} ")
    assert "GIT_SSH_VARIANT" not in env
    assert not (tmp_path / "run" / "ssh_keys.json").exists()


def test_the_organization_log_needs_no_registration_of_the_server(tmp_path: Path) -> None:
    """The server joins, syncs and verifies an organization log that names neither
    its person nor its keys: reading and pushing a log takes its deploy key only."""
    logs = Logs()
    logs.genesis(ORG, "organization.created", {"name": "Acme"})
    remote = bare_remote(tmp_path / "org.git")
    (tmp_path / "seed").mkdir()
    seed_log(remote, logs.stores[ORG].valid_events(), tmp_path / "seed")
    home = Home(tmp_path / "server")
    home.init("n_server")
    assert join(home, remote, "p_server")[0] == ORG
    with TeamNode(home, ORG) as node:
        assert "p_server" not in node.state().doc["persons"]
    assert cli.main(["--home", str(home.root), "verify", "--team", ORG]) == 0
