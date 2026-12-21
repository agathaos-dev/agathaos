"""Postgres event store: the SQLite store's behaviour on Postgres (docs/decisions/0140)."""

import json
import random
from collections.abc import Callable, Iterator

import psycopg
import pytest
from agatha_core.ids import event_file_bytes
from agatha_core.order import order
from agatha_core.store import PostgresEventStore, SQLiteEventStore, postgres_schema
from agatha_core.validate import Reason, Status
from pgkit import fresh_schema, postgres_url
from test_store import EXPECTED_STATUSES, MIXED, forged, team_log

Factory = Callable[..., PostgresEventStore]


@pytest.fixture(scope="module")
def pg_url() -> Iterator[str]:
    with postgres_url() as url:
        yield url


@pytest.fixture
def make_store(pg_url: str) -> Iterator[Factory]:
    opened: list[PostgresEventStore] = []
    schema = fresh_schema()

    def make(schema_name: str = schema) -> PostgresEventStore:
        store = PostgresEventStore(pg_url, schema_name, now_ms=lambda: 42)
        opened.append(store)
        return store

    yield make
    for store in opened:
        store.close()


def test_log_in_order_is_valid_and_canonically_ordered(make_store: Factory) -> None:
    log = team_log()
    store = make_store()
    for event in log.events:
        store.append(event)
    assert [r.status for r in store.rows()] == [Status.VALID] * len(log.events)
    assert store.canonical_ids() == order(log.events)
    assert store.heads() == log.heads()
    assert len(store) == len(log.events)
    assert next(store.rows()).received_at == 42
    assert store.append(log.events[3]).duplicate


def test_file_bytes_round_trip_as_stored_bytes(make_store: Factory) -> None:
    log = team_log()
    store = make_store()
    for event in log.events:
        store.append(event_file_bytes(event))
    stored = store.get(log.events[0]["id"])
    assert stored is not None and isinstance(stored.body, bytes)
    assert stored.event == log.events[0]


def test_pending_then_resolved_and_reopened(make_store: Factory) -> None:
    log = team_log()
    *head, last = log.events
    store = make_store()
    first = store.append(last)
    assert first.status is Status.PENDING and first.reason == Reason.PARENTS_MISSING
    for event in head[:-1]:
        store.append(event)
    reopened = make_store()
    assert reopened.append(head[-1]).resolved == (first.seq,)
    assert [e["id"] for e in reopened.valid_events()] == order(log.events)


def test_invalid_and_forged_events_are_stored(make_store: Factory) -> None:
    log = team_log()
    store = make_store()
    for event in log.events[:-1]:
        store.append(event)
    real = log.events[-1]
    assert store.append(forged(real)).reason == Reason.BAD_SIGNATURE
    assert store.append(real).status is Status.VALID
    tampered = json.loads(json.dumps(real))
    tampered["data"]["ref"] = "def456"
    assert store.append(tampered).reason == Reason.ID_MISMATCH
    assert store.append(b"not json").status is Status.INVALID
    assert len(list(store.rows(Status.INVALID))) == 3


def test_same_statuses_as_sqlite_in_any_order(make_store: Factory) -> None:
    rng = random.Random(7)
    for _ in range(3):
        events = list(MIXED)
        rng.shuffle(events)
        store = make_store(fresh_schema())
        for event in events:
            store.append(event)
        got = {
            json.dumps([r.event.get("id"), r.event.get("signature")]): (r.status.value, r.reason)
            for r in store.rows()
            if r.event is not None
        }
        assert sorted(got.values()) == sorted(EXPECTED_STATUSES.values())


def _raises(store: PostgresEventStore, sql: str, match: str) -> None:
    with pytest.raises(psycopg.errors.RaiseException, match=match):
        store.conn.execute(sql)


def test_rows_cannot_be_deleted_truncated_or_rewritten(make_store: Factory) -> None:
    store = make_store()
    for event in team_log().events:
        store.append(event)
    _raises(store, "DELETE FROM events WHERE seq = 1", "append-only")
    _raises(store, "TRUNCATE events", "append-only")
    _raises(store, "UPDATE events SET body = '\\x00' WHERE seq = 1", "append-only")
    _raises(store, "UPDATE events SET id = 'x' WHERE seq = 1", "append-only")
    _raises(store, "UPDATE events SET status = 'invalid' WHERE seq = 1", "once")


def test_only_pending_and_invalid_rows_change_status(make_store: Factory) -> None:
    store = make_store()
    seq = store.append(team_log().events[-1]).seq
    _raises(store, f"UPDATE events SET status = 'pending', reason = 'x' WHERE seq = {seq}", "once")
    store.conn.execute(f"UPDATE events SET status = 'invalid' WHERE seq = {seq}")
    _raises(store, f"UPDATE events SET status = 'invalid', reason = 'x' WHERE seq = {seq}", "once")
    # A new check with newer rules (recheck_invalid) may take it back to pending or valid.
    store.conn.execute(f"UPDATE events SET status = 'pending' WHERE seq = {seq}")
    store.conn.execute(f"UPDATE events SET status = 'valid' WHERE seq = {seq}")
    _raises(store, f"UPDATE events SET status = 'invalid' WHERE seq = {seq}", "once")


def test_teams_live_in_separate_schemas(make_store: Factory) -> None:
    log = team_log()
    one = make_store(fresh_schema())
    other = make_store(fresh_schema())
    one.append(log.events[0])
    assert len(one) == 1 and len(other) == 0


def test_schema_names() -> None:
    assert postgres_schema("tm_example") == "tm_example"
    derived = postgres_schema("Team-1")
    assert derived.startswith("t_") and derived == postgres_schema("Team-1")
    with pytest.raises(ValueError):
        PostgresEventStore("postgresql://unused", 'x"; DROP TABLE events; --')


def test_sqlite_store_still_matches() -> None:
    # The refactor kept SQLite on the same rules: one spot check beside test_store.py.
    store = SQLiteEventStore()
    for event in team_log().events:
        assert store.append(event).status is Status.VALID
