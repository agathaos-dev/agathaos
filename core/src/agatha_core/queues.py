"""The queue algorithm `queue/1`, and a queue proposal reproduced from its `basis`.

Spec appendix A, "Queues"; docs/specs/06-web-queues-connectors-report.md (queue
proposal algorithm); decision 0116. For each person, the candidates are the
`open` tasks of initiatives (not cancelled) where the person holds `dev`, and the
person's own `in_progress` tasks, minus the tasks of another person's confirmed
queue; a task with an unmet confirmed dependency is `blocked`, never a candidate.
They are ordered: in-progress first, then by initiative priority (integers
ascending, then labels in code point order), then by the number of open tasks
they unblock (most first), then in the order of their `task.created`.

The projection runs `queue_orders` on the State it computes (`queue_orders` in
the State document). A `queue.proposed` lists in `basis.events` the log the node
saw: projecting the causal history of those events gives the same order again
(`recompute`, `reproduces`). `due` tells a node whose queue to propose now, so it
never proposes the same order twice. Deterministic: nothing here reads a clock,
the environment or the network.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

ALGORITHM = "queue/1"
TEAM = "team"
INACTIVE = ("done", "deployed", "cancelled")


def priority_key(priority: Any) -> tuple[int, int, str]:
    """How initiative priorities order: integers first, ascending, then labels in
    Unicode code point order (spec appendix A, "Queues")."""
    if isinstance(priority, int) and not isinstance(priority, bool):
        return (0, priority, "")
    return (1, 0, str(priority))


def unblocks(
    tasks: Mapping[str, Mapping[str, Any]], dependencies: Mapping[str, Mapping[str, Any]]
) -> dict[str, int]:
    """For each task, the number of tasks not done, deployed or cancelled that reach it
    through confirmed dependencies between such tasks (`from` waits for `to`)."""
    active = {t for t, doc in tasks.items() if doc["state"] not in INACTIVE}
    waiting: dict[str, set[str]] = defaultdict(set)
    for dependency in dependencies.values():
        source, target = dependency["from"], dependency["to"]
        if dependency["state"] == "confirmed" and source in active and target in active:
            waiting[target].add(source)
    counts: dict[str, int] = {}
    for task in active:
        seen: set[str] = set()
        stack = list(waiting.get(task, ()))
        while stack:
            found = stack.pop()
            if found not in seen and found != task:
                seen.add(found)
                stack.extend(waiting.get(found, ()))
        counts[task] = len(seen)
    return counts


def _dev_scopes(roles: Mapping[str, Iterable[str]]) -> set[str]:
    return {scope for scope, held in roles.items() if "dev" in held}


def queue_orders(
    tasks: Mapping[str, Mapping[str, Any]],
    sessions: Mapping[str, Mapping[str, Any]],
    initiatives: Mapping[str, Mapping[str, Any]],
    roles: Mapping[str, Mapping[str, Iterable[str]]],
    queues: Mapping[str, Mapping[str, Any]],
    dependencies: Mapping[str, Mapping[str, Any]],
    created: Sequence[str],
) -> dict[str, list[str]]:
    """The order of `queue/1` for every person with at least one candidate.

    `tasks`, `sessions`, `initiatives`, `roles`, `queues` and `dependencies` are
    the State's collections (a task with its computed `state`, `initiative` and
    `sessions`; a session with its `actor`); `created` lists the task ids in the
    order of their `task.created`.
    """
    position = {task: n for n, task in enumerate(created)}
    counts = unblocks(tasks, dependencies)
    queued: dict[str, set[str]] = defaultdict(set)
    for owner, queue in queues.items():
        for task_id in queue["tasks"]:
            queued[task_id].add(owner)
    out: dict[str, list[str]] = {}
    for person in sorted(roles):
        scopes = _dev_scopes(roles[person])
        if not scopes:
            continue
        keyed = []
        for task_id in created:
            task = tasks[task_id]
            initiative = initiatives[task["initiative"]]
            if initiative["state"] == "cancelled":
                continue
            if TEAM not in scopes and task["initiative"] not in scopes:
                continue
            if queued[task_id] - {person}:
                continue  # in another person's confirmed queue
            if task["state"] == "in_progress":
                if not any(sessions[s]["actor"].get("person") == person for s in task["sessions"]):
                    continue
                started = 0
            elif task["state"] == "open":
                started = 1
            else:
                continue  # blocked, in review, done, deployed or cancelled
            key = (started, priority_key(initiative["priority"]), -counts[task_id])
            keyed.append((key, position[task_id], task_id))
        if keyed:
            out[person] = [task_id for _, _, task_id in sorted(keyed)]
    return out


# -- a proposal and its basis ------------------------------------------------------


def history(
    events: Iterable[Mapping[str, Any]], frontier: Iterable[str]
) -> list[Mapping[str, Any]]:
    """The events in the causal history of `frontier`: those events and their ancestors.

    KeyError when an event of the frontier, or one of their ancestors, is not given.
    """
    by_id = {e["id"]: e for e in events}
    seen: set[str] = set()
    stack = list(frontier)
    while stack:
        event_id = stack.pop()
        if event_id in seen:
            continue
        seen.add(event_id)
        stack.extend(by_id[event_id]["parents"])
    return [by_id[event_id] for event_id in sorted(seen)]


def recompute(events: Iterable[Mapping[str, Any]], proposal: str) -> list[str] | None:
    """The order `queue/1` gives the proposal's person on the causal history of its
    `basis.events`; None when its algorithm is not `queue/1`.

    `events` are the log's valid events. KeyError for an unknown proposal, or a basis
    event (or an ancestor) not among `events`.
    """
    from agatha_core.projection import project  # projection runs `queue_orders`

    events = list(events)
    found = next(e for e in events if e["id"] == proposal and e["type"] == "queue.proposed")
    data = found["data"]
    if data["basis"]["algorithm"] != ALGORITHM:
        return None
    doc = project(history(events, data["basis"]["events"])).doc
    return list(doc["queue_orders"].get(data["person"], []))


def reproduces(events: Iterable[Mapping[str, Any]], proposal: str) -> bool | None:
    """Whether the proposal's `tasks` are the order its `basis` gives again; None when
    its algorithm is unknown (spec appendix A, "Queues")."""
    events = list(events)
    order = recompute(events, proposal)
    if order is None:
        return None
    found = next(e for e in events if e["id"] == proposal)
    return bool(order == found["data"]["tasks"])


def current_proposals(doc: Mapping[str, Any], person: str) -> list[str]:
    """The person's queue proposals no later proposal replaced, sorted by id."""
    return sorted(
        proposal_id
        for proposal_id, proposal in doc["queue_proposals"].items()
        if proposal["person"] == person and "replaced_by" not in proposal
    )


def due(doc: Mapping[str, Any], person: str) -> list[str] | None:
    """The order to propose for `person` now, or None when nothing is due.

    Due when the order `queue/1` gives at the end of the State `doc` is not the
    order of a current proposal of the person (one no later proposal replaced,
    whatever a person did with it), or, without one, when it lists a task. So a
    node never proposes an order it already proposed, and an empty order only
    replaces a proposal that listed tasks.
    """
    order = list(doc["queue_orders"].get(person, []))
    current = [doc["queue_proposals"][p]["tasks"] for p in current_proposals(doc, person)]
    if order in current or (not current and not order):
        return None
    return order
