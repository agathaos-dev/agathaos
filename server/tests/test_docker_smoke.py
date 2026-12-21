"""Smoke test of the image: `docker compose` runs the server with Postgres, it
answers `/health` and the web app, joins a team log and stores its events in
Postgres, and no secret shows in the image or the logs (docs/decisions/0140).

Runs only with `AGATHA_DOCKER=1` (CI job `server-image`): it builds the image.
"""

import json
import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from dockerkit import Compose, compose_stack, get

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("AGATHA_DOCKER") != "1", reason="set AGATHA_DOCKER=1"),
]


@pytest.fixture
def stack(tmp_path: Path) -> Iterator[tuple[Compose, str, str, int]]:
    with compose_stack(tmp_path) as running:
        yield running


def test_compose_runs_the_server_with_postgres(stack: tuple[Compose, str, str, int]) -> None:
    compose, team, password, port = stack
    status, body = get(f"http://127.0.0.1:{port}/health")
    assert status == 200 and json.loads(body)["status"] == "ok"
    status, body = get(f"http://127.0.0.1:{port}/")
    assert status == 200 and "<div id=" in body

    query = f"SELECT count(*) FROM {team}.events WHERE status = 'valid'"
    deadline = time.monotonic() + 60
    count = ""
    while time.monotonic() < deadline:
        count = compose.run(
            "exec", "-T", "db", "psql", "-U", "agatha", "-d", "agatha", "-tAc", query, check=False
        ).strip()
        if count.isdigit() and int(count) > 0:
            break
        time.sleep(1)
    assert count.isdigit() and int(count) > 0, f"{count}\n{compose.run('logs', 'server')}"

    # The node CLI in the container reads the same Postgres; the log and the store agree.
    compose.run("exec", "-T", "server", "agatha-server", "agatha", "verify")

    # The node-local tables are in the team's schema too; the volume has no SQLite file.
    tables = compose.run(
        "exec",
        "-T",
        "db",
        "psql",
        "-U",
        "agatha",
        "-d",
        "agatha",
        "-tAc",
        "SELECT table_name FROM information_schema.tables "
        f"WHERE table_schema = '{team}' ORDER BY table_name",
    ).split()
    assert {"events", "node_log_files", "projection_entities", "projection_meta"} <= set(tables)
    on_volume = compose.run("exec", "-T", "server", "find", "/data/home", "-name", "*.db")
    assert on_volume.strip() == ""

    image = subprocess.run(
        ["docker", "image", "inspect", "agatha-server:local"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    history = subprocess.run(
        ["docker", "image", "history", "--no-trunc", "agatha-server:local"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    logs = compose.run("logs", "server")
    for text in (image, history, logs):
        assert password not in text
    assert "/data" in image and "agatha-server" in image
