"""What a person may sign on a task, dependency or queue proposal, read from the State.

The authority rules are those of the projection (spec section 9, "Dependencies",
"Queues" and "Dismissals"; decision 0116): devs of a task proposal's initiative
accept or dismiss it; deciders of a dependency's `from` initiative confirm,
dismiss or withdraw it; the queue's person and team deciders confirm or dismiss
a queue proposal. A dismissal is not final, so a dismissed proposal can still be
accepted or confirmed; a confirmed queue proposal can be confirmed again in
another order. Readers (the node's inbox and CLI, the web through the node) offer
these actions and recompute nothing.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from agatha_core.projection import holders

DISMISS = "proposal.dismissed"

# Dependency state -> the person event types a decider may sign on it.
_DEPENDENCY_ACTIONS = {
    "proposed": ["dependency.confirmed", DISMISS],
    "dismissed": ["dependency.confirmed"],
    "confirmed": ["dependency.withdrawn"],
}
_QUEUE_ACTIONS = {
    "proposed": [DISMISS, "queue.confirmed"],
    "dismissed": ["queue.confirmed"],
    "confirmed": ["queue.confirmed"],
}


def proposal_kind(doc: Mapping[str, Any], proposal: Any) -> str | None:
    """`task_proposal`, `dependency` or `queue_proposal`, or None for anything else."""
    if not isinstance(proposal, str):
        return None
    for kind, collection in (
        ("task_proposal", "task_proposals"),
        ("dependency", "dependencies"),
        ("queue_proposal", "queue_proposals"),
    ):
        if proposal in doc[collection]:
            return kind
    return None


def proposal_actions(doc: Mapping[str, Any], proposal: str, person: str) -> list[str]:
    """What `person` may sign on a proposal of the State `doc`, at the end of the log, in
    sorted order. KeyError for something that is not a task, dependency or queue
    proposal."""
    kind = proposal_kind(doc, proposal)
    roles = doc["roles"]
    if kind == "task_proposal":
        found = doc["task_proposals"][proposal]
        if found["state"] != "proposed" or person not in holders(
            roles, ("dev",), found["initiative"]
        ):
            return []
        return [DISMISS, "task.created"]
    if kind == "dependency":
        found = doc["dependencies"][proposal]
        scope = doc["tasks"][found["from"]]["initiative"]
        if person not in holders(roles, ("decider",), scope):
            return []
        return list(_DEPENDENCY_ACTIONS.get(found["state"], ()))
    if kind == "queue_proposal":
        found = doc["queue_proposals"][proposal]
        if person != found["person"] and person not in holders(roles, ("decider",), "team"):
            return []
        return list(_QUEUE_ACTIONS.get(found["state"], ()))
    raise KeyError(proposal)


# The types that may list their proposals (spec section 6, "Lists of proposals").
LISTS = ("dependency.confirmed", DISMISS)


def list_actions(doc: Mapping[str, Any], proposals: Sequence[str], person: str) -> list[str]:
    """What `person` may sign on every proposal of `proposals` at once, as one event of
    `LISTS` listing them (all or nothing, spec section 9), in sorted order. KeyError for
    an id that is not a task, dependency or queue proposal."""
    common = set(LISTS)
    for proposal in proposals:
        common &= set(proposal_actions(doc, proposal, person))
    return sorted(common)
