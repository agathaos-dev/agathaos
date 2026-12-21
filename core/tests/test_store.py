"""SQLite event store: append-only, pending resolution, causal-history keys, determinism."""

import json
import random
import sqlite3
import threading
from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_encode
from agatha_core.ids import compute_id, event_file_bytes
from agatha_core.order import order
from agatha_core.store import SQLiteEventStore
from agatha_core.validate import Reason, Status, Verdict
from hypothesis import given, settings
from hypothesis import strategies as st
from testkit import log_builder


def team_log() -> Any:
    log = log_builder.LogBuilder()
    log.create_team("p_luis")
    log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
    log.register_node_key("p_luis", "k_luis_mac")
    log.register_node_key("p_luis", "k_ci", node="n_ci")
    initiative = log.emit(
        "initiative.created",
        log.person("p_luis"),
        {"title": "Billing", "repos": ["github.com/org/api"], "priority": 1},
    )
    log.emit(
        "task.proposed",
        log.agent("p_ana"),
        {"initiative": initiative["id"], "title": "Retry payments"},
    )
    log.emit(
        "delivery.observed",
        log.system("n_ci"),
        {"kind": "commit", "repo": "github.com/org/api", "ref": "abc123", "anchors": []},
    )
    return log


def store_with(events: list[dict[str, Any]]) -> SQLiteEventStore:
    store = SQLiteEventStore(now_ms=lambda: 42)
    for event in events:
        store.append(event)
    return store


def test_log_in_order_is_valid_and_canonically_ordered() -> None:
    log = team_log()
    store = store_with(log.events)
    assert [r.status for r in store.rows()] == [Status.VALID] * len(log.events)
    assert store.canonical_ids() == order(log.events)
    assert [e["id"] for e in store.valid_events()] == order(log.events)
    assert store.heads() == log.heads()
    assert len(store) == len(log.events)


def test_received_at_comes_from_the_injected_clock() -> None:
    store = store_with(team_log().events[:1])
    assert next(store.rows()).received_at == 42


def test_duplicate_append_is_a_no_op() -> None:
    log = team_log()
    store = store_with(log.events)
    again = store.append(log.events[3])
    assert again.duplicate and again.status is Status.VALID
    assert len(store) == len(log.events)


def test_file_bytes_are_accepted() -> None:
    log = team_log()
    store = SQLiteEventStore()
    for event in log.events:
        assert store.append(event_file_bytes(event)).status is Status.VALID
    assert store.get(log.events[0]["id"]) is not None


def test_child_before_parent_is_pending_then_resolved() -> None:
    log = team_log()
    store = SQLiteEventStore()
    *head, last = log.events
    first = store.append(last)
    assert first.status is Status.PENDING and first.reason == Reason.PARENTS_MISSING
    results = [store.append(e) for e in head]
    assert results[-1].resolved == (first.seq,)
    stored = store.get(last["id"])
    assert stored is not None and stored.status is Status.VALID
    assert [e["id"] for e in store.valid_events()] == order(log.events)


def test_invalid_events_are_stored_and_listed() -> None:
    log = team_log()
    store = store_with(log.events)
    tampered = json.loads(json.dumps(log.events[-1]))
    tampered["data"]["ref"] = "def456"
    result = store.append(tampered)
    assert result.status is Status.INVALID and result.reason == Reason.ID_MISMATCH
    assert [r.reason for r in store.rows(Status.INVALID)] == [Reason.ID_MISMATCH]
    assert store.append(b"not json").status is Status.INVALID
    assert store.append(b'{"v": 1.5}').status is Status.INVALID
    assert len(list(store.rows(Status.INVALID))) == 3


def forged(event: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(json.dumps(event))
    out["signature"]["value"] = b64url_encode(b"\x00" * 64)
    return out


def test_forged_copy_does_not_block_the_real_event() -> None:
    log = team_log()
    store = store_with(log.events[:-1])
    real = log.events[-1]
    assert store.append(forged(real)).reason == Reason.BAD_SIGNATURE
    assert store.append(real).status is Status.VALID


def test_forged_pending_copy_does_not_block_the_real_event() -> None:
    log = team_log()
    *head, real = log.events
    store = SQLiteEventStore()
    assert store.append(forged(real)).status is Status.PENDING
    assert store.append(real).status is Status.PENDING
    for event in head:
        store.append(event)
    statuses = sorted(r.status for r in store.rows() if r.id == real["id"])
    assert statuses == [Status.INVALID, Status.VALID]


def test_second_signature_of_an_accepted_person_event_is_a_duplicate_id() -> None:
    log = team_log()
    store = store_with(log.events)
    event = log.events[1]
    resigned = dict(
        event,
        signature=log.authenticators["k_luis_passkey"].signature_for(event["id"], "k_luis_passkey"),
    )
    assert resigned != event
    result = store.append(resigned)
    assert result.status is Status.INVALID and result.reason == Reason.DUPLICATE_ID


def test_key_registered_concurrently_is_unknown() -> None:
    log = log_builder.LogBuilder()
    team = log.create_team("p_luis")
    registration = log.register_node_key("p_luis", "k_luis_mac")
    signal = log.emit(
        "signal.raised",
        log.agent("p_luis"),
        {"severity": 1, "reason": "x", "anchors": []},
        parents=[team["id"]],
    )
    for arrival in ([team, registration, signal], [signal, registration, team]):
        store = store_with(arrival)
        stored = store.get(signal["id"])
        assert stored is not None and stored.reason == Reason.UNKNOWN_KEY, arrival
    assert registration["id"] not in signal["parents"]


def test_rows_cannot_be_deleted_or_rewritten() -> None:
    store = store_with(team_log().events)
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.conn.execute("DELETE FROM events WHERE seq = 1")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.conn.execute("UPDATE events SET body = x'00' WHERE seq = 1")
    with pytest.raises(sqlite3.DatabaseError, match="append-only"):
        store.conn.execute("UPDATE events SET id = 'x' WHERE seq = 1")
    with pytest.raises(sqlite3.DatabaseError, match="once"):
        store.conn.execute("UPDATE events SET status = 'invalid' WHERE seq = 1")


def test_only_pending_and_invalid_rows_change_status() -> None:
    log = team_log()
    store = SQLiteEventStore()
    seq = store.append(log.events[-1]).seq

    def update(sql: str) -> None:
        store.conn.execute(sql, (seq,))

    with pytest.raises(sqlite3.DatabaseError, match="once"):
        update("UPDATE events SET status = 'pending', reason = 'x' WHERE seq = ?")
    update("UPDATE events SET status = 'invalid' WHERE seq = ?")
    with pytest.raises(sqlite3.DatabaseError, match="once"):
        update("UPDATE events SET status = 'invalid', reason = 'x' WHERE seq = ?")
    # A new check with newer rules (recheck_invalid) may take it back to pending or valid.
    update("UPDATE events SET status = 'pending' WHERE seq = ?")
    update("UPDATE events SET status = 'valid' WHERE seq = ?")
    with pytest.raises(sqlite3.DatabaseError, match="once"):
        update("UPDATE events SET status = 'invalid' WHERE seq = ?")


def test_an_existing_database_gets_the_new_status_rule(tmp_path: Path) -> None:
    path = str(tmp_path / "node.db")
    SQLiteEventStore(path).close()
    old = sqlite3.connect(path)
    old.executescript(
        "DROP TRIGGER events_status_moves;"
        " CREATE TRIGGER events_status_once BEFORE UPDATE OF status, reason, detail ON events"
        " WHEN OLD.status != 'pending' OR NEW.status NOT IN ('valid', 'invalid')"
        " BEGIN SELECT RAISE(ABORT, 'only pending events change status, once'); END;"
    )
    old.close()
    store = SQLiteEventStore(path)
    seq = store.append(team_log().events[-1]).seq
    store.conn.execute("UPDATE events SET status = 'invalid' WHERE seq = ?", (seq,))
    store.conn.execute("UPDATE events SET status = 'pending' WHERE seq = ?", (seq,))
    rows = store.conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    triggers = {name for (name,) in rows}
    assert "events_status_once" not in triggers and "events_status_moves" in triggers


def test_processes_opening_one_database_at_once_all_succeed(tmp_path: Path) -> None:
    path = str(tmp_path / "node.db")
    SQLiteEventStore(path).close()
    failures: list[BaseException] = []
    start = threading.Barrier(8)

    def open_store() -> None:
        start.wait()
        try:
            for _ in range(20):
                SQLiteEventStore(path).close()
        except BaseException as exc:  # noqa: BLE001 - collected for the assertion
            failures.append(exc)

    threads = [threading.Thread(target=open_store) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failures == []


def rejected_by_older_rules(
    store: SQLiteEventStore, events: list[dict[str, Any]], old: str
) -> None:
    """Append `events` as a node whose rules rejected the event `old` would have."""
    current = store._check
    store._check = lambda event: (  # type: ignore[method-assign]
        Verdict(Status.INVALID, Reason.DATA_FIELD_MISSING, "data missing x")
        if event.get("id") == old
        else current(event)
    )
    try:
        for event in events:
            store.append(event)
    finally:
        del store._check


def test_recheck_accepts_what_older_rules_rejected_and_what_waited_on_it(tmp_path: Path) -> None:
    log = team_log()
    task = log.events[-2]
    child = log.emit(
        "signal.raised",
        log.agent("p_ana"),
        {"severity": 1, "reason": "x", "anchors": []},
        parents=[task["id"]],
    )
    path = str(tmp_path / "node.db")
    store = SQLiteEventStore(path)
    rejected_by_older_rules(store, log.events, task["id"])
    rejected = store.get(task["id"])
    assert rejected is not None and rejected.reason == Reason.DATA_FIELD_MISSING
    waiting = store.get(child["id"])
    assert waiting is not None and waiting.status is Status.PENDING
    stuck = sorted(r.seq for r in store.rows() if r.status is not Status.VALID)

    changed = store.recheck_invalid()

    assert sorted(changed) == stuck and {rejected.seq, waiting.seq} <= set(stuck)
    assert [e["id"] for e in store.valid_events()] == order(log.events)
    assert store.recheck_invalid() == []
    store.close()
    reopened = SQLiteEventStore(path)
    assert [e["id"] for e in reopened.valid_events()] == order(log.events)


def test_recheck_waits_for_parents_rejected_after_it(tmp_path: Path) -> None:
    log = team_log()
    task = log.events[-2]
    child = log.emit(
        "signal.raised",
        log.agent("p_ana"),
        {"severity": 1, "reason": "x", "anchors": []},
        parents=[task["id"]],
    )
    store = SQLiteEventStore()
    *head, _ = log.events
    rejected_by_older_rules(store, [e for e in head if e is not task], task["id"])
    rejected_by_older_rules(store, [child], child["id"])
    rejected_by_older_rules(store, [task], task["id"])

    store.recheck_invalid()

    assert all(r.status is Status.VALID for r in store.rows())
    assert [e["id"] for e in store.valid_events()] == order(log.events)


def test_recheck_keeps_what_the_current_rules_still_reject() -> None:
    log = team_log()
    store = store_with(log.events)
    tampered = json.loads(json.dumps(log.events[-1]))
    tampered["data"]["ref"] = "def456"
    store.append(tampered)
    store.append(forged(log.events[-1]))
    event = log.events[1]
    store.append(
        dict(
            event,
            signature=log.authenticators["k_luis_passkey"].signature_for(
                event["id"], "k_luis_passkey"
            ),
        )
    )
    before = [(r.seq, r.reason, r.detail) for r in store.rows(Status.INVALID)]

    assert store.recheck_invalid() == []
    assert [(r.seq, r.reason, r.detail) for r in store.rows(Status.INVALID)] == before


def test_reopen_keeps_state_and_pending_index(tmp_path: Path) -> None:
    log = team_log()
    path = str(tmp_path / "node.db")
    store = SQLiteEventStore(path)
    *head, last = log.events
    store.append(last)
    for event in head[:-1]:
        store.append(event)
    store.close()
    reopened = SQLiteEventStore(path)
    assert reopened.append(head[-1]).resolved != ()
    assert [e["id"] for e in reopened.valid_events()] == order(log.events)
    reopened.close()


def statuses(events: list[dict[str, Any]]) -> dict[str, tuple[str, str]]:
    store = store_with(events)
    return {
        compute_id(r.event) + str(r.event.get("signature")): (r.status.value, r.reason)
        for r in store.rows()
        if r.event is not None
    }


def mixed_log() -> list[dict[str, Any]]:
    """Valid events, a forged signature, a clock before its parent and an orphan."""
    log = team_log()
    signal = log.emit(
        "signal.raised", log.agent("p_ana"), {"severity": 2, "reason": "flaky", "anchors": []}
    )
    early_body = {
        "format": "agatha/v0",
        "team": log.team,
        "type": "evidence.recorded",
        "actor": log.agent("p_ana"),
        "clock": {"ms": signal["clock"]["ms"] - 1, "c": 0, "node": "n_ana_mac"},
        "parents": [signal["id"]],
        "data": {"kind": "tests", "result": "passed", "refs": []},
    }
    early = log_builder.ref.sign_ed25519(early_body, log.node_keys["k_ana_mac"], "k_ana_mac")
    orphan_body = dict(early_body, parents=[early["id"]], clock=dict(signal["clock"]))
    orphan = log_builder.ref.sign_ed25519(orphan_body, log.node_keys["k_ana_mac"], "k_ana_mac")
    return [*log.events, forged(signal), early, orphan]


MIXED = mixed_log()
EXPECTED_STATUSES = statuses(MIXED)


def test_mixed_log_has_every_status() -> None:
    assert sorted(set(EXPECTED_STATUSES.values())) == [
        ("invalid", Reason.BAD_SIGNATURE),
        ("invalid", Reason.CLOCK_BEFORE_PARENT),
        ("pending", Reason.PARENTS_MISSING),
        ("valid", ""),
    ]


@settings(max_examples=40, deadline=None)
@given(st.randoms(use_true_random=False))
def test_statuses_do_not_depend_on_arrival_order(rng: random.Random) -> None:
    events = list(MIXED)
    rng.shuffle(events)
    assert statuses(events) == EXPECTED_STATUSES


def test_an_added_origin_counts_for_events_that_have_it_in_their_history(tmp_path: Path) -> None:
    app = "https://app.agatha.example"
    log = log_builder.LogBuilder()
    team = log.create_team("p_luis")
    added = log.add_origin("p_luis", app)
    concurrent = log.register_presence_key(
        "p_luis",
        "p_luis",
        "k_luis_early",
        origin=app,
        parents=[team["id"]],
        signature_options={"origin": app},
    )
    app_key = log.register_presence_key(
        "p_luis", "p_luis", "k_luis_app", origin=app, parents=[added["id"]]
    )
    at_app = log.emit(
        "person.added",
        log.person("p_luis"),
        {"person": "p_ana", "name": "Ana"},
        key="k_luis_app",
        parents=[app_key["id"]],
    )
    path = str(tmp_path / "node.db")
    store = SQLiteEventStore(path)
    for event in reversed(log.events):
        store.append(event)
    invalid = {r.event["id"]: r.reason for r in store.rows(Status.INVALID) if r.event}
    assert invalid == {concurrent["id"]: Reason.WEBAUTHN_ORIGIN.value}
    store.close()
    reopened = SQLiteEventStore(path)
    assert at_app["id"] in {e["id"] for e in reopened.valid_events()}
    late = log.emit(
        "signal.raised",
        log.person("p_luis"),
        {"severity": 1, "reason": "x", "anchors": []},
        key="k_luis_app",
        parents=[at_app["id"]],
    )
    assert reopened.append(late).status is Status.VALID
    reopened.close()


def test_catch_up_reads_only_the_rows_another_store_added(tmp_path: Path) -> None:
    # Two stores on one database, as a server's request and its sync loop
    # (docs/decisions/0182): the second catches up with what the first appended.
    log = team_log()
    path = str(tmp_path / "events.db")
    writer, reader = SQLiteEventStore(path), SQLiteEventStore(path)
    known = reader.stamp()
    assert reader.catch_up(known) == known  # nothing new: one query, no reload
    for event in log.events:
        writer.append(event)
    reads: list[str] = []
    reader.conn.set_trace_callback(reads.append)
    known = reader.catch_up(known)
    reader.conn.set_trace_callback(None)
    assert known == writer.stamp()
    assert reader.canonical_ids() == writer.canonical_ids()
    assert reader.heads() == writer.heads()
    # Just the added rows, not every row by status as a reload reads them.
    assert not any("WHERE status" in sql for sql in reads)


def test_catch_up_reads_every_row_again_when_a_status_changed(tmp_path: Path) -> None:
    log = team_log()
    path = str(tmp_path / "events.db")
    writer, reader = SQLiteEventStore(path), SQLiteEventStore(path)
    first, *rest = log.events
    writer.append(first)
    *middle, last = rest
    writer.append(last)  # pending: its parents are missing
    known = reader.catch_up(reader.stamp())
    for event in middle:  # its parents arrive: the pending row turns valid
        writer.append(event)
    assert [r.status for r in writer.rows()] == [Status.VALID] * len(log.events)
    reader.catch_up(known)
    assert reader.canonical_ids() == writer.canonical_ids() == order(log.events)
    # The reader validates the next event against what it caught up with.
    nxt = log.emit(
        "signal.raised", log.person("p_luis"), {"severity": 1, "reason": "next", "anchors": []}
    )
    assert reader.append(nxt).status is Status.VALID


def test_catch_up_skips_the_events_the_store_appended_itself(tmp_path: Path) -> None:
    log = team_log()
    store = SQLiteEventStore(str(tmp_path / "events.db"))
    known = store.stamp()
    for event in log.events:
        store.append(event)
    assert store.catch_up(known) == store.stamp()
    assert store.canonical_ids() == order(log.events)
