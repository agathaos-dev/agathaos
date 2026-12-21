"""Gates from the web: the Settings view of gates and the drafts that configure one.

`GET /api/t/{team}/gates` lists the team's gates (`gates.view_all`, decision
0087) and, for Settings, who configured each, the rule versions in force a gate
may list, the node keys that may evaluate, and the person's unsigned
`gate.configured` drafts (decision 0089). A gate is configured through
`POST /api/t/{team}/drafts` and signed on the Sign page with a passkey
(CLAUDE.md, invariant 4). The node refuses, with the checks `agatha gate
configure` shares (`gates.check_configure`): persons core does not allow
(`agatha_core.rules.gate_actions`), rule versions out of force for good,
evaluators that are not node keys (registered, or in an unsigned registration),
and a strict gate without evaluators. Each configuration is a new gate: the
previous one keeps counting (docs/spec-questions/0018, item 4).
"""

from typing import Any

import pytest
from agatha_core.encoding import b64url_encode
from agatha_node import gates
from agatha_node.inbox import ActionRefused
from agatha_node.team import TeamNode
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_decision_view import RULE, signed_by_luis
from test_inbox_drafts import TEAM, World

GREEN_CI = {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}


@pytest.fixture
def world(tmp_path: Any, capsys: pytest.CaptureFixture[str]) -> World:
    return World(tmp_path, capsys)


def node_key(world: World) -> str:
    with TeamNode(world.home, TEAM) as node:
        return node.config.key


def ci_key(world: World) -> str:
    """`k_ci`, the node key of node `n_ci` (the CI's), registered by p_luis."""
    public = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    data = {
        "key": "k_ci",
        "key_class": "node",
        "person": "p_luis",
        "public_key": b64url_encode(public),
        "node": "n_ci",
    }
    return signed_by_luis(world, "key.registered", data)


def shown(world: World) -> dict[str, Any]:
    response = world.client.get(f"/api/t/{TEAM}/gates")
    assert response.status_code == 200, response.text
    view: dict[str, Any] = response.json()
    return view


def ruled(world: World, sign: bool = True, rule: dict[str, Any] = RULE) -> str:
    """A decision carrying a rule, proposed by the agent and signed by p_luis."""
    decision = world.agent(
        "decision.proposed",
        {
            "subject": "Payments stay out of inventory",
            "alternatives": ["enforce", "allow"],
            "recommended": 0,
            "scope": world.initiative,
            "anchors": [],
            "rule": rule,
        },
    )
    if sign:
        signed_by_luis(world, "decision.signed", {"proposal": decision, "choice": 0})
    return decision


def test_the_gates_view_lists_rules_in_force_and_node_keys(world: World) -> None:
    decision = ruled(world)
    ruled(world, sign=False)  # proposed: its rule is not in force
    defined = signed_by_luis(world, "rule.defined", {"rule": GREEN_CI, "scope": "team"})
    view = shown(world)
    assert view["team"] == TEAM and view["person"] == "p_luis"
    assert view["actions"] == ["gate.configured"]
    assert view["points"] == ["merge", "close", "deploy"]
    assert view["gates"] == {} and view["drafts"] == []
    assert view["rules"] == [
        {
            "version": decision,
            "rule": RULE,
            "origin": "decision.proposed",
            "scope": world.initiative,
            "scope_title": "Phase 4",
            "in_force": True,
            "subject": "Payments stay out of inventory",
            "state": "signed",
        },
        {
            "version": defined,
            "rule": GREEN_CI,
            "origin": "rule.defined",
            "scope": "team",
            "scope_title": None,
            "in_force": True,
        },
    ]
    key = node_key(world)
    assert view["evaluators"] == [key]
    assert view["keys"][key] == {
        "person": "p_luis",
        "node": "n_luis_mac",
        "active": True,
        "this_node": True,
    }


def test_a_gate_is_configured_through_a_draft_signed_with_a_passkey(world: World) -> None:
    decision = ruled(world)
    key = node_key(world)
    data = gates.configure_data("merge", [decision, decision], True, [key, key])
    assert data == {"point": "merge", "rules": [decision], "strict": True, "evaluators": [key]}
    assert gates.configure_data("close", [], False, []) == {
        "point": "close",
        "rules": [],
        "strict": False,
    }
    draft = world.made("gate.configured", data)
    assert draft["type"] == "gate.configured" and draft["person"] == "p_luis"
    # The Sign page shows what the versions and keys are.
    assert draft["context"]["rules"] == {
        decision: {
            "rule": RULE,
            "origin": "decision.proposed",
            "in_force": True,
            "subject": "Payments stay out of inventory",
        }
    }
    assert draft["context"]["keys"] == {key: {"person": "p_luis", "node": "n_luis_mac"}}
    assert shown(world)["drafts"] == [
        {"id": draft["id"], "short": draft["short"], "type": "gate.configured", "data": data}
    ]
    same = world.act("gate.configured", data)
    assert same.status_code == 409 and draft["short"] in same.json()["detail"]
    assert world.page.sign(world.luis, draft["id"]).status_code == 201
    view = shown(world)
    assert view["drafts"] == []
    [(gate_id, gate)] = view["gates"].items()
    assert gate_id == draft["id"]
    assert gate["point"] == "merge" and gate["strict"] is True
    assert gate["evaluators"] == [key]
    assert [r["version"] for r in gate["rules"]] == [decision]
    assert gate["rules"][0]["in_force"] is True
    assert gate["configured_by"] == {"kind": "person", "person": "p_luis"}
    assert isinstance(gate["ms"], int)
    assert gate["results"] == {}
    with TeamNode(world.home, TEAM) as node:
        doc = node.refresh().doc
    assert doc["gates"][draft["id"]]["evaluators"] == [key]


def test_a_new_configuration_is_another_gate_and_the_first_one_stays(world: World) -> None:
    decision = ruled(world)
    first = signed_by_luis(
        world, "gate.configured", gates.configure_data("merge", [decision], False, [])
    )
    second = world.made(
        "gate.configured", gates.configure_data("merge", [decision], True, [node_key(world)])
    )
    assert world.page.sign(world.luis, second["id"]).status_code == 201
    assert list(shown(world)["gates"]) == [first, second["id"]]  # in configuration order


def test_a_gate_lists_a_rule_that_left_force_as_such(world: World) -> None:
    decision = ruled(world)
    gate = signed_by_luis(
        world, "gate.configured", gates.configure_data("close", [decision], False, [])
    )
    replacing = world.agent(
        "decision.proposed",
        {
            "subject": "Payments may use inventory",
            "alternatives": ["allow"],
            "recommended": 0,
            "scope": world.initiative,
            "anchors": [],
        },
    )
    signed_by_luis(world, "decision.superseded", {"original": decision, "by": replacing})
    signed_by_luis(world, "decision.signed", {"proposal": replacing, "choice": 0})
    view = shown(world)
    [(listed_id, listed)] = view["gates"].items()
    assert listed_id == gate
    assert listed["rules"][0]["version"] == decision
    assert listed["rules"][0]["in_force"] is False
    assert view["rule_docs"][decision]["state"] == "superseded"
    assert view["rules"] == []  # nothing left in force to pick
    # Its rule left force for good: no new gate lists it.
    response = world.act("gate.configured", gates.configure_data("close", [decision], False, []))
    assert response.status_code == 409
    assert "not in force: its decision is superseded" in response.json()["detail"]


@pytest.mark.parametrize(
    ("data", "status", "detail"),
    [
        ({"point": "ship", "rules": [], "strict": False}, 422, "point"),
        ({"point": "merge", "rules": ["sha256:" + "0" * 64], "strict": False}, 409, "not a rule"),
        (
            {"point": "merge", "rules": [], "strict": True, "evaluators": ["k_nobody"]},
            409,
            "k_nobody",
        ),
        ({"point": "merge", "rules": [], "strict": True}, 422, "needs an evaluator"),
    ],
)
def test_the_node_refuses_a_gate_it_cannot_record(
    world: World, data: dict[str, Any], status: int, detail: str
) -> None:
    response = world.act("gate.configured", data)
    assert response.status_code == status, response.text
    assert detail in response.json()["detail"]


def test_rules_and_keys_still_to_be_signed_may_be_listed(world: World) -> None:
    """A proposed decision, an unsigned rule and an unsigned node key registration
    can be signed in one batch with the gate: drafts are signed in order."""
    proposed = ruled(world, sign=False)
    public = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    with TeamNode(world.home, TEAM) as node:
        rule = node.draft("rule.defined", {"rule": GREEN_CI, "scope": "team"})
        ci = node.draft(
            "key.registered",
            {
                "key": "k_ci",
                "key_class": "node",
                "person": "p_luis",
                "public_key": b64url_encode(public),
                "node": "n_ci",
            },
        )
    assert rule.id is not None and ci.id is not None
    data = gates.configure_data("merge", [proposed, rule.id], True, ["k_ci"])
    draft = world.made("gate.configured", data)
    for made in (rule.id, ci.id, draft["id"]):
        assert world.page.sign(world.luis, made).status_code == 201
    doc = world.state()
    assert doc["gates"][draft["id"]] == {
        "point": "merge",
        "rules": [proposed, rule.id],
        "strict": True,
        "evaluators": ["k_ci"],
        "enforces": [rule.id],
    }
    assert doc["invalid_by_authority"] == []


def test_only_node_keys_of_the_team_evaluate(world: World) -> None:
    passkey = next(k for k, v in world.state()["keys"].items() if v["key_class"] == "presence")
    response = world.act("gate.configured", gates.configure_data("merge", [], True, [passkey]))
    assert response.status_code == 409
    assert "not a node key" in response.json()["detail"]


def test_a_person_who_is_not_an_admin_may_not_configure_gates(world: World) -> None:
    doc = world.state()
    with pytest.raises(ActionRefused) as refused:
        gates.check_configure(doc, "p_ana", gates.configure_data("merge", [], False, []), [])
    assert refused.value.status == 403
    assert "admin" in str(refused.value)


def test_a_gate_is_replaced_from_settings_and_then_counts_at_no_point(world: World) -> None:
    # Spec question 0025, item 1 (settled by 0018, item 4): "Replace this gate".
    decision = ruled(world)
    old = signed_by_luis(
        world, "gate.configured", gates.configure_data("merge", [decision], False, [])
    )
    data = gates.configure_data("close", [decision], False, [], old)
    draft = world.made("gate.configured", data)
    assert draft["data"]["replaces"] == old
    assert draft["context"]["replaces"] == {"point": "merge", "rules": [decision]}
    assert world.page.sign(world.luis, draft["id"]).status_code == 201
    view = shown(world)
    assert view["gates"][old]["replaced_by"] == [draft["id"]]
    assert view["gates"][draft["id"]]["replaces"] == old
    assert view["gates"][draft["id"]]["enforces"] == [decision]
    for replacing, detail in ((old, "already replaced"), ("sha256:" + "9" * 64, "not a gate")):
        response = world.act("gate.configured", {**data, "replaces": replacing})
        assert response.status_code == 409, response.text
        assert detail in response.json()["detail"]


def test_a_retired_rule_may_not_be_listed(world: World) -> None:
    # docs/specs/05-scanner-rules-gates.md, "Gates": a version out of force for good.
    defined = signed_by_luis(world, "rule.defined", {"rule": GREEN_CI, "scope": "team"})
    signed_by_luis(world, "rule.retired", {"rule": defined})
    response = world.act("gate.configured", gates.configure_data("close", [defined], False, []))
    assert response.status_code == 409, response.text
    assert "was retired by" in response.json()["detail"]
    entry = gates.rule_entry(world.state(), defined)
    assert entry["in_force"] is False and "retired_by" in entry


def test_a_gate_listing_a_superseded_decision_enforces_its_replacement(world: World) -> None:
    # Spec question 0018, item 3: the views show what the gate enforces now.
    original = ruled(world)
    gate = signed_by_luis(
        world, "gate.configured", gates.configure_data("merge", [original], False, [])
    )
    stricter = {**RULE, "to": "**/inventory/**"}
    replacement = ruled(world, sign=False, rule=stricter)
    signed_by_luis(world, "decision.superseded", {"original": original, "by": replacement})
    signed_by_luis(world, "decision.signed", {"proposal": replacement, "choice": 0})
    view = shown(world)
    assert view["gates"][gate]["enforces"] == [replacement]
    assert view["rule_docs"][replacement]["rule"] == stricter
    assert view["rule_docs"][original]["superseded_by"] == replacement


def test_a_decision_signed_with_an_alternative_without_rule_may_not_be_listed(
    world: World,
) -> None:
    # Spec question 0026, item 1: the signed alternative declined the rule.
    alternatives = [{"title": "Enforce it", "rule": RULE}, {"title": "Do not enforce it"}]
    decision = world.agent(
        "decision.proposed",
        {
            "subject": "Payments stay out of inventory",
            "alternatives": alternatives,
            "recommended": 0,
            "scope": "team",
            "anchors": [],
        },
    )
    listing = world.made("gate.configured", gates.configure_data("merge", [decision], False, []))
    assert world.page.sign(world.luis, listing["id"]).status_code == 201  # may come into force
    signed_by_luis(world, "decision.signed", {"proposal": decision, "choice": 1})
    assert world.state()["gates"][listing["id"]]["enforces"] == []
    response = world.act("gate.configured", gates.configure_data("close", [decision], False, []))
    assert response.status_code == 409, response.text
    assert "signed with an alternative without rule" in response.json()["detail"]
