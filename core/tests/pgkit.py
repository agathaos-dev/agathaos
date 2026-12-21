"""A Postgres for tests: `AGATHA_TEST_POSTGRES_URL`, else a throwaway cluster.

The throwaway cluster needs `initdb` and `pg_ctl` on PATH. Without either, the
Postgres tests skip, unless `AGATHA_POSTGRES_REQUIRED=1` (CI), where they fail.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port: int = s.getsockname()[1]
        return port


@contextmanager
def throwaway_cluster() -> Iterator[str]:
    """initdb a cluster in a temporary directory, start it on loopback, yield its URL."""
    # Postgres on macOS stops at startup without a valid locale in the environment.
    env = {**os.environ, "LC_ALL": "C", "LANG": "C"}
    with tempfile.TemporaryDirectory(prefix="agatha-pg-") as tmp:
        data = Path(tmp) / "data"
        subprocess.run(
            [
                "initdb",
                "-D",
                str(data),
                "-U",
                "agatha",
                "--auth=trust",
                "-E",
                "UTF8",
                "--no-locale",
            ],
            check=True,
            capture_output=True,
            env=env,
        )
        port = _free_port()
        options = f"-p {port} -k {tmp} -c listen_addresses=127.0.0.1 -c fsync=off"
        subprocess.run(
            ["pg_ctl", "-D", str(data), "-o", options, "-l", f"{tmp}/log", "-w", "start"],
            check=True,
            capture_output=True,
            env=env,
        )
        try:
            yield f"postgresql://agatha@127.0.0.1:{port}/postgres"
        finally:
            subprocess.run(
                ["pg_ctl", "-D", str(data), "-m", "immediate", "stop"],
                check=False,
                capture_output=True,
                env=env,
            )


@contextmanager
def postgres_url() -> Iterator[str]:
    url = os.environ.get("AGATHA_TEST_POSTGRES_URL")
    if url:
        yield url
        return
    if shutil.which("initdb") and shutil.which("pg_ctl"):
        with throwaway_cluster() as started:
            yield started
        return
    if os.environ.get("AGATHA_POSTGRES_REQUIRED") == "1":
        pytest.fail("no Postgres: set AGATHA_TEST_POSTGRES_URL or put initdb on PATH")
    pytest.skip("no Postgres: set AGATHA_TEST_POSTGRES_URL or put initdb on PATH")


def fresh_schema() -> str:
    """A schema name no other test uses, so tests sharing a database stay apart."""
    return "t_" + uuid.uuid4().hex[:20]


def fresh_database(url: str) -> str:
    """A new empty database on the server of `url`; its URL.

    For tests whose schema names are fixed (a team id), so they never meet
    another test's tables on a shared server.
    """
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    name = "agatha_" + uuid.uuid4().hex[:16]
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    params = conninfo_to_dict(url)
    params["dbname"] = name
    return make_conninfo(**{k: str(v) for k, v in params.items() if v is not None})
