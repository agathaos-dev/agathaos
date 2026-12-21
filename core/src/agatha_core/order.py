"""Canonical order of events (spec section 8) and ancestry queries.

Topological order over `parents`; among concurrent events, by `clock.ms`, then
`clock.c`, then `id`. `CanonicalOrder` maintains the same order incrementally.
"""

from __future__ import annotations

import heapq
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from agatha_core.canonical import FormatError

type SortKey = tuple[int, int, str]


def sort_key(event: Mapping[str, Any]) -> SortKey:
    clock = event["clock"]
    return (clock["ms"], clock["c"], event["id"])


def order(events: Iterable[Mapping[str, Any]]) -> list[str]:
    """Ids in canonical order. Parents outside the given events are ignored."""
    by_id = {e["id"]: e for e in events}
    children: dict[str, list[str]] = {i: [] for i in by_id}
    indegree = dict.fromkeys(by_id, 0)
    for event in by_id.values():
        for parent in event["parents"]:
            if parent in by_id:
                children[parent].append(event["id"])
                indegree[event["id"]] += 1
    ready = [sort_key(by_id[i]) for i, d in indegree.items() if d == 0]
    heapq.heapify(ready)
    out: list[str] = []
    while ready:
        current = heapq.heappop(ready)[2]
        out.append(current)
        for child in children[current]:
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, sort_key(by_id[child]))
    if len(out) != len(by_id):
        raise FormatError("cycle in parents")
    return out


class CanonicalOrder:
    """The canonical order of a growing set of events, updated one event at a time.

    An event is inserted once all its parents are present. It has no children
    yet, so the rest of the order is unchanged: it goes right before the first
    event after its last parent whose sort key is greater, or at the end.
    """

    def __init__(self) -> None:
        self._ids: list[str] = []
        self._keys: list[SortKey] = []
        self._pos: dict[str, int] = {}

    @classmethod
    def from_events(cls, events: Iterable[Mapping[str, Any]]) -> CanonicalOrder:
        by_id = {e["id"]: e for e in events}
        out = cls()
        out._ids = order(by_id.values())
        out._keys = [sort_key(by_id[i]) for i in out._ids]
        out._pos = {i: n for n, i in enumerate(out._ids)}
        return out

    def __len__(self) -> int:
        return len(self._ids)

    def __contains__(self, event_id: object) -> bool:
        return event_id in self._pos

    def ids(self) -> list[str]:
        return list(self._ids)

    def position(self, event_id: str) -> int:
        return self._pos[event_id]

    def insert(self, event: Mapping[str, Any]) -> int:
        """Insert an event whose parents are all present; return its position."""
        event_id = event["id"]
        if event_id in self._pos:
            raise ValueError(f"{event_id} already in order")
        missing = [p for p in event["parents"] if p not in self._pos]
        if missing:
            raise ValueError(f"parents not in order: {missing}")
        key = sort_key(event)
        last_parent = max((self._pos[p] for p in event["parents"]), default=-1)
        at = len(self._ids)
        for j in range(last_parent + 1, len(self._ids)):
            if self._keys[j] > key:
                at = j
                break
        self._ids.insert(at, event_id)
        self._keys.insert(at, key)
        for j in range(at, len(self._ids)):
            self._pos[self._ids[j]] = j
        return at


def history(
    event: Mapping[str, Any], lookup: Callable[[str], Mapping[str, Any] | None]
) -> set[str]:
    """Ids of the event's causal history: every event reachable through `parents`.

    The event itself is not included; parents `lookup` does not know are skipped.
    """
    found: set[str] = set()
    stack = list(event["parents"])
    while stack:
        current = stack.pop()
        if current in found:
            continue
        parent = lookup(current)
        if parent is None:
            continue
        found.add(current)
        stack.extend(parent["parents"])
    return found


def is_ancestor(
    candidate: str,
    event: Mapping[str, Any],
    lookup: Callable[[str], Mapping[str, Any] | None],
) -> bool:
    """True if `candidate` is reachable from `event` through `parents`.

    Walks back from the event's parents, skipping events older (by clock.ms)
    than the candidate: their ancestors are older still (structural step 6).
    """
    target = lookup(candidate)
    if target is None:
        return False
    floor = target["clock"]["ms"]
    stack = list(event["parents"])
    seen: set[str] = set()
    while stack:
        current = stack.pop()
        if current == candidate:
            return True
        if current in seen:
            continue
        seen.add(current)
        found = lookup(current)
        if found is None or found["clock"]["ms"] < floor:
            continue
        stack.extend(found["parents"])
    return False
