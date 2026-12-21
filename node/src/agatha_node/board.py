"""The web's Board: the tasks of each initiative with their computed state (decision 0109).

Read from core's State document only: each initiative with its state, and each
of its tasks with its title, state, the pull requests that count and the tasks
it waits for. Initiatives come in the order of their creation in the log, tasks
in the order core lists them under their initiative. Nothing here moves a task
or recomputes a state (CLAUDE.md, invariant 1; spec 06, Board).

The viewer's queue (decision 0116) comes along: the queue proposal open in the
viewer's inbox, which the Board reorders by drag into a `queue.confirmed` draft,
and the viewer's confirmed queue. Reordering a queue never moves a task between
states.

With the viewer, the Board also says what they may create from it (W1), read
from core: `actions` holds `initiative.created` when they may create an
initiative, and each initiative's `actions` holds `task.created` when they may
create a task in it, with the decisions such a task may implement.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from agatha_core.task_view import (
    OPEN_DECISION_STATES,
    initiative_actions,
    initiative_decisions,
    team_actions,
)


def _assignee(doc: Mapping[str, Any], task_id: str, task: Mapping[str, Any]) -> str | None:
    """Who a card names (P15.18): the first person, in the State's order, whose
    confirmed queue holds the task, else the person of its latest session, else
    nobody. Read from the State only; it decides nothing."""
    for person, queue in doc["queues"].items():
        if task_id in queue["tasks"]:
            return str(person)
    for session in reversed(task["sessions"]):
        person = doc["sessions"].get(session, {}).get("actor", {}).get("person")
        if person is not None:
            return str(person)
    return None


def _card(doc: Mapping[str, Any], task_id: str, task: Mapping[str, Any]) -> dict[str, Any]:
    """A task as a card: its title and state, the PRs that count, what it waits for,
    and the short markers of a compact card (P15.18): who it is with, how many
    decisions it implements are still open, and how much evidence it has."""
    person = _assignee(doc, task_id, task)
    return {
        "id": task_id,
        "title": task["title"],
        "state": task["state"],
        "prs": [{k: pr[k] for k in ("repo", "number", "state")} for pr in task["prs"]],
        "blocked_by": list(task.get("blocked_by", [])),
        "assignee": None
        if person is None
        else {"person": person, "name": doc["persons"].get(person, {}).get("name", person)},
        "open_decisions": sum(
            1
            for d in task["implements"]
            if doc["decisions"].get(d, {}).get("state") in OPEN_DECISION_STATES
        ),
        "evidence": len(task["evidence"]),
    }


def _queued(doc: Mapping[str, Any], tasks: Sequence[str]) -> list[dict[str, Any]]:
    return [
        {"id": t, "title": doc["tasks"][t]["title"], "state": doc["tasks"][t]["state"]}
        for t in tasks
        if t in doc["tasks"]
    ]


def queue_view(doc: Mapping[str, Any], person: str) -> dict[str, Any]:
    """The viewer's queue: `proposal`, the latest queue proposal open in the viewer's
    inbox (None without one) with its `tasks` in order, and `confirmed`, the tasks of
    the viewer's confirmed queue."""
    open_ = [
        item["subject"]
        for item in doc["inbox"]
        if item["kind"] == "queue_proposal" and item.get("person") == person
    ]
    proposal = open_[-1] if open_ else None
    confirmed = doc["queues"].get(person)
    return {
        "person": person,
        "proposal": proposal,
        "tasks": _queued(doc, doc["queue_proposals"][proposal]["tasks"]) if proposal else [],
        "confirmed": _queued(doc, confirmed["tasks"]) if confirmed else [],
    }


def _creating(
    doc: Mapping[str, Any], canonical_ids: Sequence[str], initiative_id: str, person: str
) -> dict[str, Any]:
    actions = initiative_actions(doc, initiative_id, person)
    shown: dict[str, Any] = {"actions": actions}
    if "task.created" in actions:
        shown["decisions"] = [
            {
                "id": d,
                "subject": doc["decisions"][d]["subject"],
                "state": doc["decisions"][d]["state"],
            }
            for d in initiative_decisions(doc, canonical_ids, initiative_id)
        ]
    return shown


def view(
    doc: Mapping[str, Any], canonical_ids: Sequence[str], person: str | None = None
) -> dict[str, Any]:
    """The Board of the State `doc`; `canonical_ids` are the log's ids in canonical order.
    With `person` (the node's), the viewer's queue and what they may create too."""
    position = {event_id: n for n, event_id in enumerate(canonical_ids)}
    initiatives = sorted(doc["initiatives"].items(), key=lambda item: position.get(item[0], -1))
    shown: dict[str, Any] = (
        {}
        if person is None
        else {"queue": queue_view(doc, person), "actions": team_actions(doc, person)}
    )
    return shown | {
        "at": doc.get("at"),
        "initiatives": [
            {
                "id": initiative_id,
                "title": initiative["title"],
                "state": initiative["state"],
                "priority": initiative["priority"],
                "repos": list(initiative["repos"]),
                "tasks": [_card(doc, t, doc["tasks"][t]) for t in initiative["tasks"]],
            }
            | ({} if person is None else _creating(doc, canonical_ids, initiative_id, person))
            for initiative_id, initiative in initiatives
        ],
    }
