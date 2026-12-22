"""The Render deployment (render.yaml, server/Dockerfile stage `render`,
server/deploy; docs/self-hosting/render.md, docs/decisions/0142).

The Blueprint and .dockerignore are checked as text. The image drill runs only
with `AGATHA_DOCKER=1` (CI job `server-image`): it builds the `render` stage and
runs it on compose's Postgres the way Render would: started as root on a disk
the server's user does not own, the database URL with its password from the
environment (the opt-in of proposed decision 121eb700). Then it backs up with
real age and rclone to a local path and restores /data from that backup.
"""

import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from agatha_server.settings import Settings
from dockerkit import Compose, compose_stack, get

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "server"
ROOT_BLUEPRINT = ROOT / "render.yaml"
BLUEPRINT = ROOT_BLUEPRINT.read_text() if ROOT_BLUEPRINT.exists() else ""
# render.yaml is agathaOS's own server: the public export leaves it out
# (docs/decisions/0193), and the image drill below still runs there.
needs_root_blueprint = pytest.mark.skipif(not ROOT_BLUEPRINT.exists(), reason="no render.yaml")


def blueprint_env() -> dict[str, str]:
    """`key: value` pairs of the Blueprint's envVars (plain values only)."""
    pairs = re.findall(r"- key: (\S+)\n\s+value: (\S+)", BLUEPRINT)
    return {key: value.strip('"') for key, value in pairs}


@needs_root_blueprint
def test_the_blueprint_builds_the_render_stage_with_a_disk_and_postgres() -> None:
    assert "dockerfilePath: ./server/Dockerfile" in BLUEPRINT
    assert re.search(r"(?m)^FROM runtime AS render$", (SERVER / "Dockerfile").read_text())
    # Render builds the last stage: it must be the Render one.
    stages = re.findall(r"(?m)^FROM .*", (SERVER / "Dockerfile").read_text())
    assert stages[-1] == "FROM runtime AS render"
    assert "mountPath: /data" in BLUEPRINT and "healthCheckPath: /health" in BLUEPRINT
    assert (
        'postgresMajorVersion: "17"' in BLUEPRINT
        and "postgresql-client-17" in (SERVER / "Dockerfile").read_text()
    )
    env = blueprint_env()
    assert env["PORT"] == "7340" and env["AGATHA_PERSON"] == "p_agatha_server"


@needs_root_blueprint
def test_each_log_of_the_blueprint_has_its_own_deploy_key() -> None:
    """The project log and the organization log, one key file each, in order
    (decision record 0148), and the settings accept them."""
    env = blueprint_env()
    assert env["AGATHA_LOG_REMOTE"] == "git@github.com:example-org/agatha-log.git"
    assert env["AGATHA_LOG_REMOTES"] == "git@github.com:example-org/agatha-org-log.git"
    assert env["AGATHA_GIT_SSH_KEY_FILE"] == "/etc/secrets/deploy_key"
    assert env["AGATHA_GIT_SSH_KEY_FILES"] == "/etc/secrets/org_log_deploy_key"
    settings = Settings.from_env({**env, "AGATHA_ORIGIN": "https://app.example.com"})
    assert len(settings.deploy_key_files) == len(settings.log_remotes) == 1


@needs_root_blueprint
def test_only_the_database_url_comes_from_the_platform() -> None:
    """The opt-in sits next to the fromDatabase binding, and no other secret is
    a value: the rest are files Render mounts at /etc/secrets."""
    assert re.search(
        r"- key: AGATHA_DATABASE_URL\n\s+fromDatabase:\n\s+name: agatha-db\n"
        r"\s+property: connectionString",
        BLUEPRINT,
    )
    env = blueprint_env()
    assert env["AGATHA_DATABASE_URL_FROM_ENV"] == "1"
    assert BLUEPRINT.count("fromDatabase:") == 1
    secret_named = [k for k in env if re.search("TOKEN|PASSWORD|SECRET|PRIVATE", k)]
    assert all(k.endswith("_FILE") for k in secret_named)
    files = {v for v in env.values() if v.startswith("/etc/secrets/")}
    assert files == {
        "/etc/secrets/deploy_key",
        "/etc/secrets/org_log_deploy_key",
        "/etc/secrets/known_hosts",
        "/etc/secrets/github_token",
        "/etc/secrets/rclone.conf",
    }


@needs_root_blueprint
def test_secret_files_never_enter_the_build_context() -> None:
    """Render copies secret files into the root of the build context; the
    ignore rules after the last allow rule must exclude each one."""
    lines = [
        line.strip()
        for line in (ROOT / ".dockerignore").read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    last_allow = max(i for i, line in enumerate(lines) if line.startswith("!"))
    ignored = set(lines[last_allow + 1 :])
    for path in re.findall(r"/etc/secrets/(\S+)", BLUEPRINT):
        assert path in ignored


@pytest.mark.parametrize(
    ("shell", "script"), [("sh", "agatha-render"), ("bash", "backup-render.sh")]
)
def test_scripts_parse(shell: str, script: str) -> None:
    subprocess.run([shell, "-n", str(SERVER / "deploy" / script)], check=True)


def server_as_on_render(disk: str, backups: Path) -> Any:
    def settings(password: str) -> dict[str, Any]:
        return {
            "build": {"context": str(ROOT), "dockerfile": "server/Dockerfile", "target": "render"},
            "image": "agatha-server:render",
            "environment": {
                "AGATHA_DATABASE_URL": f"postgresql://agatha:{password}@db:5432/agatha",
                "AGATHA_DATABASE_URL_FROM_ENV": "1",
                "AGATHA_DATABASE_PASSWORD_FILE": "",
                "AGATHA_BACKUP_REMOTE": "/backups",
            },
            "volumes": ["disk:/data", f"{backups}:/backups"],
        }

    return settings


def valid_events(compose: Compose, team: str) -> int:
    count = compose.run(
        "exec",
        "-T",
        "db",
        "psql",
        "-U",
        "agatha",
        "-d",
        "agatha",
        "-tAc",
        f"SELECT count(*) FROM {team}.events WHERE status = 'valid'",
        check=False,
    ).strip()
    return int(count) if count.isdigit() else 0


@pytest.mark.docker
@pytest.mark.skipif(os.environ.get("AGATHA_DOCKER") != "1", reason="set AGATHA_DOCKER=1")
def test_the_render_image_runs_backs_up_and_restores(tmp_path: Path) -> None:
    # Render's disk: owned by root and not empty (so Docker copies nothing from
    # the image into it), unlike a fresh named volume.
    disk = f"agatha-render-disk-{os.getpid()}-{time.monotonic_ns()}"
    subprocess.run(["docker", "volume", "create", disk], check=True, capture_output=True)
    subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--user",
            "root",
            "--volume",
            f"{disk}:/data",
            "--entrypoint",
            "sh",
            "postgres:17.6-bookworm",
            "-c",
            "chown 0:0 /data && chmod 0755 /data && mkdir /data/lost+found",
        ],
        check=True,
        capture_output=True,
    )
    backups = tmp_path / "backups"
    backups.mkdir()
    backups.chmod(0o777)
    stack = compose_stack(
        tmp_path / "stack",
        server_as_on_render(disk, backups),
        {"disk": {"name": disk, "external": True}},
    )
    try:
        with stack as running:
            compose, team, password, port = running

            def server(*args: str, user: str | None = None) -> str:
                as_user = ["--user", user] if user else []
                return compose.run("exec", "-T", *as_user, "server", *args)

            try:
                status, _ = get(f"http://127.0.0.1:{port}/health")
                assert status == 200
                # Started as root, the server runs as uid 10001 and owns the disk.
                assert "Uid:\t10001" in server("grep", "Uid", "/proc/1/status")
                assert server("stat", "-c", "%u", "/data", "/data/home").split() == ["10001"] * 2
                assert server("find", "/data", "!", "-user", "10001").strip() == ""
                deadline = time.monotonic() + 60
                while valid_events(compose, team) == 0 and time.monotonic() < deadline:
                    time.sleep(1)
                assert valid_events(compose, team) > 0, compose.run("logs", "server")
                assert password not in compose.run("logs", "server")

                recipient = server(
                    "sh",
                    "-c",
                    "age-keygen -o /tmp/key 2>/dev/null && age-keygen -y /tmp/key",
                    user="10001",
                ).strip()
                assert recipient.startswith("age1")
                out = compose.run(
                    "exec",
                    "-T",
                    "-e",
                    f"AGATHA_BACKUP_RECIPIENT={recipient}",
                    "server",
                    "agatha-render",
                    "backup",
                )
                (stamp,) = [p.name for p in backups.iterdir()]
                assert f"copied {stamp}" in out
                # The backup is private to the server's user (umask 077); open
                # this test copy so the host's user can read it.
                modes = server("sh", "-c", f"stat -c %a /backups/{stamp} /backups/{stamp}/*")
                assert modes.split("\n")[0] == "700"
                assert {line for line in modes.strip().split("\n")[1:]} == {"600"}
                server("chmod", "-R", "a+rX", "/backups")
                assert {p.name for p in (backups / stamp).iterdir()} == {
                    "agatha.pgdump.age",
                    "data.tar.age",
                    "SHA256SUMS",
                }
                for name in ("agatha.pgdump.age", "data.tar.age"):
                    assert password.encode() not in (backups / stamp / name).read_bytes()
                listing = server(
                    "sh",
                    "-c",
                    f"age -d -i /tmp/key /backups/{stamp}/data.tar.age | tar -t",
                    user="10001",
                )
                assert "./home/config.toml" in listing.split()
                dump = server(
                    "sh",
                    "-c",
                    f"age -d -i /tmp/key /backups/{stamp}/agatha.pgdump.age | pg_restore --list",
                    user="10001",
                )
                assert f"TABLE {team} events" in dump

                server("touch", "/data/after-backup", user="10001")
                out = server("agatha-render", "restore-data", stamp, "/tmp/key")
                assert "restored" in out
                top = server("ls", "-A", "/data").split()
                assert "after-backup" not in top and "home" in top
                (aside,) = [name for name in top if name.startswith("before-restore-")]
                assert "after-backup" in server("ls", "-A", f"/data/{aside}").split()
                server("agatha-render", "agatha", "verify")
            finally:
                # Let the host's user remove what uid 10001 wrote.
                server("chmod", "-R", "a+rwX", "/backups")
    finally:
        subprocess.run(["docker", "volume", "rm", disk], check=False, capture_output=True)
