"""Projection: authority checks, entity states, conflicts, time travel, permutations."""

import contextlib
import random
from typing import Any

import pytest
from agatha_core.projection import (
    decision_actions,
    decision_chain,
    holders,
    project,
    replacement_candidates,
)
from agatha_core.store import SQLiteEventStore
from agatha_core.validate import Status
from hypothesis import given, settings
from hypothesis import strategies as st
from testkit import log_builder, soft_webauthn

API = "github.com/org/api"


def base() -> Any:
    log = log_builder.LogBuilder()
    log.create_team("p_luis")
    log.grant("p_luis", "p_luis", "decider")
    log.grant("p_luis", "p_luis", "dev")
    log.register_node_key("p_luis", "k_luis_mac")
    log.register_node_key("p_luis", "k_ci", node="n_ci")
    return log


def initiative(log: Any, title: str = "Billing") -> str:
    event = log.emit(
        "initiative.created", log.person("p_luis"), {"title": title, "repos": [API], "priority": 1}
    )
    return str(event["id"])


def task(log: Any, init: str, who: str = "p_luis", **kw: Any) -> dict[str, Any]:
    event: dict[str, Any] = log.emit(
        "task.created", log.person(who), {"initiative": init, "title": "T"}, **kw
    )
    return event


def state(log: Any, **kw: Any) -> dict[str, Any]:
    return project(log.events, **kw).as_dict()


def invalid(log: Any) -> dict[str, str]:
    return {e["event"]: e["reason"] for e in state(log)["invalid_by_authority"]}


def decision(log: Any, scope: str = "team") -> str:
    event = log.emit(
        "decision.proposed",
        log.agent("p_luis"),
        {
            "subject": "S",
            "alternatives": ["a", {"id": "b"}],
            "recommended": 0,
            "scope": scope,
            "anchors": [],
        },
    )
    return str(event["id"])


def sign(log: Any, who: str, proposal: str, choice: Any = 0, **kw: Any) -> str:
    event = log.emit(
        "decision.signed", log.person(who), {"proposal": proposal, "choice": choice}, **kw
    )
    return str(event["id"])


# -- team, keys, roles -----------------------------------------------------------


def test_team_creator_is_admin_and_person() -> None:
    log = base()
    doc = state(log)
    assert doc["team"]["created_by"] == "p_luis"
    assert doc["roles"]["p_luis"]["team"] == ["admin", "decider", "dev"]
    assert doc["keys"]["k_ci"]["node"] == "n_ci"
    assert doc["invalid_by_authority"] == []


def test_events_without_team_in_history_are_invalid() -> None:
    log = base()
    other = log_builder.LogBuilder(team="tm_other")
    other.wall = log.wall + 10_000
    other.create_team("p_luis")
    log.by_id.update(other.by_id)
    stray = log.emit(
        "signal.raised",
        log.agent("p_luis"),
        {"severity": 1, "reason": "x", "anchors": []},
        parents=[other.events[0]["id"]],
    )
    reasons = {
        e["event"]: e["reason"]
        for e in project([*log.events, *other.events]).as_dict()["invalid_by_authority"]
    }
    assert reasons[other.events[0]["id"]] == "team_exists"
    assert reasons[stray["id"]] == "no_team"


def test_wrong_team_field() -> None:
    log = base()
    log.team = "tm_other"
    event = log.emit(
        "signal.raised", log.agent("p_luis"), {"severity": 1, "reason": "x", "anchors": []}
    )
    assert invalid(log) == {event["id"]: "wrong_team"}


def test_system_task_created_is_structurally_invalid() -> None:
    # Spec question 0004, item 2: only persons create tasks; connectors propose them.
    log = base()
    init = initiative(log)
    event = log.emit(
        "task.created", log.system("n_ci", "shortcut"), {"initiative": init, "title": "T"}
    )
    store = SQLiteEventStore()
    for e in log.events:
        store.append(e)
    row = store.get(event["id"])
    assert row is not None
    assert (row.status, row.reason) == (Status.INVALID, "actor_kind_not_allowed")
    assert project(store.valid_events()).as_dict()["tasks"] == {}


def test_role_scope_covers_initiative_only() -> None:
    log = base()
    first, second = initiative(log, "A"), initiative(log, "B")
    log.onboard("p_luis", "p_ana", ["dev"], scope=first)
    ok = task(log, first, "p_ana")
    denied = task(log, second, "p_ana")
    doc = state(log)
    assert ok["id"] in doc["tasks"]
    assert {e["event"]: e["reason"] for e in doc["invalid_by_authority"]} == {
        denied["id"]: "role_missing"
    }
    assert doc["roles"]["p_ana"] == {first: ["dev"]}


def test_node_key_only_registered_by_its_person() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", [])
    by_admin = log.register_node_key("p_ana", "k_ana_mac", signer="p_luis")
    again = log.register_node_key("p_luis", "k_luis_mac")
    assert invalid(log) == {by_admin["id"]: "role_missing", again["id"]: "key_exists"}


def test_key_must_belong_to_actor() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", [], node_key="k_ana_mac")
    borrowed = log.emit(
        "signal.raised",
        log.agent("p_luis"),
        {"severity": 1, "reason": "x", "anchors": []},
        key="k_ana_mac",
    )
    log.register_node_key("p_luis", "k_luis_laptop")
    system = log.emit(
        "delivery.observed",
        log.system("n_build"),
        {"kind": "commit", "repo": API, "ref": "a1", "anchors": []},
        key="k_ci",
    )
    assert invalid(log) == {borrowed["id"]: "key_not_owned", system["id"]: "key_not_owned"}


def test_unregistered_key_in_history() -> None:
    log = base()
    team = log.events[0]["id"]
    log.node_keys["k_ghost"] = log_builder.node_private_key("k_ghost")
    event = log.emit(
        "signal.raised",
        log.agent("p_luis"),
        {"severity": 1, "reason": "x", "anchors": []},
        key="k_ghost",
        parents=[team],
    )
    assert invalid(log) == {event["id"]: "key_unregistered"}


APP = "https://app.agatha.example"


def test_an_admin_adds_an_origin_and_a_person_registers_a_passkey_there() -> None:
    log = base()
    added = log.add_origin("p_luis", APP)
    log.register_presence_key("p_luis", "p_luis", "k_luis_app", origin=APP)
    at_app = log.emit(
        "initiative.created",
        log.person("p_luis"),
        {"title": "Hosted", "repos": [API], "priority": 1},
        key="k_luis_app",
    )
    at_localhost = initiative(log, "Still local")
    doc = state(log)
    assert invalid(log) == {}
    assert doc["team"]["webauthn_origins"] == [log.origin, APP]
    assert set(doc["initiatives"]) == {at_app["id"], at_localhost}
    assert state(log, until=added["id"])["team"]["webauthn_origins"] == [log.origin, APP]
    assert state(log, until=log.events[0]["id"])["team"]["webauthn_origins"] == [log.origin]


def test_only_an_admin_adds_an_origin_and_only_once() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", ["dev", "decider"])
    by_dev = log.add_origin("p_ana", APP)
    log.register_presence_key("p_ana", "p_ana", "k_ana_app", origin=APP)
    signed_there = log.emit(
        "initiative.created",
        log.person("p_ana"),
        {"title": "Hosted", "repos": [API], "priority": 1},
        key="k_ana_app",
    )
    again_local = log.add_origin("p_luis", log.origin)
    added = log.add_origin("p_luis", APP)
    twice = log.add_origin("p_luis", APP)
    assert invalid(log) == {
        by_dev["id"]: "role_missing",
        signed_there["id"]: "origin_unregistered",
        again_local["id"]: "origin_exists",
        twice["id"]: "origin_exists",
    }
    assert state(log)["team"]["webauthn_origins"] == [log.origin, APP]
    assert added["id"] not in invalid(log)


def test_an_origin_counts_only_from_its_point_in_the_causal_history() -> None:
    log = base()
    heads = log.heads()
    added = log.add_origin("p_luis", APP)
    log.register_presence_key("p_luis", "p_luis", "k_luis_app", origin=APP, parents=heads)
    concurrent = log.emit(
        "signal.raised",
        log.person("p_luis"),
        {"severity": 1, "reason": "x", "anchors": []},
        key="k_luis_app",
        parents=[log.events[-1]["id"]],
    )
    later = log.emit(
        "signal.raised",
        log.person("p_luis"),
        {"severity": 1, "reason": "y", "anchors": []},
        key="k_luis_app",
        parents=[added["id"], concurrent["id"]],
    )
    assert invalid(log) == {concurrent["id"]: "origin_unregistered"}
    assert later["id"] in state(log)["signals"]


def test_revoked_role_and_regrant() -> None:
    log = base()
    init = initiative(log)
    log.onboard("p_luis", "p_ana", ["dev"])
    log.revoke("p_luis", "p_ana", "dev")
    denied = task(log, init, "p_ana")
    log.grant("p_luis", "p_ana", "dev")
    allowed = task(log, init, "p_ana")
    doc = state(log)
    assert {e["event"] for e in doc["invalid_by_authority"]} == {denied["id"]}
    assert allowed["id"] in doc["tasks"]
    assert doc["conflicts"] == []


def test_failed_event_does_not_record_role_use() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", ["decider"])
    proposal = decision(log)
    sign(log, "p_luis", proposal)
    heads = log.heads()
    log.revoke("p_luis", "p_ana", "decider", parents=heads)
    closed = sign(log, "p_ana", proposal, parents=heads)
    doc = state(log)
    assert {e["event"]: e["reason"] for e in doc["invalid_by_authority"]} == {
        closed: "decision_closed"
    }
    assert doc["conflicts"] == []


# -- decisions ------------------------------------------------------------------


def test_decision_lifecycle_and_choices() -> None:
    log = base()
    rejected, signed, bad_choice = decision(log), decision(log), decision(log)
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": rejected})
    late = sign(log, "p_luis", rejected)
    sign(log, "p_luis", signed, "b")
    wrong = sign(log, "p_luis", bad_choice, 5)
    unsigned = log.emit(
        "decision.superseded", log.person("p_luis"), {"original": bad_choice, "by": signed}
    )
    doc = state(log)
    assert doc["decisions"][rejected]["state"] == "rejected"
    assert doc["decisions"][signed]["state"] == "signed"
    assert doc["decisions"][signed]["choice"] == "b"
    assert {e["event"]: e["reason"] for e in doc["invalid_by_authority"]} == {
        late: "decision_closed",
        wrong: "invalid_choice",
        unsigned["id"]: "decision_not_signed",
    }


def test_concurrent_signatures_conflict_until_superseded() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", ["decider"])
    proposal = decision(log)
    heads = log.heads()
    a = sign(log, "p_luis", proposal, 0, parents=heads)
    b = sign(log, "p_ana", proposal, 1, parents=heads)
    doc = state(log)
    assert doc["decisions"][proposal]["state"] == "conflicted"
    assert doc["conflicts"] == [
        {"kind": "decision_concurrent", "subject": proposal, "events": sorted([a, b])}
    ]
    replacement = decision(log)
    fix = supersede(log, "p_luis", proposal, replacement)
    doc = state(log)
    assert doc["conflicts"][0]["resolved_by"] == fix
    # In force until the new decision is signed, with the choice of its last signature.
    assert doc["decisions"][proposal]["state"] == "signed"
    assert doc["decisions"][proposal]["choice"] == 1
    assert doc["decisions"][proposal]["pending_by"] == replacement
    sign(log, "p_ana", replacement, 1)
    doc = state(log)
    assert doc["decisions"][proposal]["state"] == "superseded"
    assert doc["decisions"][proposal]["superseded_by"] == replacement
    assert "pending_by" not in doc["decisions"][proposal]


def test_decision_scoped_to_initiative_needs_decider_there() -> None:
    log = base()
    init = initiative(log)
    log.onboard("p_luis", "p_ana", ["decider"], scope=init)
    log.onboard("p_luis", "p_bob", ["decider"], scope=initiative(log, "Other"))
    proposal = decision(log, scope=init)
    denied = sign(log, "p_bob", proposal)
    sign(log, "p_ana", proposal)
    doc = state(log)
    assert doc["decisions"][proposal]["state"] == "signed"
    assert [e["event"] for e in doc["invalid_by_authority"]] == [denied]


def supersede(log: Any, who: str, original: str, by: str, **kw: Any) -> str:
    event = log.emit("decision.superseded", log.person(who), {"original": original, "by": by}, **kw)
    return str(event["id"])


def test_supersessions_name_the_transitions_they_follow() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", ["decider"])
    proposal, untouched, by_one, by_other = (decision(log) for _ in range(4))
    signed = sign(log, "p_luis", proposal, 0)
    first = supersede(log, "p_ana", proposal, by_one)
    # The first replacement is not signed yet: the original is still in force.
    second = supersede(log, "p_luis", proposal, by_other)
    doc = state(log)["decisions"]
    assert doc[proposal]["history"] == [signed, first, second]
    assert doc[proposal]["supersedes"] == {first: [signed], second: [first]}
    assert doc[proposal]["state"] == "signed" and doc[proposal]["choice"] == 0
    assert doc[proposal]["pending_by"] == by_other
    assert doc[by_other]["replaces"] == [proposal] and doc[by_one]["replaces"] == []
    assert doc[untouched]["supersedes"] == {}


def test_a_supersession_that_resolves_a_conflict_follows_both_signatures() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", ["decider"])
    proposal, replacement = decision(log), decision(log)
    heads = log.heads()
    a = sign(log, "p_luis", proposal, 0, parents=heads)
    b = sign(log, "p_ana", proposal, 1, parents=heads)
    fix = supersede(log, "p_luis", proposal, replacement)
    doc = state(log)["decisions"][proposal]
    assert doc["supersedes"] == {fix: [e for e in doc["history"] if e in (a, b)]}
    assert len(doc["supersedes"][fix]) == 2


def chain_of_three(log: Any) -> tuple[str, str, str]:
    """A superseded by B, B superseded by C, each signed (spec 04, "Tests")."""
    a, b, c = decision(log), decision(log), decision(log)
    sign(log, "p_luis", a, 0)
    supersede(log, "p_luis", a, b)
    sign(log, "p_luis", b, "b")
    supersede(log, "p_luis", b, c)
    sign(log, "p_luis", c, 0)
    return a, b, c


def test_a_chain_of_three_decisions_has_one_in_force() -> None:
    log = base()
    a, b, c = chain_of_three(log)
    doc = state(log)
    decisions = doc["decisions"]
    assert [decisions[d]["state"] for d in (a, b, c)] == ["superseded", "superseded", "signed"]
    assert [decisions[d].get("superseded_by") for d in (a, b, c)] == [b, c, None]
    assert [decisions[d]["replaces"] for d in (a, b, c)] == [[], [a], [b]]
    assert [decisions[d]["choice"] for d in (a, b, c)] == [0, "b", 0]
    for d in (a, b, c):
        assert decision_chain(doc, d) == [a, b, c]
    assert decision_actions(doc, a, "p_luis") == []
    assert decision_actions(doc, b, "p_luis") == []
    assert decision_actions(doc, c, "p_luis") == ["decision.superseded"]


def test_the_chain_links_a_pending_replacement_and_merges() -> None:
    log = base()
    a, b, c, d = (decision(log) for _ in range(4))
    for x in (a, b):
        sign(log, "p_luis", x, 0)
    supersede(log, "p_luis", a, c)
    doc = state(log)
    assert decision_chain(doc, a) == [a, c] and decision_chain(doc, c) == [a, c]
    # One decision may replace several: the chain through each predecessor reaches it.
    supersede(log, "p_luis", b, c)
    sign(log, "p_luis", c, 0)
    doc = state(log)
    assert doc["decisions"][c]["replaces"] == [a, b]
    assert decision_chain(doc, c) == [a, b, c]
    assert decision_chain(doc, a) == [a, c]
    assert decision_chain(doc, d) == [d]
    with pytest.raises(KeyError):
        decision_chain(doc, "sha256:" + "0" * 64)


def test_a_superseded_decision_is_closed_and_its_replacement_must_be_open() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", ["decider"])
    a, b, c, rejected = (decision(log) for _ in range(4))
    sign(log, "p_luis", a, 0)
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": rejected})
    itself = supersede(log, "p_luis", a, a)
    by_rejected = supersede(log, "p_luis", a, rejected)
    unknown = supersede(log, "p_luis", a, task(log, initiative(log))["id"])
    supersede(log, "p_luis", a, b)
    sign(log, "p_ana", b, 0)
    again = supersede(log, "p_luis", a, c)
    sign(log, "p_luis", c, 0)
    by_superseded = supersede(log, "p_luis", c, a)
    assert invalid(log) == {
        itself: "invalid_by",
        by_rejected: "invalid_by",
        unknown: "reference_unknown",
        again: "decision_closed",
        by_superseded: "invalid_by",
    }


def test_a_rejected_replacement_leaves_the_original_in_force_and_unlinked() -> None:
    log = base()
    a, b, c = decision(log), decision(log), decision(log)
    sign(log, "p_luis", a, 0)
    supersede(log, "p_luis", a, b)
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": b})
    doc = state(log)
    assert doc["decisions"][a]["state"] == "signed" and "pending_by" not in doc["decisions"][a]
    assert doc["decisions"][b]["replaces"] == []
    assert decision_chain(doc, a) == [a]
    # Still in force: superseded by another decision instead.
    supersede(log, "p_luis", a, c)
    sign(log, "p_luis", c, 0)
    doc = state(log)
    assert doc["decisions"][a]["superseded_by"] == c and doc["invalid_by_authority"] == []


def test_candidates_to_replace_a_decision_are_open_and_outside_its_chain() -> None:
    log = base()
    a, b, c = chain_of_three(log)
    proposed, signed, rejected, pending, replacing = (decision(log) for _ in range(5))
    sign(log, "p_luis", signed, 0)
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": rejected})
    sign(log, "p_luis", pending, 0)
    supersede(log, "p_luis", pending, replacing)
    # In force after its replacement was rejected, but superseded once: not a candidate.
    kept, refused = decision(log), decision(log)
    sign(log, "p_luis", kept, 0)
    supersede(log, "p_luis", kept, refused)
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": refused})
    doc = state(log)
    assert doc["decisions"][kept]["state"] == "signed"
    assert kept not in replacement_candidates(doc, signed)
    # Neither its own chain, nor rejected, superseded or about to be superseded; a
    # proposal that already replaces another one may replace this one too.
    assert replacement_candidates(doc, c) == sorted([proposed, signed, replacing])
    assert replacement_candidates(doc, pending) == sorted([c, proposed, signed])
    assert a not in replacement_candidates(doc, signed) and b not in replacement_candidates(
        doc, signed
    )
    with pytest.raises(KeyError):
        replacement_candidates(doc, "sha256:" + "0" * 64)


def test_concurrent_supersessions_conflict_and_a_later_one_resolves_them() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", ["decider"])
    a, b, c, d = (decision(log) for _ in range(4))
    sign(log, "p_luis", a, 0)
    heads = log.heads()
    one = supersede(log, "p_luis", a, b, parents=heads)
    other = supersede(log, "p_ana", a, c, parents=heads)
    for x in (b, c):
        sign(log, "p_luis", x, 0)
    doc = state(log)
    assert doc["decisions"][a]["state"] == "conflicted"
    assert doc["decisions"][b]["replaces"] == [] and doc["decisions"][c]["replaces"] == []
    assert decision_actions(doc, a, "p_luis") == ["decision.superseded"]
    fix = supersede(log, "p_luis", a, d)
    doc = state(log)
    assert doc["conflicts"] == [
        {
            "kind": "decision_concurrent",
            "subject": a,
            "events": sorted([one, other]),
            "resolved_by": fix,
        }
    ]
    assert doc["decisions"][a]["pending_by"] == d


def test_concurrent_supersessions_of_each_other_end_the_chain() -> None:
    log = base()
    a, b = decision(log), decision(log)
    sign(log, "p_luis", a, 0)
    sign(log, "p_luis", b, 0)
    heads = log.heads()
    supersede(log, "p_luis", a, b, parents=heads)
    supersede(log, "p_luis", b, a, parents=heads)
    doc = state(log)
    assert doc["decisions"][a]["superseded_by"] == b
    assert doc["decisions"][b]["superseded_by"] == a
    assert decision_chain(doc, a) == [b, a]
    assert decision_chain(doc, b) == [a, b]


def test_actions_on_a_decision_follow_its_state_and_the_deciders_of_its_scope() -> None:
    log = base()
    init = initiative(log)
    log.onboard("p_luis", "p_ana", ["decider"], scope=init)
    log.onboard("p_luis", "p_dev", ["dev"])
    team_wide, scoped, rejected = decision(log), decision(log, scope=init), decision(log)
    doc = state(log)
    proposed = ["decision.signed", "decision.rejected"]
    assert decision_actions(doc, team_wide, "p_luis") == proposed
    assert decision_actions(doc, team_wide, "p_ana") == []  # decider of the initiative only
    assert decision_actions(doc, scoped, "p_ana") == proposed
    assert decision_actions(doc, scoped, "p_dev") == []
    assert decision_actions(doc, scoped, "p_nobody") == []
    assert holders(doc["roles"], ("decider",), init) == {"p_luis", "p_ana"}
    assert holders(doc["roles"], ("decider",), "team") == {"p_luis"}

    sign(log, "p_ana", scoped, 0)
    log.emit("decision.rejected", log.person("p_luis"), {"proposal": rejected})
    log.onboard("p_luis", "p_bea", ["decider"])
    heads = log.heads()
    sign(log, "p_bea", team_wide, 0, parents=heads)
    sign(log, "p_luis", team_wide, 1, parents=heads)
    doc = state(log)
    assert decision_actions(doc, scoped, "p_ana") == ["decision.superseded"]
    assert decision_actions(doc, scoped, "p_dev") == []
    assert decision_actions(doc, rejected, "p_luis") == []
    assert doc["decisions"][team_wide]["state"] == "conflicted"
    # A supersession resolves the conflict (decision 0062); not for the initiative's decider.
    assert decision_actions(doc, team_wide, "p_luis") == ["decision.superseded"]
    assert decision_actions(doc, team_wide, "p_ana") == []

    replacement = decision(log, scope=init)
    supersede(log, "p_luis", scoped, replacement)
    doc = state(log)
    assert doc["decisions"][scoped]["state"] == "signed"  # until the replacement is signed
    assert decision_actions(doc, scoped, "p_ana") == ["decision.superseded"]
    assert decision_actions(doc, replacement, "p_ana") == proposed
    sign(log, "p_ana", replacement, 0)
    doc = state(log)
    assert doc["decisions"][scoped]["state"] == "superseded"
    assert decision_actions(doc, scoped, "p_ana") == []
    assert decision_actions(doc, replacement, "p_ana") == ["decision.superseded"]
    with pytest.raises(KeyError):
        decision_actions(doc, "sha256:" + "0" * 64, "p_luis")


# -- tasks, dependencies, gates ----------------------------------------------------


def deliver(log: Any, kind: str, ref: Any, **data: Any) -> dict[str, Any]:
    event: dict[str, Any] = log.emit(
        "delivery.observed",
        log.system("n_ci"),
        {"kind": kind, "repo": API, "ref": ref, "anchors": [], **data},
    )
    return event


def test_blocked_by_confirmed_dependency_until_done_or_withdrawn() -> None:
    log = base()
    init = initiative(log)
    first, second = task(log, init)["id"], task(log, init)["id"]
    proposal = log.emit(
        "dependency.proposed",
        log.agent("p_luis"),
        {"from": second, "to": first, "origin": "declared", "anchors": []},
    )["id"]
    assert state(log)["tasks"][second]["state"] == "open"
    log.emit("dependency.confirmed", log.person("p_luis"), {"proposal": proposal})
    doc = state(log)
    assert doc["tasks"][second]["state"] == "blocked"
    assert doc["tasks"][second]["blocked_by"] == [first]
    deliver(log, "pr_merged", 1, task=first, merge_commit="m1")
    assert state(log)["tasks"][second]["state"] == "open"
    log.emit("dependency.withdrawn", log.person("p_luis"), {"dependency": proposal})
    assert state(log)["dependencies"][proposal]["state"] == "withdrawn"


def test_close_gate_controls_done_and_disputes() -> None:
    log = base()
    init = initiative(log)
    t = task(log, init)["id"]
    gate = log.emit(
        "gate.configured", log.person("p_luis"), {"point": "close", "rules": [], "strict": False}
    )["id"]
    deliver(log, "pr_merged", 3, task=t, merge_commit="m3")
    assert state(log)["tasks"][t]["state"] == "in_review"
    evaluation = {
        "gate": gate,
        "target": t,
        "commit": "m3",
        "scanner_version": "0.1.0",
        "index_hash": "h",
        "rule_versions": [],
        "violations": [],
    }
    passed = log.emit("gate.evaluated", log.system("n_ci"), {**evaluation, "result": "passed"})
    assert state(log)["tasks"][t]["state"] == "done"
    failed = log.emit("gate.evaluated", log.system("n_ci"), {**evaluation, "result": "failed"})
    doc = state(log)
    assert doc["tasks"][t]["state"] == "in_review"
    assert doc["gate_results"][gate][t]["result"] == "disputed"
    # A gate without evaluators has no trusted evaluation to resolve its dispute.
    assert doc["conflicts"] == [
        {
            "kind": "gate_disputed",
            "subject": gate,
            "target": t,
            "events": sorted([passed["id"], failed["id"]]),
            "signals": [],
        }
    ]


def test_strict_gate_only_counts_trusted_evaluators() -> None:
    log = base()
    log.register_node_key("p_luis", "k_dev_box", node="n_dev_box")
    gate = log.emit(
        "gate.configured",
        log.person("p_luis"),
        {"point": "merge", "rules": [], "strict": True, "evaluators": ["k_ci"]},
    )["id"]
    data = {
        "gate": gate,
        "target": {"kind": "pr", "repo": API, "number": 9},
        "commit": "c",
        "scanner_version": "v",
        "index_hash": "h",
        "rule_versions": [],
        "result": "passed",
        "violations": [],
    }
    trusted = log.emit("gate.evaluated", log.system("n_ci"), data)
    forged = log.emit("gate.evaluated", log.system("n_dev_box"), dict(data, result="failed"))
    doc = state(log)
    assert doc["gate_results"][gate][f"pr:{API}#9"]["evaluation"] == trusted["id"]
    assert invalid(log) == {forged["id"]: "untrusted_evaluator"}


def test_cancellations_and_initiative_updates() -> None:
    log = base()
    init = initiative(log)
    t = task(log, init)["id"]
    log.emit("task.cancelled", log.person("p_luis"), {"task": t})
    bad = log.emit(
        "initiative.updated",
        log.person("p_luis"),
        {"initiative": init, "changes": {"repos": ["https://github.com/x"]}},
    )
    log.emit(
        "initiative.updated", log.person("p_luis"), {"initiative": init, "changes": {"title": "B2"}}
    )
    log.emit("initiative.cancelled", log.person("p_luis"), {"initiative": init})
    late = task(log, init)
    doc = state(log)
    assert doc["tasks"][t]["state"] == "cancelled"
    assert doc["initiatives"][init]["state"] == "cancelled"
    assert doc["initiatives"][init]["title"] == "B2"
    assert invalid(log) == {bad["id"]: "invalid_changes", late["id"]: "initiative_cancelled"}


def test_sessions_belong_to_their_agent() -> None:
    log = base()
    log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
    t = task(log, initiative(log))["id"]
    session = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
    log.emit(
        "attempt.recorded",
        log.agent("p_luis"),
        {"session": session, "result": "accepted", "anchors": []},
    )
    stolen = log.emit("session.ended", log.agent("p_ana"), {"session": session})
    log.emit("session.ended", log.agent("p_luis"), {"session": session})
    doc = state(log)
    assert doc["sessions"][session]["state"] == "ended"
    assert doc["sessions"][session]["attempts"] == 1
    assert doc["tasks"][t]["state"] == "in_progress"
    assert invalid(log) == {stolen["id"]: "not_session_owner"}


def test_pr_closed_without_merge_does_not_count() -> None:
    log = base()
    t = task(log, initiative(log))["id"]
    deliver(log, "pr_opened", 5, task=t)
    assert state(log)["tasks"][t]["state"] == "in_review"
    deliver(log, "pr_closed", 5)
    doc = state(log)["tasks"][t]
    assert (doc["state"], doc["prs"]) == ("open", [])
    deliver(log, "pr_opened", 6, task=t)
    deliver(log, "pr_merged", 6, merge_commit="m6")
    doc = state(log)["tasks"][t]
    assert doc["state"] == "done"
    assert doc["prs"] == [{"repo": API, "number": 6, "state": "merged", "merge_commit": "m6"}]
    bad = deliver(log, "pr_closed", "7")
    assert invalid(log) == {bad["id"]: "invalid_ref"}


def test_merge_wins_over_a_close_of_the_same_pr() -> None:
    # Closed, reopened and merged: there is no pr_reopened, and a merge is final.
    log = base()
    t = task(log, initiative(log))["id"]
    deliver(log, "pr_opened", 8, task=t)
    deliver(log, "pr_closed", 8)
    deliver(log, "pr_merged", 8, merge_commit="m8")
    assert state(log)["tasks"][t]["state"] == "done"


def test_every_session_of_a_commit_links_its_task() -> None:
    log = base()
    init = initiative(log)
    first, second = task(log, init)["id"], task(log, init)["id"]
    sessions = [
        log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
        for t in (first, second)
    ]
    commit = {"kind": "commit", "repo": API, "sha": "c1"}
    deliver(log, "commit", "c1", session=sessions[0], sessions=sessions, anchors=[commit])
    deliver(log, "pr_opened", 9, anchors=[commit])
    doc = state(log)["tasks"]
    assert (doc[first]["state"], doc[second]["state"]) == ("in_review", "in_review")
    dangling = deliver(log, "commit", "c2", sessions=[sessions[0], "sha256:" + "8" * 64])
    not_a_session = deliver(log, "commit", "c3", sessions=[first])
    assert invalid(log) == {
        dangling["id"]: "reference_unknown",
        not_a_session["id"]: "reference_unknown",
    }


def test_evidence_on_a_commit_is_listed_under_its_prs_tasks() -> None:
    log = base()
    init = initiative(log)
    first, second, third = (task(log, init)["id"] for _ in range(3))
    commit = {"kind": "commit", "repo": API, "sha": "c1"}
    run = {"kind": "ci", "provider": "github-actions", "run": 1}
    early = log.emit(
        "evidence.recorded",
        log.system("n_ci", "github-actions"),
        {"kind": "ci", "result": "success", "refs": [run, commit], "repo": API, "ref": "1/1"},
    )["id"]
    deliver(log, "pr_opened", 10, task=first, anchors=[commit])
    deliver(log, "pr_opened", 11, task=second, anchors=[commit])
    deliver(log, "pr_opened", 12, task=third, anchors=[commit])
    deliver(log, "pr_closed", 12)
    direct = log.emit(
        "evidence.recorded",
        log.agent("p_luis"),
        {"kind": "tests", "result": "passed", "refs": [], "task": first},
    )["id"]
    doc = state(log)
    assert doc["tasks"][first]["evidence"] == [early, direct]
    assert doc["tasks"][second]["evidence"] == [early]
    assert doc["tasks"][third]["evidence"] == []
    assert "task" not in doc["evidence"][early]


def test_session_content_comes_from_its_session_ended() -> None:
    log = base()
    t = task(log, initiative(log))["id"]
    content = {"hash": "sha256:" + "a" * 64, "cipher": "aes-256-gcm", "key_scope": "ks_" + "b" * 32}
    plain = log.emit("session.started", log.agent("p_luis"), {"task": t, "trace_level": 2})["id"]
    summarized = log.emit(
        "session.started", log.agent("p_luis"), {"task": t, "trace_level": 2}, content=content
    )["id"]
    doc = state(log)
    assert "content" not in doc["sessions"][summarized]  # only session.ended carries it
    log.emit("session.ended", log.agent("p_luis"), {"session": plain})
    log.emit("session.ended", log.agent("p_luis"), {"session": summarized}, content=content)
    doc = state(log)
    assert "content" not in doc["sessions"][plain]
    assert doc["sessions"][summarized]["content"] == {
        "hash": content["hash"],
        "key_scope": content["key_scope"],
        "suppressed": False,
    }


def test_references_must_be_in_causal_history() -> None:
    log = base()
    before = log.heads()
    init = initiative(log)
    blind = log.emit(
        "task.proposed", log.agent("p_luis"), {"initiative": init, "title": "x"}, parents=before
    )
    unknown = deliver(log, "commit", "c9", task="sha256:" + "9" * 64)
    assert invalid(log) == {blind["id"]: "reference_unknown", unknown["id"]: "reference_unknown"}


def test_signals_and_trace_levels() -> None:
    log = base()
    raised = log.emit(
        "signal.raised", log.agent("p_luis"), {"severity": 3, "reason": "leak", "anchors": []}
    )["id"]
    log.emit("signal.handled", log.person("p_luis"), {"signal": raised, "action": "rotated"})
    again = log.emit("signal.handled", log.person("p_luis"), {"signal": raised, "action": "x"})
    log.emit("trace_level.changed", log.person("p_luis"), {"scope": "team", "level": 3})
    doc = state(log)
    assert doc["signals"][raised]["state"] == "handled"
    assert doc["signals"][raised]["action"] == "rotated"
    assert doc["trace_levels"] == {"team": 3}
    assert invalid(log) == {again["id"]: "already_handled"}


# -- time travel and determinism -----------------------------------------------------


def test_time_travel() -> None:
    log = base()
    init = initiative(log)
    t = task(log, init)
    assert t["id"] not in state(log, until=init)["tasks"]
    assert state(log, until=init)["at"] == init
    assert state(log, until=t["id"])["tasks"][t["id"]]["state"] == "open"
    with pytest.raises(ValueError):
        project(log.events, until="sha256:" + "0" * 64)


def rich_log() -> list[dict[str, Any]]:
    """Several scenarios in one log, with concurrency and invalid-by-authority events."""
    log = base()
    log.onboard("p_luis", "p_ana", ["decider", "dev"], node_key="k_ana_mac")
    init = initiative(log)
    t1, t2 = task(log, init)["id"], task(log, init, "p_ana")["id"]
    heads = log.heads()
    proposal = decision(log)
    queue = log.emit(
        "queue.proposed",
        log.system("n_ci", "agatha"),
        {"person": "p_ana", "tasks": [t1, t2], "basis": {"algorithm": "queue/1", "events": heads}},
    )["id"]
    branch = log.heads()
    sign(log, "p_ana", proposal, parents=branch)
    log.revoke("p_luis", "p_ana", "decider", parents=branch)
    log.emit(
        "queue.confirmed",
        log.person("p_ana"),
        {"proposal": queue, "tasks": [t2, t1]},
        parents=branch,
    )
    log.emit(
        "queue.confirmed",
        log.person("p_luis"),
        {"proposal": queue, "tasks": [t1, t2]},
        parents=branch,
    )
    session = log.emit(
        "session.started", log.agent("p_ana"), {"task": t1, "trace_level": 2}, parents=heads
    )["id"]
    deliver(log, "commit", "c1", session=session)
    log.emit("key.revoked", log.person("p_ana"), {"key": "k_ana_mac"})
    log.emit("signal.raised", log.agent("p_ana"), {"severity": 1, "reason": "x", "anchors": []})
    deliver(log, "pr_opened", 5, anchors=[{"kind": "commit", "repo": API, "sha": "c1"}])
    deliver(log, "pr_merged", 5, merge_commit="m5")
    # A chain of decisions whose replacement is signed concurrently with its supersession.
    in_force, replacement = chain_of_three(log)[2], decision(log)
    heads = log.heads()
    supersede(log, "p_luis", in_force, replacement, parents=heads)
    sign(log, "p_luis", replacement, 0, parents=heads)
    return list(log.events)


RICH = rich_log()
RICH_JSON = project(RICH).to_json()


def test_rich_log_exercises_conflicts_and_invalid_events() -> None:
    doc = project(RICH).as_dict()
    assert {c["kind"] for c in doc["conflicts"]} == {
        "queue_concurrent",
        "role_revoked_concurrently",
    }
    assert [e["reason"] for e in doc["invalid_by_authority"]] == ["key_revoked"]
    assert sorted(t["state"] for t in doc["tasks"].values()) == ["done", "open"]
    assert sorted(d["state"] for d in doc["decisions"].values()) == [
        "signed",
        "signed",
        "superseded",
        "superseded",
        "superseded",
    ]


@settings(max_examples=60, deadline=None)
@given(st.randoms(use_true_random=False))
def test_any_permutation_gives_the_same_state(rng: random.Random) -> None:
    events = list(RICH)
    rng.shuffle(events)
    assert project(events).to_json() == RICH_JSON


@settings(max_examples=15, deadline=None)
@given(st.randoms(use_true_random=False))
def test_any_arrival_order_through_the_store_gives_the_same_state(rng: random.Random) -> None:
    events = list(RICH)
    rng.shuffle(events)
    store = SQLiteEventStore()
    for event in events:
        store.append(event)
    assert all(r.status is Status.VALID for r in store.rows())
    assert project(store.valid_events()).to_json() == RICH_JSON


# --------------------------------------------------------------------------
# Batch signatures (webauthn-es256-batch)


def test_batch_signed_log_projects_like_single_signatures() -> None:
    def build(batched: bool) -> Any:
        log = base()
        proposal = decision(log)
        with log.emit_batch() if batched else contextlib.nullcontext():
            init = initiative(log)
            task(log, init)
            log.emit("decision.signed", log.person("p_luis"), {"proposal": proposal, "choice": 0})
        return log

    batched, single = build(batched=True), build(batched=False)
    assert [e["id"] for e in batched.events] == [e["id"] for e in single.events]
    assert {e["signature"]["scheme"] for e in batched.events[-3:]} == {"webauthn-es256-batch"}
    assert project(batched.events).to_json() == project(single.events).to_json()


def test_batch_is_not_atomic() -> None:
    log = base()
    first, second = decision(log), decision(log)
    with log.emit_batch(withhold=1) as batch:
        for proposal in (first, second):
            log.emit("decision.signed", log.person("p_luis"), {"proposal": proposal, "choice": 0})
    decisions = state(log)["decisions"]
    assert (decisions[first]["state"], decisions[second]["state"]) == ("signed", "proposed")
    log.events.append(batch[1])  # published later, with the same assertion
    decisions = state(log)["decisions"]
    assert (decisions[first]["state"], decisions[second]["state"]) == ("signed", "signed")
    assert invalid(log) == {}


def test_batch_signed_with_a_presence_key_id_registered_twice() -> None:
    # An event signed with a key id registered twice verifies with the earlier key.
    log = base()
    log.onboard("p_luis", "p_ana", ["decider"])
    earlier = log.authenticators["k_ana_passkey"]
    later = soft_webauthn.SoftAuthenticator("another passkey")
    again = log.emit(
        "key.registered",
        log.person("p_ana"),
        {
            "key": "k_ana_passkey",
            "key_class": "presence",
            "person": "p_ana",
            "public_key": later.public_key_b64url(),
        },
    )
    signed_by: dict[str, str] = {}
    for name, authenticator in (("earlier", earlier), ("later", later)):
        log.authenticators["k_ana_passkey"] = authenticator
        proposals = [decision(log), decision(log)]
        with log.emit_batch() as batch:
            for proposal in proposals:
                data = {"proposal": proposal, "choice": 0}
                log.emit("decision.signed", log.person("p_ana"), data)
        signed_by.update({e["id"]: name for e in batch})
    store = SQLiteEventStore()
    for event in log.events:
        store.append(event)
    assert {r.status for r in store.rows()} == {Status.VALID}
    expected = {again["id"]: "key_exists"}
    expected |= {i: "bad_signature" for i, name in signed_by.items() if name == "later"}
    assert invalid(log) == expected
