"""Faster store, projection and tables, same output (docs/decisions/0185).

The digests below are of the State the projection gave on these logs before the
performance work (main d2e3324), so its output is compared byte for byte. If
`biglog` changes, compute them again with that projection, not this one.

Projection version 17 (returns to a decision, decision record 0196) adds
`reverted_by: []` to every decision of these logs and nothing else: the digests are
those of main 244fea9's State with that field and `projection_version` 17 added,
checked equal to this projection's output.

Projection version 18 (lists of proposals, decision e0e7a851) folds the open dependency
proposals of one initiative and one proposer into one `dependency_proposals` inbox
item and changes nothing else: the digests are those of main d6142ca's State with
`projection_version` 18 and those items folded (18 and 10 proposals folded in the
1000-event log, 161 and 78 in the 10000-event one), checked equal to this
projection's output.
"""

import hashlib
import json
import random
import sqlite3
import unicodedata
from collections.abc import Iterator
from typing import Any

import pytest
from agatha_core import canonical
from agatha_core.canonical import FormatError, canonical_json
from agatha_core.order import order
from agatha_core.projection import project
from agatha_core.sqldb import (
    PROJECTION_TABLES,
    PostgresDatabase,
    SQLiteDatabase,
    has_tables,
    read_tables,
    write_tables,
)
from agatha_core.store import LogStore, PostgresEventStore, SQLiteEventStore
from agatha_core.validate import Status
from biglog import big_log
from hypothesis import given, settings
from hypothesis import strategies as st
from pgkit import fresh_schema, postgres_url
from testkit import load_vector

BEFORE = {
    1000: (
        "848770e02bb6dc50b952d59a6613b75ed7a97f1c85c2d2cdff6b1ab50c7adabf",
        "97b5e04c326a8c7298468b43cd34a06337a19597ecf1ca419eeb6b22c5010493",
    ),
    10000: (
        "3b876cf166ef871cdb569155734491781fa69b6465e832a87c56cabdd5975881",
        "8950946f1f5cb651fc16494a88cb5ecfa1eaf4b00513c2d95029f6d53099a669",
    ),
}


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# -- projection ------------------------------------------------------------------


@pytest.mark.parametrize("size", sorted(BEFORE))
def test_projection_is_byte_identical_to_before(size: int) -> None:
    events = big_log(size)
    whole, halfway = BEFORE[size]
    assert digest(project(events).to_json()) == whole
    assert digest(project(events, until=events[len(events) // 2]["id"]).to_json()) == halfway


def test_projection_of_a_shuffled_big_log_is_the_same() -> None:
    events = list(big_log(1000))
    random.Random(3).shuffle(events)
    assert digest(project(events).to_json()) == BEFORE[1000][0]


# -- canonical form ----------------------------------------------------------------

json_values = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(-(2**60), 2**60)
    | st.floats(allow_nan=False)
    | st.text(),
    lambda inner: st.lists(inner, max_size=4) | st.dictionaries(st.text(), inner, max_size=4),
    max_leaves=12,
)


def reference(value: Any) -> str:
    """The canonical form as it was: check every value, then serialize."""
    canonical.check_value(value)
    return canonical._serialize(value)


def outcome(function: Any, value: Any) -> tuple[str, str]:
    try:
        return ("ok", function(value))
    except FormatError as exc:
        return ("error", str(exc))


@settings(max_examples=400, deadline=None)
@given(json_values)
def test_canonical_text_and_errors_are_the_reference(value: Any) -> None:
    assert outcome(canonical_json, value) == outcome(reference, value)


@pytest.mark.parametrize(
    "value",
    [
        {"b": 1, "a": [True, False, "x"]},
        {"é": "é"},  # a key that is NFC, a value that is not
        {"k": "\ud800"},
        {"z": {"\U0001f600": 1, "｡": 2}},  # UTF-16 order differs from code points
        {"n": 2**53},
        {"f": 1.5},
        {"x": None},
        {1: "key"},
        ["\x00\x1f ", 'a"b\\c'],
        (1, 2),
    ],
)
def test_canonical_edge_cases_are_the_reference(value: Any) -> None:
    assert outcome(canonical_json, value) == outcome(reference, value)
    if isinstance(value, dict):
        for key in value:
            if isinstance(key, str):
                assert unicodedata.is_normalized("NFC", key) == (
                    unicodedata.normalize("NFC", key) == key
                )


# -- store -------------------------------------------------------------------------


@pytest.fixture(scope="module")
def pg_url() -> Iterator[str]:
    with postgres_url() as url:
        yield url


def rows_by_sql(store: LogStore, event_id: str) -> Any:
    row = store._fetchone(
        f"SELECT {store._COLUMNS} FROM events WHERE id = ? "
        "ORDER BY status = 'valid' DESC, seq DESC LIMIT 1",
        (event_id,),
    )
    return None if row is None else store._row(row)


def check_index(store: LogStore, events: tuple[dict[str, Any], ...]) -> None:
    referenced = {p for e in events for p in e["parents"]}
    assert store.canonical_ids() == order(events)
    assert store.heads() == sorted(e["id"] for e in events if e["id"] not in referenced)
    for event in events[:: max(1, len(events) // 50)]:
        known = store.get(event["id"])
        assert known == rows_by_sql(store, event["id"])
        assert known is not None and known.event == event
        known.event["data"]["changed"] = True  # a copy: the index keeps its own
        assert store.valid_events()[store.canonical_ids().index(event["id"])] == event


def test_big_log_appended_one_by_one_in_batch_and_reloaded(tmp_path: Any) -> None:
    events = big_log(1000)
    one = SQLiteEventStore(str(tmp_path / "one.sqlite"))
    assert all(one.append(e).status is Status.VALID for e in events)
    check_index(one, events)
    batch = SQLiteEventStore(str(tmp_path / "batch.sqlite"))
    assert all(r.status is Status.VALID for r in batch.append_many(events))
    check_index(batch, events)
    again = SQLiteEventStore(str(tmp_path / "one.sqlite"))
    check_index(again, events)
    assert [r.duplicate for r in again.append_many(events[:5])] == [True] * 5
    assert len(again) == len(events)


def test_children_first_resolve_in_one_pass() -> None:
    events = big_log(300)
    store = SQLiteEventStore()
    results = store.append_many(reversed(events))
    assert results[-1].status is Status.VALID
    assert len(results[-1].resolved) == len(events) - 1
    check_index(store, events)


def test_a_failed_batch_leaves_no_row_and_a_current_index() -> None:
    events = big_log(100)
    store = SQLiteEventStore()
    store.append_many(events[:50])

    def failing() -> Iterator[dict[str, Any]]:
        yield from events[50:60]
        raise RuntimeError("connection lost")

    with pytest.raises(RuntimeError):
        store.append_many(failing())
    assert len(store) == 50
    check_index(store, events[:50])
    assert all(r.status is Status.VALID for r in store.append_many(events[50:]))
    check_index(store, events)


def test_a_row_another_store_added_is_a_duplicate(tmp_path: Any) -> None:
    events = big_log(60)
    path = str(tmp_path / "log.sqlite")
    first, second = SQLiteEventStore(path), SQLiteEventStore(path)
    first.append_many(events[:40])
    second.append_many(events[:30])  # it had not read the rows `first` added
    result = second.append(events[35])
    assert result.duplicate and result.status is Status.VALID
    second.reload()
    check_index(second, events[:40])


def test_postgres_store_append_many_and_get_from_memory(pg_url: str) -> None:
    events = big_log(500)
    schema = fresh_schema()
    store = PostgresEventStore(pg_url, schema)
    try:
        assert all(r.status is Status.VALID for r in store.append_many(events[:400]))
        assert all(store.append(e).status is Status.VALID for e in events[400:])
        check_index(store, events)
        other = PostgresEventStore(pg_url, schema)
        check_index(other, events)
        assert other.append(events[10]).duplicate
        other.close()
    finally:
        store.conn.execute(f"DROP SCHEMA {schema} CASCADE")
        store.close()


# -- projection tables ----------------------------------------------------------------


def stored(db: Any) -> dict[str, list[tuple[Any, ...]]]:
    return {
        "entities": db.query("SELECT kind, id, doc FROM projection_entities ORDER BY kind, id"),
        "meta": db.query(
            "SELECT key, value FROM projection_meta WHERE key != 'projection_writer' ORDER BY key"
        ),
    }


def full_write(state: Any) -> dict[str, list[tuple[Any, ...]]]:
    db = SQLiteDatabase(sqlite3.connect(":memory:"))
    write_tables(db, state)
    return stored(db)


def states(events: tuple[dict[str, Any], ...], cuts: list[int]) -> list[Any]:
    return [project(events[:cut]) for cut in cuts]


def test_diff_writes_give_the_rows_of_a_full_write() -> None:
    events = big_log(400)
    db = SQLiteDatabase(sqlite3.connect(":memory:"))
    for state in states(events, [50, 200, 201, 400, 120]):  # back in time too
        write_tables(db, state)
        assert stored(db) == full_write(state)
        assert read_tables(db).to_json() == state.to_json()
    assert has_tables(db)


def test_writers_of_one_process_share_what_they_wrote(tmp_path: Any) -> None:
    events = big_log(300)
    path = str(tmp_path / "tables.sqlite")
    mine, theirs = (SQLiteDatabase(sqlite3.connect(path)) for _ in range(2))
    first, second, third = states(events, [100, 300, 200])
    write_tables(mine, first)
    write_tables(theirs, second)
    write_tables(mine, third)
    assert stored(mine) == full_write(third)


def test_a_write_by_another_process_makes_every_row_written(tmp_path: Any) -> None:
    events = big_log(300)
    path = str(tmp_path / "tables.sqlite")
    db = SQLiteDatabase(sqlite3.connect(path))
    write_tables(db, project(events[:100]))
    other = sqlite3.connect(path)  # another process: rows and token this one never saw
    with other:
        other.execute("UPDATE projection_entities SET doc = '{}'")
        other.execute("INSERT INTO projection_entities VALUES ('tasks', 'extra', '{}')")
        other.execute(
            "UPDATE projection_meta SET value = '\"theirs\"' WHERE key = 'projection_writer'"
        )
    state = project(events)
    write_tables(db, state)
    assert stored(db) == full_write(state)


def test_rows_changed_by_hand_are_repaired_after_a_read() -> None:
    events = big_log(200)
    db = SQLiteDatabase(sqlite3.connect(":memory:"))
    state = project(events)
    write_tables(db, state)
    db.execute("UPDATE projection_entities SET doc = '{}' WHERE kind = 'tasks'")
    assert read_tables(db).to_json() != state.to_json()
    write_tables(db, state)
    assert read_tables(db).to_json() == state.to_json()


def test_a_rewrite_by_an_earlier_core_drops_the_token(tmp_path: Any) -> None:
    events = big_log(300)
    path = str(tmp_path / "tables.sqlite")
    db = SQLiteDatabase(sqlite3.connect(path))
    write_tables(db, project(events[:100]))
    other = sqlite3.connect(path)  # what an earlier core's write_tables did
    other.executescript(
        "DROP TABLE projection_meta; DROP TABLE projection_entities;"
        "CREATE TABLE projection_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        "CREATE TABLE projection_entities (kind TEXT NOT NULL, id TEXT NOT NULL,"
        " doc TEXT NOT NULL, PRIMARY KEY (kind, id));"
        "INSERT INTO projection_entities VALUES ('tasks', 'stale', '{}');"
    )
    state = project(events)
    write_tables(db, state)
    assert stored(db) == full_write(state)
    assert read_tables(db).to_json() == state.to_json()


def test_tables_of_the_earlier_core_are_taken_over() -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        "CREATE TABLE projection_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        "CREATE TABLE projection_entities (kind TEXT NOT NULL, id TEXT NOT NULL,"
        " doc TEXT NOT NULL, PRIMARY KEY (kind, id));"
        "INSERT INTO projection_entities VALUES ('tasks', 'gone', '{}');"
    )
    db = SQLiteDatabase(conn)
    state = project(big_log(100))
    write_tables(db, state)
    assert stored(db) == full_write(state)
    assert {r[0] for r in db.query("SELECT name FROM sqlite_master")} >= set(PROJECTION_TABLES)


def test_tables_dropped_by_another_process_are_made_again(tmp_path: Any) -> None:
    events = big_log(100)
    path = str(tmp_path / "tables.sqlite")
    db = SQLiteDatabase(sqlite3.connect(path))
    write_tables(db, project(events[:50]))
    other = sqlite3.connect(path)
    other.executescript("DROP TABLE projection_entities;")
    state = project(events)
    write_tables(db, state)
    assert stored(db) == full_write(state)


def test_postgres_diff_writes(pg_url: str) -> None:
    events = big_log(300)
    schema = fresh_schema()
    store = PostgresEventStore(pg_url, schema)
    try:
        db, other = PostgresDatabase(store.conn), PostgresEventStore(pg_url, schema)
        for n, state in enumerate(states(events, [60, 250, 251, 300])):
            write_tables(db if n != 2 else PostgresDatabase(other.conn), state)
            assert stored(db) == full_write(state)
        other.close()
    finally:
        store.conn.execute(f"DROP SCHEMA {schema} CASCADE")
        store.close()


def test_vector_states_round_trip_through_diff_writes() -> None:
    db = SQLiteDatabase(sqlite3.connect(":memory:"))
    for name in ("concurrent_queues", "superseded_decision", "suppression_keeps_state"):
        state = project(load_vector(f"projection/{name}.json")["events"])
        write_tables(db, state)
        assert json.loads(read_tables(db).to_json()) == json.loads(state.to_json())
