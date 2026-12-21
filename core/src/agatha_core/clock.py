"""Hybrid logical clock (spec section 8)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TypedDict


class Clock(TypedDict):
    ms: int
    c: int
    node: str


def next_clock(wall_ms: int, parent_clocks: Sequence[Mapping[str, int | str]], node: str) -> Clock:
    """Clock for a new event, given the local wall time and the parents' clocks.

    The caller supplies wall time; this function never reads it.
    """
    parents = [(int(p["ms"]), int(p["c"])) for p in parent_clocks]
    max_parent = max((ms for ms, _ in parents), default=0)
    ms = max(wall_ms, max_parent)
    if parents and ms == max_parent:
        c = max(c for pms, c in parents if pms == max_parent) + 1
    else:
        c = 0
    return {"ms": ms, "c": c, "node": node}
