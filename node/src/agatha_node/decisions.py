"""One decision as the web's Decision view shows it (decisions 0058 and 0064).

Core's decision document (state, choice in force, history, the supersessions
linking its transitions, the decisions it replaces or that replace it) with
what the view lists next to it, read from the store and the State without
deriving anything: the proposal's actor, anchors and rule; each transition's
type, actor, time and choice, or the decision that replaces it; the chain of
decisions linked by supersessions (`agatha_core.projection.decision_chain`);
the rule version it carries and whether it is in force; the gates whose rules
name the decision, with their results, their latest evaluations (the
violations of its rule, who signed each, whether the gate trusts that key) and
their disputes, who holds the keys named and the titles of the task targets
(`agatha_node.gates`, decision 0088); the tasks of its
initiative, which link to their Task views; the person event types this node's
person may sign on it (`agatha_core.projection.decision_actions`), with the
unsigned drafts that already act on it and, when it may be superseded, the
decisions of its scope that may replace it
(`agatha_core.projection.replacement_candidates`); for a conflicted
decision, the event type that resolves its conflict (`resolution`, None when
none can); and (decision 0121) its rationale, decrypted by this node only for a
caller with the API token or a web session (`readable`), and the tasks whose
`implements` names it (core's `implemented_by`) with their titles and states,
next to core's `implementation`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from agatha_core.projection import decision_actions, decision_chain, replacement_candidates
from agatha_core.store import LogStore

from agatha_node import drafts, gates, inbox
from agatha_node.content import Content
from agatha_node.task_context import rationale_of

# What the chain shows of each decision, from core's decision documents.
CHAIN_FIELDS = (
    "subject",
    "state",
    "scope",
    "alternatives",
    "choice",
    "superseded_by",
    "pending_by",
    "replaces",
)


def _event(store: LogStore, event_id: str) -> dict[str, Any]:
    stored = store.get(event_id)
    assert stored is not None and stored.event is not None
    event: dict[str, Any] = stored.event
    return event


def _step(
    event: Mapping[str, Any], supersedes: Mapping[str, list[str]], doc: Mapping[str, Any]
) -> dict[str, Any]:
    step = {
        "id": event["id"],
        "type": event["type"],
        "actor": event["actor"],
        "ms": event["clock"]["ms"],
        "supersedes": supersedes.get(event["id"], []),
        "superseded_by": [s for s, before in supersedes.items() if event["id"] in before],
    }
    data = event["data"]
    if "choice" in data:
        step["choice"] = data["choice"]
    if "by" in data:
        step["by"] = data["by"]
        step["by_subject"] = doc["decisions"][data["by"]]["subject"]
    return step


def _replacements(
    doc: Mapping[str, Any], store: LogStore, decision_id: str
) -> list[dict[str, Any]]:
    """Decisions of the same scope that may replace this one, oldest proposal first."""
    scope = doc["decisions"][decision_id]["scope"]
    found = []
    for other in replacement_candidates(doc, decision_id):
        decision = doc["decisions"][other]
        if decision["scope"] == scope:
            found.append(
                {
                    "id": other,
                    "subject": decision["subject"],
                    "state": decision["state"],
                    "proposed_by": decision["proposed_by"],
                    "ms": _event(store, other)["clock"]["ms"],
                }
            )
    return sorted(found, key=lambda r: (r["ms"], r["id"]))


def _gates(doc: Mapping[str, Any], store: LogStore, decision_id: str) -> dict[str, dict[str, Any]]:
    """The gates whose rules list the decision, or that enforce its rule in place of
    a decision it superseded (core's `enforces`): results, latest evaluations with
    the violations of its rule, and disputes (`agatha_node.gates`)."""
    listed = sorted(
        g
        for g, gate in doc["gates"].items()
        if decision_id in gate["rules"] or decision_id in gate["enforces"]
    )
    if not listed:
        return {}
    events = store.valid_events()
    return {
        gate_id: {
            **doc["gates"][gate_id],
            "results": doc["gate_results"].get(gate_id, {}),
            "evaluations": gates.recent_evaluations(doc, store, events, gate_id, decision_id),
            "disputes": gates.dispute_entries(doc, store, gate_id),
        }
        for gate_id in listed
    }


def view(
    doc: Mapping[str, Any],
    store: LogStore,
    decision_id: str,
    person: str,
    waiting: Iterable[drafts.Draft],
    node: str = "",
    readable: Content | None = None,
) -> dict[str, Any] | None:
    """The view of a decision of the State `doc`, for `person`; None if there is none.

    `readable` opens its rationale; None leaves the text out.
    """
    decision = doc["decisions"].get(decision_id)
    if decision is None:
        return None
    proposed = _event(store, decision_id)
    data = proposed["data"]
    supersedes = decision.get("supersedes", {})
    initiative = doc["initiatives"].get(decision["scope"])
    actions = decision_actions(doc, decision_id, person)
    supersede = "decision.superseded" in actions
    listing = _gates(doc, store, decision_id)
    keys = {k for g in listing.values() for k in g.get("evaluators", ())}
    keys |= {k for g in listing.values() for k in gates.signers(g["evaluations"], g["disputes"])}
    targets = {e["target_key"] for g in listing.values() for e in g["evaluations"]}
    targets |= {t for g in listing.values() for t in g["results"]}
    targets |= {d["target"] for g in listing.values() for d in g["disputes"]}
    return {
        "id": decision_id,
        "decision": decision,
        "scope_title": initiative.get("title") if initiative is not None else None,
        "proposed": {"actor": decision["proposed_by"], "ms": proposed["clock"]["ms"]},
        "anchors": data["anchors"],
        "rule": data.get("rule"),
        "rationale": rationale_of(store, readable, decision_id),
        "implemented_by": [
            {"id": t, "title": doc["tasks"][t]["title"], "state": doc["tasks"][t]["state"]}
            for t in decision.get("implemented_by", [])
        ],
        "steps": [_step(_event(store, t), supersedes, doc) for t in decision["history"]],
        "chain": [
            {"id": d, **{k: v for k, v in doc["decisions"][d].items() if k in CHAIN_FIELDS}}
            for d in decision_chain(doc, decision_id)
        ],
        "rule_version": gates.rule_entry(doc, decision_id) if decision_id in doc["rules"] else None,
        "gates": listing,
        "keys": gates.key_entries(doc, keys, node),
        "targets": gates.target_titles(doc, targets),
        # The tasks of the decision's initiative; a team decision covers every task.
        "tasks": [
            {"id": t, "title": doc["tasks"][t]["title"], "state": doc["tasks"][t]["state"]}
            for t in (initiative.get("tasks", []) if initiative is not None else [])
        ],
        "person": person,
        "actions": actions,
        "replacements": _replacements(doc, store, decision_id) if supersede else [],
        "drafts": [
            {"id": d.id, "short": d.short, "type": d.body["type"]}
            for d in waiting
            if d.person == person and inbox.acts_on(d, doc) == ("decision", decision_id)
        ],
        "resolution": _resolution(doc, decision_id) if decision["state"] == "conflicted" else None,
    }


def _resolution(doc: Mapping[str, Any], decision_id: str) -> str | None:
    """What resolves the conflict on a decision, from its conflict items in core's inbox."""
    for item in doc["inbox"]:
        if item.get("conflict") == "decision_concurrent" and item["subject"] == decision_id:
            resolution: str | None = item.get("resolution")
            return resolution
    return None
