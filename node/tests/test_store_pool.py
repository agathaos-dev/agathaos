"""A hosted node's requests stay cheap on a small instance (docs/decisions/0182).

Postgres event stores are pooled between TeamNodes and catch up with what other
stores wrote; the projection is recomputed once per change of the log, by one
thread, and kept in memory as a copy each caller parses for itself; a sync round
that found nothing new rewrites no projection tables.
"""

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from agatha_core.sqldb import write_tables
from agatha_core.store import PostgresEventStore, postgres_schema
from agatha_core.validate import Status
from agatha_node import team as team_module
from agatha_node.emit import wall_ms
from agatha_node.team import DATABASE_URL, STORES, StorePool, TeamNode, database_url, fresh_state
from nodekit import Fleet, found_team
from pgkit import fresh_database, postgres_url


@pytest.fixture(scope="module")
def pg_server() -> Iterator[str]:
    with postgres_url() as url:
        yield url


@pytest.fixture
def pg_fleet(pg_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Fleet]:
    monkeypatch.setenv(DATABASE_URL, fresh_database(pg_server))
    yield found_team(tmp_path, nodes={"n_server": "p_luis"})
    STORES.clear()


def proposal(node: TeamNode, initiative: str, title: str) -> dict[str, Any]:
    return node.emitter.build(
        "task.proposed",
        node.emitter.agent_actor("claude-code"),
        {"initiative": initiative, "title": title},
    )


def test_a_closed_node_lends_its_store_to_the_next_one(pg_fleet: Fleet) -> None:
    with pg_fleet.node("n_server") as node:
        store = node.store
    assert isinstance(store, PostgresEventStore)
    with pg_fleet.node("n_server") as node:
        assert node.store is store  # no new connection, no schema check, no full read
        assert not store.conn.closed
    with pg_fleet.node("n_server") as first, pg_fleet.node("n_server") as second:
        assert first.store is not second.store  # lent to one node at a time


def test_a_lent_store_catches_up_with_another_writer(pg_fleet: Fleet) -> None:
    with pg_fleet.node("n_server") as node:
        event = proposal(node, pg_fleet.initiative, "Written by another process")
    url = database_url()
    assert url is not None
    other = PostgresEventStore(url, postgres_schema(pg_fleet.team.team))
    assert other.append(event).status is Status.VALID
    other.close()
    with pg_fleet.node("n_server") as node:
        assert event["id"] in node.store.canonical_ids()
        assert node.store.heads() == [event["id"]]
        assert fresh_state(node).doc["at"] == node.store.canonical_ids()[-1]


def test_a_pooled_store_of_a_dropped_schema_is_replaced(pg_fleet: Fleet) -> None:
    with pg_fleet.node("n_server") as node:
        store = node.store
    url = database_url()
    assert url is not None
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(f'DROP SCHEMA "{pg_fleet.team.team}" CASCADE')
    with pg_fleet.node("n_server") as node:
        assert node.store is not store
        assert node.store.canonical_ids() == []


def test_the_pool_keeps_a_bounded_number_of_connections(pg_fleet: Fleet) -> None:
    url = database_url()
    assert url is not None
    pool = StorePool(per_log=2, total=3)
    clock = wall_ms
    lent = [pool.take(url, f"t_pool_{i % 2}", clock) for i in range(6)]
    for store in lent:
        pool.give(url, store.schema, clock, store)
    assert sum(not s.conn.closed for s in lent) == 3
    pool.clear()
    assert all(s.conn.closed for s in lent)


def test_requests_together_recompute_a_stale_projection_once(
    pg_fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pg_fleet.node("n_server") as node:
        node.store.append(proposal(node, pg_fleet.initiative, "Makes the projection stale"))
    writes: list[str] = []

    def counted(db: Any, state: Any) -> None:
        writes.append(state.doc["at"])
        write_tables(db, state)

    monkeypatch.setattr(team_module, "write_tables", counted)
    team_module._states.clear()
    start = threading.Barrier(4)
    found: list[int] = []

    def request() -> None:
        with pg_fleet.node("n_server") as node:
            start.wait()
            found.append(len(fresh_state(node).doc["tasks"]))

    threads = [threading.Thread(target=request) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(writes) == 1
    assert len(set(found)) == 1 and len(found) == 4


def test_each_caller_gets_its_own_copy_of_the_projection(pg_fleet: Fleet) -> None:
    with pg_fleet.node("n_server") as node:
        doc = fresh_state(node).doc
        doc["tasks"].clear()
        assert pg_fleet.task in fresh_state(node).doc["tasks"]


def test_a_sync_round_with_nothing_new_rewrites_no_projection(
    pg_fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pg_fleet.node("n_server") as node:
        node.sync()
    writes: list[str] = []
    monkeypatch.setattr(team_module, "write_tables", lambda db, state: writes.append("w"))
    with pg_fleet.node("n_server") as node:
        node.sync()
    assert writes == []
