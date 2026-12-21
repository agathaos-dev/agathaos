"""One task as the web's Task view shows it (decision 0060).

Core's task document with what core reads about it from the State and the log
(`agatha_core.task_view`): why it is in its state, the events of its timeline
in canonical order, the decisions in its scope, the gate results on it and on
its PRs, and the person event types this node's person may sign on it. Next to
them, lookups that derive nothing: each timeline event's type, actor, time and
data (flagged when invalid by authority, and marked when it carries separable
content), the evidence with who recorded it and what it refers to, the gates
and tasks named, the evaluations behind its gate results and the disputes on it
and on its PRs with who holds each key (`agatha_node.gates`, decision 0088), the
distinct anchors of the timeline, and the unsigned drafts that act on the task.
Next to them too, what an agent reads in `agatha_task_context`
(`agatha_node.task_context`, decision 0121): the task's brief with who wrote
it, the decisions it implements (choice, rule and whether it is in force,
implementation, where its supersession chain ends, and its rationale), the open
questions about it and its dependencies both ways.
Session summaries, the brief and rationale are decrypted by this node for its
person, and only when the caller showed the API token or a web session
(`readable`); other callers get their provenance without the text.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from agatha_core.canonical import canonical_json
from agatha_core.store import LogStore
from agatha_core.task_view import (
    implemented_decisions,
    open_questions,
    task_actions,
    task_basis,
    task_decisions,
    task_dependencies,
    task_events,
    task_gate_results,
)

from agatha_node import drafts, gates, inbox
from agatha_node.content import Content
from agatha_node.task_context import brief_of, rationale_of


def _entry(event: Mapping[str, Any], invalid: Mapping[str, str]) -> dict[str, Any]:
    entry = {
        "id": event["id"],
        "type": event["type"],
        "actor": event["actor"],
        "ms": event["clock"]["ms"],
        "data": event["data"],
    }
    if event["id"] in invalid:
        entry["invalid"] = invalid[event["id"]]
    if "content" in event:  # a brief or a summary: only that there is one
        entry["carries_content"] = True
    return entry


def _anchors(entries: Iterable[Mapping[str, Any]]) -> list[Any]:
    """The anchors and refs of the timeline's events, each once, first seen first."""
    seen: set[str] = set()
    found: list[Any] = []
    for entry in entries:
        for name in ("anchors", "refs"):
            listed = entry["data"].get(name)
            for anchor in listed if isinstance(listed, list) else ():
                key = canonical_json(anchor)
                if key not in seen:
                    seen.add(key)
                    found.append(anchor)
    return found


def view(
    doc: Mapping[str, Any],
    store: LogStore,
    task_id: str,
    person: str,
    waiting: Iterable[drafts.Draft],
    readable: Content | None,
    node: str = "",
) -> dict[str, Any] | None:
    """The view of a task of the State `doc`, for `person`; None if there is none.

    `readable` opens session summaries, the brief and rationale; None leaves their
    text out.
    """
    task = doc["tasks"].get(task_id)
    if task is None:
        return None
    events = store.valid_events()
    by_id = {e["id"]: e for e in events}
    invalid = {i["event"]: i["reason"] for i in doc["invalid_by_authority"]}
    timeline = [_entry(by_id[e], invalid) for e in task_events(doc, events, task_id)]
    basis = task_basis(doc, task_id)
    sessions = {}
    for session_id in task["sessions"]:
        session = dict(doc["sessions"][session_id])
        summary = readable.summary(session) if readable is not None else None
        if summary is not None:
            session["summary"] = summary
        sessions[session_id] = session
    evidence = {}
    for evidence_id in task["evidence"]:
        recorded = by_id[evidence_id]
        evidence[evidence_id] = {
            **doc["evidence"][evidence_id],
            "actor": recorded["actor"],
            "ms": recorded["clock"]["ms"],
            "refs": recorded["data"]["refs"],
        }
    gate_results = task_gate_results(doc, task_id)
    gate_ids = set(gate_results) | {b["gate"] for b in basis if b["code"] == "close_gate"}
    named = {b["task"] for b in basis if b["code"] == "blocked_by"}
    for dependency in doc["dependencies"].values():
        if task_id in (dependency["from"], dependency["to"]):
            named |= {dependency["from"], dependency["to"]}
    named.discard(task_id)
    initiative = doc["initiatives"].get(task["initiative"])
    # The evaluations behind its results and the disputes on its targets (decision 0088).
    found = {r["evaluation"] for results in gate_results.values() for r in results.values()}
    evaluations = {e: gates.evaluation_entry(doc, store, e, invalid) for e in sorted(found)}
    disputes = [
        d
        for g in sorted(gate_results)
        for d in gates.dispute_entries(doc, store, g, gate_results[g])
    ]
    keys = gates.signers(evaluations.values(), disputes)
    keys |= {k for g in gate_ids for k in doc["gates"][g].get("evaluators", ())}
    implements = implemented_decisions(doc, task_id)
    for entry in implements:
        entry["rationale"] = rationale_of(store, readable, entry["id"])
        if "chain_end" in entry:
            entry["chain_end"]["subject"] = doc["decisions"][entry["chain_end"]["id"]]["subject"]
    dependencies = task_dependencies(doc, task_id)
    return {
        "id": task_id,
        "task": task,
        "initiative_title": initiative.get("title") if initiative is not None else None,
        "brief": brief_of(store, readable, task.get("brief"), "task.brief"),
        "implements": implements,
        "open_questions": open_questions(doc, events, task_id),
        "depends_on": dependencies["depends_on"],
        "blocks": dependencies["blocks"],
        "basis": basis,
        "timeline": timeline,
        "sessions": sessions,
        "evidence": evidence,
        "gate_results": gate_results,
        "gates": {g: doc["gates"][g] for g in sorted(gate_ids)},
        "evaluations": evaluations,
        "disputes": disputes,
        "keys": gates.key_entries(doc, keys, node),
        "decisions": [
            {"id": d, **doc["decisions"][d]} for d in task_decisions(doc, events, task_id)
        ],
        "tasks": {
            t: {"title": doc["tasks"][t]["title"], "state": doc["tasks"][t]["state"]}
            for t in sorted(named)
        },
        "anchors": _anchors(timeline),
        "person": person,
        "actions": task_actions(doc, task_id, person),
        "drafts": [
            {"id": d.id, "short": d.short, "type": d.body["type"]}
            for d in waiting
            if d.person == person and inbox.acts_on(d, doc) == ("task", task_id)
        ],
    }
