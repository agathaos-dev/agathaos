"""The events that touch an anchor, as the web's History view shows them (decision 0109).

An event touches an anchor when one of its `anchors` or `refs` holds every field
of the wanted anchor (`{"kind": "file", "repo": R, "path": P}` matches that file
at any commit and line). Each event comes in canonical order with the anchors
that matched and what it belongs to, read from core: the tasks whose timeline
lists it (`agatha_core.task_view.task_events`) and the decisions it is or whose
history lists it. Events invalid by authority are flagged with core's reason.
Nothing here recomputes state (CLAUDE.md, invariant 1).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from agatha_core.task_view import task_events

FIELDS = ("id", "type", "actor", "clock", "data")


def matches(anchor: Any, wanted: Mapping[str, Any]) -> bool:
    return isinstance(anchor, dict) and all(anchor.get(k) == v for k, v in wanted.items())


def anchors_of(event: Mapping[str, Any]) -> list[Any]:
    data = event.get("data") or {}
    found: list[Any] = []
    for name in ("anchors", "refs"):
        value = data.get(name)
        if isinstance(value, list):
            found.extend(value)
    return found


def view(
    doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]], wanted: Mapping[str, Any]
) -> dict[str, Any]:
    """The events of `events` (give them canonical) that touch `wanted`, for the State `doc`."""
    touching = [e for e in events if any(matches(a, wanted) for a in anchors_of(e))]
    tasks_of: dict[str, list[str]] = defaultdict(list)
    for task_id in doc["tasks"]:
        for event_id in task_events(doc, touching, task_id):
            tasks_of[event_id].append(task_id)
    decisions_of: dict[str, list[str]] = defaultdict(list)
    for decision_id, decision in doc["decisions"].items():
        for event_id in (decision_id, *decision["history"]):
            decisions_of[event_id].append(decision_id)
    invalid = {i["event"]: i["reason"] for i in doc["invalid_by_authority"]}
    entries = []
    for event in touching:
        entry = {k: event[k] for k in FIELDS}
        entry["anchors"] = [a for a in anchors_of(event) if matches(a, wanted)]
        entry["tasks"] = sorted(tasks_of.get(event["id"], []))
        entry["decisions"] = sorted(decisions_of.get(event["id"], []))
        if event["id"] in invalid:
            entry["invalid"] = invalid[event["id"]]
        entries.append(entry)
    tasks = {t for e in entries for t in e["tasks"]}
    decisions = {d for e in entries for d in e["decisions"]}
    return {
        "anchor": dict(wanted),
        "events": entries,
        "tasks": {
            t: {"title": doc["tasks"][t]["title"], "state": doc["tasks"][t]["state"]}
            for t in sorted(tasks)
        },
        "decisions": {
            d: {"subject": doc["decisions"][d]["subject"], "state": doc["decisions"][d]["state"]}
            for d in sorted(decisions)
        },
    }
