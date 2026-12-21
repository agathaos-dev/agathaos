"""Compose smoke test of one organization with two projects (phase 10,
docs/decisions/0146): the server joins the organization log and both project logs
from `AGATHA_LOG_REMOTE` and `AGATHA_LOG_REMOTES`, and stores each in its own
Postgres schema.

Runs only with `AGATHA_DOCKER=1`: it builds the image.
"""

import os
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from dockerkit import Compose, compose_stack, get
from nodekit import bare_remote, seed_log
from test_organization import LEDGER, ORG, PAYMENTS, Logs

pytestmark = [
    pytest.mark.docker,
    pytest.mark.skipif(os.environ.get("AGATHA_DOCKER") != "1", reason="set AGATHA_DOCKER=1"),
]
LOGS = (ORG, PAYMENTS, LEDGER)


@pytest.fixture
def stack(tmp_path: Path) -> Iterator[tuple[Compose, int]]:
    logs = Logs()
    logs.build()
    mounts = []
    for log in LOGS:
        remote = Path(bare_remote(tmp_path / "logs" / f"{log}.git"))
        (tmp_path / "seed" / log).mkdir(parents=True)
        seed_log(str(remote), logs.stores[log].valid_events(), tmp_path / "seed" / log)
        subprocess.run(["chmod", "-R", "a+rwX", str(remote)], check=True)
        mounts.append(f"{remote}:/org/{log}.git")
    server = {
        "environment": {
            "AGATHA_LOG_REMOTE": f"/org/{PAYMENTS}.git",
            "AGATHA_LOG_REMOTES": f"/org/{ORG}.git /org/{LEDGER}.git",
            "AGATHA_PERSON": "p_server",
        },
        "volumes": mounts,
    }
    with compose_stack(tmp_path, server=lambda _: server) as (compose, _, _, port):
        yield compose, port


def test_compose_serves_an_organization_with_two_projects(stack: tuple[Compose, int]) -> None:
    compose, port = stack
    status, _ = get(f"http://127.0.0.1:{port}/health")
    assert status == 200
    counts: dict[str, str] = {}
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        for log in LOGS:
            counts[log] = compose.run(
                "exec",
                "-T",
                "db",
                "psql",
                "-U",
                "agatha",
                "-d",
                "agatha",
                "-tAc",
                f"SELECT count(*) FROM {log}.events WHERE status = 'valid'",
                check=False,
            ).strip()
        if all(c.isdigit() and int(c) > 0 for c in counts.values()):
            break
        time.sleep(1)
    assert all(c.isdigit() and int(c) > 0 for c in counts.values()), (
        f"{counts}\n{compose.run('logs', 'server')}"
    )
    for log in LOGS:  # each log and its store agree
        compose.run("exec", "-T", "server", "agatha-server", "agatha", "verify", "--team", log)
