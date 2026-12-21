"""What the web's Task view and an agent's task context show about a task.

Pure reads of the State computed by `agatha_core.projection` and of the events
in canonical order (decisions 0060, 0108 and 0121): why the task is in its state
(the conditions of docs/specs/01-core.md, "Task", that hold), the events of its
timeline, the decisions in its scope, the decisions it implements and the open
questions about it, its attempts and dependencies, the gate results on it and on
its PRs, and what a person may sign on it or on its initiative. Nothing here
changes or recomputes the State (CLAUDE.md, invariant 1); readers show these
next to the task document, so the browser and the agent derive nothing.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from agatha_core.catalog import CATALOG
from agatha_core.models import listed_proposals
from agatha_core.projection import (
    PR_KINDS,
    TEAM,
    chosen_alternative,
    decision_chain,
    holders,
    replaced,
    target_key,
)

CANCEL = "task.cancelled"
UPDATE = "task.updated"
UPDATE_INITIATIVE = "initiative.updated"
CREATE_TASK = "task.created"
CREATE_INITIATIVE = "initiative.created"
# The web offers no cancellation of a finished task, though authority allows it:
# it would hide a done or deployed state (docs/spec-questions/0012).
FINISHED = ("done", "deployed", "cancelled")


def task_basis(doc: Mapping[str, Any], task_id: str) -> list[dict[str, Any]]:
    """Why a task of the State `doc` is in its state: the conditions that hold.

    `{code, ...}` entries, by state:

    - `cancelled`: `cancelled` with the `event` that cancelled it;
    - `blocked`: `blocked_by` per confirmed dependency on a task not done, with
      that `task` and its `state`;
    - `open`: `no_session`; `in_progress`: `no_pr` with the number of `sessions`;
    - with PRs that count (`in_review`, `done`, `deployed`): `pr_open` or
      `pr_merged` per PR (`repo`, `number`), then `close_gate` per close gate
      not replaced (those the projection counts) with its `result` on the task
      (null before an evaluation), or `no_close_gate`; and `deployed` last for a
      deployed task.

    KeyError for an unknown task.
    """
    task = doc["tasks"][task_id]
    state = task["state"]
    if state == "cancelled":
        return [{"code": "cancelled", "event": task["cancelled_by"]}]
    if state == "blocked":
        return [
            {"code": "blocked_by", "task": blocker, "state": doc["tasks"][blocker]["state"]}
            for blocker in task["blocked_by"]
        ]
    if not task["prs"]:
        if task["sessions"]:
            return [{"code": "no_pr", "sessions": len(task["sessions"])}]
        return [{"code": "no_session"}]
    basis: list[dict[str, Any]] = [
        {
            "code": "pr_merged" if pr["state"] == "merged" else "pr_open",
            "repo": pr["repo"],
            "number": pr["number"],
        }
        for pr in task["prs"]
    ]
    close_gates = sorted(
        g for g, gate in doc["gates"].items() if gate["point"] == "close" and not replaced(gate)
    )
    for gate in close_gates:
        result = doc["gate_results"].get(gate, {}).get(task_id)
        basis.append(
            {"code": "close_gate", "gate": gate, "result": result["result"] if result else None}
        )
    if not close_gates:
        basis.append({"code": "no_close_gate"})
    if state == "deployed":
        basis.append({"code": "deployed"})
    return basis


def _pr_targets(task: Mapping[str, Any]) -> set[str]:
    return {target_key({"repo": pr["repo"], "number": pr["number"]}) for pr in task["prs"]}


def task_events(
    doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]], task_id: str
) -> list[str]:
    """Ids of the events about a task, in the order of `events` (give them canonical).

    The task's creation and the proposal it accepted; events naming the task
    (`task`), one of its sessions (`session`, `sessions`) or one of its
    dependencies; its evidence (`tasks.<id>.evidence`, so commit evidence of its
    PRs too); the deliveries of its PRs and the deployments of their merge
    commits; and gate evaluations of the task or of its PRs. Events invalid by
    authority stay: readers flag them with `invalid_by_authority`.

    KeyError for an unknown task.
    """
    task = doc["tasks"][task_id]
    sessions = set(task["sessions"])
    evidence = set(task["evidence"])
    prs = {(pr["repo"], pr["number"]) for pr in task["prs"]}
    merges = {(pr["repo"], pr["merge_commit"]) for pr in task["prs"] if "merge_commit" in pr}
    targets = {task_id} | _pr_targets(task)
    proposals = {p for p, v in doc["task_proposals"].items() if v.get("task") == task_id}
    dependencies = {d for d, v in doc["dependencies"].items() if task_id in (v["from"], v["to"])}
    own = {task_id} | proposals | evidence | dependencies

    def about(event: Mapping[str, Any]) -> bool:
        data = event["data"]
        type_ = event["type"]
        session = data.get("session")  # extra fields of other types may hold anything
        if event["id"] in own or data.get("task") == task_id:
            return True
        if isinstance(session, str) and session in sessions:
            return True
        if type_ == "delivery.observed":
            if sessions & set(data.get("sessions", ())):
                return True
            if data["kind"] in PR_KINDS:
                return (data["repo"], data["ref"]) in prs
            if data["kind"] == "deployment":
                return any(
                    a.get("kind") == "commit" and (a.get("repo"), a.get("sha")) in merges
                    for a in data["anchors"]
                    if isinstance(a, Mapping)
                )
        if type_ == "dependency.confirmed":  # one dependency, or a list of them
            return any(p in dependencies for p in listed_proposals(data) if isinstance(p, str))
        if type_ == "dependency.withdrawn":
            return data["dependency"] in dependencies
        if type_ == "gate.evaluated":
            return target_key(data["target"]) in targets
        return False

    return [str(e["id"]) for e in events if about(e)]


def task_decisions(
    doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]], task_id: str
) -> list[str]:
    """Decisions in a task's scope (the team's and its initiative's), not rejected.

    In the order of their proposals in `events`. KeyError for an unknown task.
    """
    initiative = doc["tasks"][task_id]["initiative"]
    return initiative_decisions(doc, (str(e["id"]) for e in events), initiative)


def initiative_decisions(
    doc: Mapping[str, Any], ids: Iterable[str], initiative_id: str
) -> list[str]:
    """Decisions in an initiative's scope (the team's and its own), not rejected: those a
    task of it may name in `implements` from the web. In the order of `ids`, the log's
    event ids in canonical order or its events' ids."""
    scopes = {TEAM, initiative_id}
    decisions = doc["decisions"]
    return [
        i
        for i in ids
        if i in decisions
        and decisions[i]["scope"] in scopes
        and decisions[i]["state"] != "rejected"
    ]


OPEN_DECISION_STATES = ("proposed", "conflicted")


def implemented_decisions(doc: Mapping[str, Any], task_id: str) -> list[dict[str, Any]]:
    """The decisions a task implements (`tasks.<id>.implements`), in that order.

    Each: `id`, `subject`, `scope`, `state`, `alternatives`, `recommended`; once
    signed, `choice` and `chosen` (the alternative it names); `rule` and
    `in_force` when the decision carries a rule version (`rules.<id>`);
    `implementation`; `superseded_by` or `pending_by`; and `chain_end`, the last
    decision of its supersession chain with its `state`, when that is another
    decision (`decision_chain`). KeyError for an unknown task.
    """
    decisions = doc["decisions"]
    found = []
    for decision_id in doc["tasks"][task_id]["implements"]:
        decision = decisions[decision_id]
        entry: dict[str, Any] = {"id": decision_id}
        for key in ("subject", "scope", "state", "alternatives", "recommended"):
            entry[key] = decision[key]
        if "choice" in decision:
            entry["choice"] = decision["choice"]
            entry["chosen"] = chosen_alternative(decision["alternatives"], decision["choice"])
        rule = doc["rules"].get(decision_id)
        if rule is not None:
            if "rule" in rule:
                entry["rule"] = rule["rule"]
            entry["in_force"] = rule["in_force"]
        for key in ("implementation", "superseded_by", "pending_by"):
            if key in decision:
                entry[key] = decision[key]
        end = decision_chain(doc, decision_id)[-1]
        if end != decision_id:
            entry["chain_end"] = {"id": end, "state": decisions[end]["state"]}
        found.append(entry)
    return found


def open_questions(
    doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]], task_id: str
) -> list[dict[str, Any]]:
    """Decisions still open (`proposed` or `conflicted`) about a task, in the order of
    their proposals in `events`: those it implements, those with a `task` anchor on
    it, and those scoped to its initiative. Each: `id`, `subject`, `scope`, `state`
    and `why`, the reasons that hold among `implements`, `anchor` and `initiative`.
    KeyError for an unknown task.
    """
    task = doc["tasks"][task_id]
    decisions = doc["decisions"]
    implements = set(task["implements"])
    found = []
    for event in events:
        decision = decisions.get(event["id"])
        if event["type"] != "decision.proposed" or decision is None:
            continue
        if decision["state"] not in OPEN_DECISION_STATES:
            continue
        anchors = event["data"].get("anchors", [])
        why = []
        if event["id"] in implements:
            why.append("implements")
        if any(
            isinstance(a, Mapping) and a.get("kind") == "task" and a.get("task") == task_id
            for a in anchors
        ):
            why.append("anchor")
        if decision["scope"] == task["initiative"]:
            why.append("initiative")
        if why:
            found.append(
                {
                    "id": event["id"],
                    "subject": decision["subject"],
                    "scope": decision["scope"],
                    "state": decision["state"],
                    "why": why,
                }
            )
    return found


def task_attempts(
    doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]], task_id: str
) -> list[dict[str, Any]]:
    """Attempts recorded in a task's sessions, in the order of `events`: `id`,
    `session`, `result`, `note` (when given), `anchors` and `ms` (its clock). Events
    invalid by authority are left out. KeyError for an unknown task."""
    sessions = set(doc["tasks"][task_id]["sessions"])
    invalid = {i["event"] for i in doc["invalid_by_authority"]}
    found = []
    for event in events:
        data = event["data"]
        if event["type"] != "attempt.recorded" or event["id"] in invalid:
            continue
        if data.get("session") not in sessions:
            continue
        entry: dict[str, Any] = {"id": event["id"], "session": data["session"]}
        entry["result"] = data["result"]
        if "note" in data:
            entry["note"] = data["note"]
        entry["anchors"] = data.get("anchors", [])
        entry["ms"] = event["clock"]["ms"]
        found.append(entry)
    return found


def task_dependencies(doc: Mapping[str, Any], task_id: str) -> dict[str, list[dict[str, Any]]]:
    """A task's dependencies not withdrawn, sorted by id: `depends_on` (it depends on
    the other task) and `blocks` (the other depends on it). Each: the `dependency`,
    its `state` and `origin`, and the other `task` with its `title` and `state`.
    KeyError for an unknown task."""
    tasks = doc["tasks"]
    if task_id not in tasks:
        raise KeyError(task_id)
    out: dict[str, list[dict[str, Any]]] = {"depends_on": [], "blocks": []}
    for dependency_id, dependency in sorted(doc["dependencies"].items()):
        if dependency["state"] == "withdrawn":
            continue
        for side, mine, other in (("depends_on", "from", "to"), ("blocks", "to", "from")):
            if dependency[mine] != task_id:
                continue
            found = tasks[dependency[other]]
            out[side].append(
                {
                    "dependency": dependency_id,
                    "state": dependency["state"],
                    "origin": dependency["origin"],
                    "task": dependency[other],
                    "title": found.get("title"),
                    "task_state": found["state"],
                }
            )
    return out


def task_gate_results(doc: Mapping[str, Any], task_id: str) -> dict[str, dict[str, Any]]:
    """`gate_results` of the task and of its PRs that count: gate -> target key -> result."""
    targets = {task_id} | _pr_targets(doc["tasks"][task_id])
    found: dict[str, dict[str, Any]] = {}
    for gate, results in sorted(doc["gate_results"].items()):
        mine = {t: r for t, r in sorted(results.items()) if t in targets}
        if mine:
            found[gate] = mine
    return found


def task_actions(doc: Mapping[str, Any], task_id: str, person: str) -> list[str]:
    """What `person` may sign on a task of the State `doc` from the Task view.

    `task.updated` (its title, the decisions it implements, its brief) and, for a
    task not finished, `task.cancelled`, each when `person` holds one of the type's
    catalog roles in the team or the task's initiative (decision 0121). No control
    moves a task's state otherwise (spec 06): the state follows sessions, PRs and
    gates. KeyError for an unknown task.
    """
    task = doc["tasks"][task_id]
    actions = []
    if person in holders(doc["roles"], CATALOG.types[UPDATE].roles, task["initiative"]):
        actions.append(UPDATE)
    if task["state"] in FINISHED:
        return actions
    if person in holders(doc["roles"], CATALOG.types[CANCEL].roles, task["initiative"]):
        actions.append(CANCEL)
    return actions


def initiative_actions(doc: Mapping[str, Any], initiative_id: str, person: str) -> list[str]:
    """What `person` may sign on an initiative of the State `doc` from its page and the
    Board: `initiative.updated` (its brief) and `task.created` (a new task in it), each
    when `person` holds one of the type's catalog roles in the team or the initiative,
    unless it is cancelled (both are invalid on a cancelled initiative,
    `initiative_cancelled`). KeyError for an unknown initiative (decision 0121)."""
    initiative = doc["initiatives"][initiative_id]
    if initiative["state"] == "cancelled":
        return []
    return [
        t
        for t in (UPDATE_INITIATIVE, CREATE_TASK)
        if person in holders(doc["roles"], CATALOG.types[t].roles, initiative_id)
    ]


def team_actions(doc: Mapping[str, Any], person: str) -> list[str]:
    """What `person` may sign on the team from the Board: `initiative.created` when
    `person` holds one of its catalog roles in the team scope."""
    if person in holders(doc["roles"], CATALOG.types[CREATE_INITIATIVE].roles, TEAM):
        return [CREATE_INITIATIVE]
    return []
