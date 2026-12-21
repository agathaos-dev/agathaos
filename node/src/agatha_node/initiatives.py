"""One initiative as the web's initiative page shows it (decision 0121).

Core's initiative document (title, state, priority, repositories) with what the
page lists next to it, read from the State and the log without deriving
anything: its brief with who wrote it and when (`agatha_node.task_context`),
decrypted by this node only for a caller with the API token or a web session
(`readable`); its tasks with their titles and computed states, in core's order;
the person event types this node's person may sign on it
(`agatha_core.task_view.initiative_actions`), with the decisions a new task of
it may implement when they may create one (W1); and the unsigned drafts that act
on it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from agatha_core.store import LogStore
from agatha_core.task_view import initiative_actions, initiative_decisions

from agatha_node import drafts, inbox
from agatha_node.content import Content
from agatha_node.task_context import brief_of

FIELDS = ("title", "state", "priority", "repos")


def view(
    doc: Mapping[str, Any],
    store: LogStore,
    initiative_id: str,
    person: str,
    waiting: Iterable[drafts.Draft],
    readable: Content | None,
) -> dict[str, Any] | None:
    """The view of an initiative of the State `doc`, for `person`; None if there is
    none. `readable` opens its brief; None leaves the text out."""
    initiative = doc["initiatives"].get(initiative_id)
    if initiative is None:
        return None
    tasks = doc["tasks"]
    actions = initiative_actions(doc, initiative_id, person)
    decisions = (
        initiative_decisions(doc, store.canonical_ids(), initiative_id)
        if "task.created" in actions
        else []
    )
    return {
        "id": initiative_id,
        "initiative": {k: initiative[k] for k in FIELDS},
        "brief": brief_of(store, readable, initiative.get("brief"), "initiative.brief"),
        "tasks": [
            {"id": t, "title": tasks[t]["title"], "state": tasks[t]["state"]}
            for t in initiative.get("tasks", [])
        ],
        "person": person,
        "actions": actions,
        "decisions": [
            {
                "id": d,
                "subject": doc["decisions"][d]["subject"],
                "state": doc["decisions"][d]["state"],
            }
            for d in decisions
        ],
        "drafts": [
            {"id": d.id, "short": d.short, "type": d.body["type"]}
            for d in waiting
            if d.person == person and inbox.acts_on(d, doc) == ("initiative", initiative_id)
        ],
    }
