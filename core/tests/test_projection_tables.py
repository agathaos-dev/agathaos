"""Projection tables: dropped and rebuilt from the log, byte-identical JSON."""

import sqlite3
from typing import Any

import pytest
from agatha_core.projection import ENTITY_KINDS, project
from agatha_core.sqldb import PROJECTION_TABLES, drop_tables, read_tables, write_tables
from agatha_core.store import SQLiteEventStore
from testkit import load_vector

SCENARIOS = [
    "multi_repo_task_closure",
    "superseded_decision",
    "concurrent_queues",
    "concurrent_role_revocation",
    "key_revoked_before_use",
    "suppression_keeps_state",
]


def filled_store() -> tuple[SQLiteEventStore, int]:
    store = SQLiteEventStore()
    count = 0
    for name in SCENARIOS[:1]:
        for event in load_vector(f"projection/{name}.json")["events"]:
            store.append(event)
            count += 1
    return store, count


def tables(conn: sqlite3.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


@pytest.mark.parametrize("name", SCENARIOS)
def test_rebuild_after_drop_is_byte_identical(name: str) -> None:
    store = SQLiteEventStore()
    for event in load_vector(f"projection/{name}.json")["events"]:
        store.append(event)
    write_tables(store.conn, project(store.valid_events()))
    before = read_tables(store.conn).to_json()
    drop_tables(store.conn)
    assert not tables(store.conn) & set(PROJECTION_TABLES)
    write_tables(store.conn, project(store.valid_events()))
    after = read_tables(store.conn).to_json()
    assert before == after == project(store.valid_events()).to_json()


def test_drop_keeps_the_event_log() -> None:
    store, count = filled_store()
    write_tables(store.conn, project(store.valid_events()))
    drop_tables(store.conn)
    assert len(store) == count
    assert "events" in tables(store.conn)


def test_entities_are_queryable_rows() -> None:
    vector: dict[str, Any] = load_vector("projection/multi_repo_task_closure.json")
    store, _ = filled_store()
    write_tables(store.conn, project(store.valid_events()))
    (task_id,) = vector["expect"]["tasks"]
    row = store.conn.execute(
        "SELECT doc FROM projection_entities WHERE kind = 'tasks' AND id = ?", (task_id,)
    ).fetchone()
    assert '"state":"deployed"' in row[0]


def test_failed_write_keeps_previous_tables() -> None:
    store, _ = filled_store()
    state = project(store.valid_events())
    write_tables(store.conn, state)
    broken = project([])
    del broken.doc["tasks"]
    with pytest.raises(KeyError):
        write_tables(store.conn, broken)
    assert read_tables(store.conn).to_json() == state.to_json()


def test_empty_log_round_trips() -> None:
    conn = sqlite3.connect(":memory:")
    state = project([])
    write_tables(conn, state)
    assert read_tables(conn).to_json() == state.to_json()
    assert all(read_tables(conn).doc[kind] == {} for kind in ENTITY_KINDS)
