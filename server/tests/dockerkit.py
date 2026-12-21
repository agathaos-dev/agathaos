"""The server's compose stack for docker tests: Postgres, the server and a team
log on the host (test_docker_smoke.py, test_backup_restore.py)."""

import json
import os
import secrets
import socket
import subprocess
import urllib.request
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from nodekit import found_team

SERVER = Path(__file__).resolve().parents[1]
ORIGIN = "http://localhost:7340"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


class Compose:
    def __init__(self, project: str, files: list[Path], env: dict[str, str]) -> None:
        self.base = ["docker", "compose", "--project-name", project]
        for file in files:
            self.base += ["--file", str(file)]
        self.env = {**os.environ, **env}

    def run(self, *args: str, check: bool = True) -> str:
        result = subprocess.run(
            [*self.base, *args], env=self.env, capture_output=True, text=True, check=False
        )
        if check and result.returncode != 0:
            raise AssertionError(f"{' '.join(args)}: {result.stdout}\n{result.stderr}")
        return result.stdout + result.stderr


@contextmanager
def compose_stack(
    tmp_path: Path,
    server: Callable[[str], dict[str, Any]] | None = None,
    volumes: dict[str, Any] | None = None,
) -> Iterator[tuple[Compose, str, str, int]]:
    """Starts the stack (building the image) and removes it, volumes included.

    `server`, given the database password, returns more settings of the server
    service: its keys replace the smoke test's, its `environment` and `volumes`
    extend them. `volumes` adds top-level volumes.
    """
    fleet = found_team(tmp_path / "fleet", nodes={"n_luis_mac": "p_luis"})
    log_dir = Path(fleet.remote)
    # The container's user (uid 10001) pushes to this bind-mounted bare repository.
    subprocess.run(["chmod", "-R", "a+rwX", str(log_dir)], check=True)
    secret_dir = tmp_path / "secrets"
    secret_dir.mkdir()
    password = secrets.token_urlsafe(24)
    (secret_dir / "db_password").write_text(password)
    (secret_dir / "deploy_key").write_text("")  # a local log remote needs no ssh key
    (secret_dir / "github_token").write_text("")
    for secret in secret_dir.iterdir():
        secret.chmod(0o644)  # read by the container's user; the directory stays private
    # The bare repository belongs to the host's user, not the container's: git
    # refuses it unless safe.directory comes from a global (or system) config.
    # Git ignores safe.directory set through GIT_CONFIG_* variables.
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("[safe]\n\tdirectory = *\n")
    gitconfig.chmod(0o644)
    port = free_port()
    service: dict[str, Any] = {
        "environment": {"GIT_CONFIG_GLOBAL": "/smoke/gitconfig", "AGATHA_SYNC_INTERVAL": "2"},
        "volumes": [f"{log_dir}:/smoke/log.git", f"{gitconfig}:/smoke/gitconfig:ro"],
        "ports": [f"127.0.0.1:{port}:7340"],
    }
    for key, value in (server(password) if server else {}).items():
        if key == "environment":
            service["environment"] = {**service["environment"], **value}
        elif key == "volumes":
            service["volumes"] = [*service["volumes"], *value]
        else:
            service[key] = value
    override = tmp_path / "compose.smoke.yaml"
    override.write_text(
        json.dumps(
            {
                "services": {"server": service},
                "volumes": volumes or {},
                "secrets": {
                    name: {"file": str(secret_dir / name)}
                    for name in ("db_password", "deploy_key", "github_token")
                },
            }
        )
    )
    compose = Compose(
        f"agatha-smoke-{secrets.token_hex(4)}",
        [SERVER / "compose.yaml", override],
        {
            "AGATHA_ORIGIN": ORIGIN,
            "AGATHA_LOG_REMOTE": "/smoke/log.git",
            "AGATHA_PERSON": "p_agatha_server",
            "AGATHA_DOMAIN": "unused.invalid",
        },
    )
    try:
        compose.run("up", "--detach", "--build", "--wait", "--wait-timeout", "180")
        yield compose, fleet.team.team, password, port
    finally:
        compose.run("down", "--volumes", "--remove-orphans", check=False)


def get(url: str) -> tuple[int, str]:
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.read().decode()
