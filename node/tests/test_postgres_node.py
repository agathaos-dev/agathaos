"""A node whose events live in Postgres (docs/decisions/0140): `AGATHA_DATABASE_URL`.

The events and the node-local tables (projection cache, log-file marks,
ingestion cursors) go to the team's schema in Postgres; no SQLite file is made.
"""

from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from agatha_core.sqldb import PostgresDatabase, SQLiteDatabase, drop_tables
from agatha_core.store import PostgresEventStore, SQLiteEventStore
from agatha_node import ingest
from agatha_node.github import token_from_environment
from agatha_node.team import (
    DATABASE_PASSWORD_FILE,
    DATABASE_URL,
    STORES,
    TeamNode,
    database_url,
    fresh_state,
)
from agatha_node.verify import verify
from nodekit import Fleet, found_team
from pgkit import fresh_database, postgres_url


@pytest.fixture(scope="module")
def pg_server() -> Iterator[str]:
    with postgres_url() as url:
        yield url


@pytest.fixture
def pg_fleet(pg_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Fleet:
    monkeypatch.setenv(DATABASE_URL, fresh_database(pg_server))
    return found_team(tmp_path, nodes={"n_server": "p_luis"})


def test_a_joined_team_keeps_its_events_in_postgres(pg_fleet: Fleet) -> None:
    with pg_fleet.node("n_server") as node:
        assert isinstance(node.store, PostgresEventStore)
        assert node.store.schema == pg_fleet.team.team
        ids = node.store.canonical_ids()
        assert ids and pg_fleet.task in node.state().doc["tasks"]
        assert verify(node).problems == []
    url = database_url()
    assert url is not None
    with psycopg.connect(url) as conn:
        row = conn.execute(f"SELECT count(*) FROM {pg_fleet.team.team}.events").fetchone()
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = %s",
                (pg_fleet.team.team,),
            )
        }
    assert row is not None and row[0] == len(ids)
    assert {"events", "node_log_files", "projection_meta", "projection_entities"} <= tables
    assert not pg_fleet.homes["n_server"].db_path(pg_fleet.team.team).exists()


def test_ingestion_cursors_and_deferred_commits_live_in_postgres(pg_fleet: Fleet) -> None:
    with pg_fleet.node("n_server") as node:
        assert isinstance(node.db, PostgresDatabase)
        node.db.script(ingest._SCHEMA)
        cursors = ingest.Cursors(node.db, "etag:")
        cursors["a"] = "1"
        cursors["a"] = "2"
        cursors["b"] = "3"
        assert dict(cursors) == {"a": "2", "b": "3"}
        del cursors["b"]
        assert list(cursors) == ["a"]
        with node.db.transaction():
            node.db.execute("INSERT INTO node_ci_open (repo, sha) VALUES (?, ?)", ("r", "s"))
        assert ingest.ci_running(node) == {("r", "s")}
        with pytest.raises(RuntimeError), node.db.transaction():
            node.db.execute("DELETE FROM node_ci_open")
            raise RuntimeError("rolled back")
        assert ingest.ci_running(node) == {("r", "s")}
        ingestor = ingest.Ingestor(node)
        unknown = "sha256:" + "ab" * 32
        for source in ("git", "github"):
            ingestor.commit(
                "github.com/acme/api", "c0ffee", [unknown], source, ingest.IngestReport()
            )
        rows = node.db.query("SELECT sha, source FROM node_deferred")
        assert rows == [("c0ffee", "github")]
        ingestor.retry_deferred(ingest.IngestReport())  # still unknown: stays deferred
        assert len(node.db.query("SELECT sha FROM node_deferred")) == 1


def test_verify_repairs_a_tampered_projection_in_postgres(pg_fleet: Fleet) -> None:
    with pg_fleet.node("n_server") as node:
        node.db.execute("UPDATE projection_entities SET doc = '{}' WHERE kind = 'tasks'")
        assert any("projection" in p for p in verify(node).problems)
        assert verify(node, repair=True).repaired
        assert verify(node).problems == []
        drop_tables(node.db)
        assert fresh_state(node).doc["tasks"]  # rebuilt when the tables are gone


def test_sync_twice_imports_nothing_new(pg_fleet: Fleet) -> None:
    with pg_fleet.node("n_server") as node:
        again = node.sync()
    assert again.imported_total == 0 and again.exported == 0


def test_without_the_variable_a_node_stays_on_sqlite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(DATABASE_URL, raising=False)
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    with fleet.node("n_luis_mac") as node:
        assert isinstance(node.store, SQLiteEventStore) and isinstance(node.db, SQLiteDatabase)
        assert node.db.conn is node.store.conn


def test_the_database_password_comes_from_a_file(tmp_path: Path) -> None:
    secret = tmp_path / "pg_password"
    secret.write_text("s3cret\n")
    url = database_url(
        {DATABASE_URL: "postgresql://agatha@db/agatha", DATABASE_PASSWORD_FILE: str(secret)}
    )
    assert url is not None and "s3cret" in url and "s3cret\n" not in url
    assert database_url({}) is None
    assert database_url({DATABASE_URL: "postgresql://db/a"}) == "postgresql://db/a"


def test_the_github_token_comes_from_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = tmp_path / "github_token"
    secret.write_text("ghs_example\n")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("GITHUB_TOKEN_FILE", str(secret))
    assert token_from_environment() == "ghs_example"
    monkeypatch.setenv("GITHUB_TOKEN", "from_env")
    assert token_from_environment() == "from_env"


def test_a_team_node_gives_its_connection_back_to_a_bounded_pool(pg_fleet: Fleet) -> None:
    # Pooled since docs/decisions/0182: closed nodes keep at most STORES.total open.
    node = TeamNode(pg_fleet.homes["n_server"], pg_fleet.team.team)
    node.close()
    node.close()  # a second close gives nothing back twice
    assert isinstance(node.store, PostgresEventStore) and not node.store.conn.closed
    STORES.clear()
    assert node.store.conn.closed


def test_the_relay_poll_reads_the_last_seq_on_one_connection(pg_fleet: Fleet) -> None:
    from agatha_node.relay import LastSeq

    home = pg_fleet.homes["n_server"]
    last = LastSeq(home, pg_fleet.team.team)
    try:
        with pg_fleet.node("n_server") as node:
            row = node.db.query("SELECT max(seq) FROM events")
        assert last() == int(row[0][0])
        conn = last._conn
        assert last() == int(row[0][0]) and last._conn is conn
    finally:
        last.close()
