"""Canonical order: vectors, incremental insertion and ancestry."""

import hashlib
import random
from typing import Any

import pytest
from agatha_core.canonical import FormatError
from agatha_core.order import CanonicalOrder, history, is_ancestor, order
from hypothesis import given, settings
from hypothesis import strategies as st
from testkit import load_vector

ORDERING = load_vector("ordering.json")
BY_ID = {e["id"]: e for e in ORDERING["events"]}


def test_ordering_vector_through_core() -> None:
    for input_order in ORDERING["input_orders"]:
        assert order([BY_ID[i] for i in input_order]) == ORDERING["expected_order"]


def fake(event_id: str, parents: list[str], ms: int, c: int = 0) -> dict[str, Any]:
    return {"id": event_id, "parents": sorted(parents), "clock": {"ms": ms, "c": c, "node": "n"}}


def seed_of(rng: random.Random) -> int:
    return rng.getrandbits(32)


def random_dag(rng: random.Random, size: int) -> list[dict[str, Any]]:
    """Events with random parents among earlier events; clocks follow the HLC rules loosely."""
    events: list[dict[str, Any]] = []
    for n in range(size):
        k = rng.randint(0, min(3, len(events)))
        parents = rng.sample(events, k)
        ms = max([p["clock"]["ms"] for p in parents], default=0) + rng.choice([0, 0, 1, 5])
        event_id = "sha256:" + hashlib.sha256(f"{seed_of(rng)}:{n}".encode()).hexdigest()
        events.append(fake(event_id, [p["id"] for p in parents], ms, n % 3))
    return events


def insert_in_arrival_order(events: list[dict[str, Any]], arrival: list[int]) -> list[str]:
    """Feed events in arrival order, holding each until its parents are present."""
    out = CanonicalOrder()
    held: list[dict[str, Any]] = []
    for index in arrival:
        held.append(events[index])
        progressed = True
        while progressed:
            progressed = False
            for event in list(held):
                if all(p in out for p in event["parents"]):
                    out.insert(event)
                    held.remove(event)
                    progressed = True
    assert not held
    return out.ids()


@settings(max_examples=200, deadline=None)
@given(seed=st.integers(0, 2**32), size=st.integers(1, 30), data=st.data())
def test_incremental_equals_full_for_any_arrival(seed: int, size: int, data: st.DataObject) -> None:
    events = random_dag(random.Random(seed), size)
    arrival = data.draw(st.permutations(range(size)))
    assert insert_in_arrival_order(events, arrival) == order(events)


def test_insert_vector_events_in_each_input_order() -> None:
    events = ORDERING["events"]
    index = {e["id"]: n for n, e in enumerate(events)}
    for input_order in ORDERING["input_orders"]:
        arrival = [index[i] for i in input_order]
        assert insert_in_arrival_order(events, arrival) == ORDERING["expected_order"]


def test_insert_requires_parents_and_rejects_duplicates() -> None:
    out = CanonicalOrder()
    root = fake("a", [], 1)
    with pytest.raises(ValueError):
        out.insert(fake("b", ["a"], 2))
    assert out.insert(root) == 0
    with pytest.raises(ValueError):
        out.insert(root)
    assert "a" in out and len(out) == 1 and out.position("a") == 0


def test_concurrent_event_with_smaller_key_goes_first() -> None:
    root = fake("r", [], 1)
    late = fake("z", ["r"], 9)
    early = fake("y", ["r"], 3)
    out = CanonicalOrder.from_events([root, late])
    assert out.insert(early) == 1
    assert out.ids() == ["r", "y", "z"] == order([root, late, early])


def test_cycle_is_rejected() -> None:
    with pytest.raises(FormatError):
        order([fake("a", ["b"], 1), fake("b", ["a"], 1)])


def test_is_ancestor() -> None:
    by_id = {e["id"]: e for e in ORDERING["events"]}
    root, a, b, c, d = (by_id[e["id"]] for e in ORDERING["events"])
    assert is_ancestor(root["id"], c, by_id.get)
    assert is_ancestor(a["id"], c, by_id.get)
    assert not is_ancestor(a["id"], d, by_id.get)
    assert not is_ancestor(c["id"], root, by_id.get)
    assert not is_ancestor("sha256:" + "f" * 64, c, by_id.get)


def test_history_is_every_ancestor_of_an_event() -> None:
    root = ORDERING["events"][0]
    assert history(root, BY_ID.get) == set()
    for event in ORDERING["events"]:
        found = history(event, BY_ID.get)
        assert event["id"] not in found
        assert found == {i for i in BY_ID if is_ancestor(i, event, BY_ID.get)}


def test_history_skips_unknown_parents() -> None:
    lone = fake("x", ["missing"], 1)
    assert history(lone, {"x": lone}.get) == set()
