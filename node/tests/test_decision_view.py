"""One decision as the web's Decision view reads it (decisions 0058 and 0064).

`GET /api/t/{team}/decisions/{id}` returns core's decision document with what
the view shows next to it: the proposal's anchors and rule, each transition
(who, when, which alternative or which new decision) with the supersessions
that link them, the chain of decisions that replaced one another
(`decision_chain`), the gates that evaluate its rule, and what this node's
person may sign on it, read from core (`decision_actions`). A decider
supersedes a decision in force with a new decision: a person proposal drafted
from the view, or a proposal already made (`replacement_candidates`); each is
a person draft signed on the Sign page like the inbox's drafts.
"""

from typing import Any

import pytest
from agatha_core.validate import Status
from agatha_node.api import create_app
from agatha_node.team import TeamNode
from fastapi.testclient import TestClient
from test_inbox_drafts import FILE, TEAM, World

PR = {"kind": "pr", "repo": "github.com/acme/api", "number": 7}
RULE = {"kind": "must_not_depend", "from": "src/payments/**", "to": "src/inventory/**"}
SHARED = {
    "subject": "Where drafts live, with several nodes",
    "alternatives": [{"id": "a", "title": "Files"}, {"id": "b", "title": "SQLite"}],
    "recommended": "b",
    "scope": "team",
    "anchors": [FILE],
}


@pytest.fixture
def world(tmp_path: Any, capsys: pytest.CaptureFixture[str]) -> World:
    return World(tmp_path, capsys)


def view(world: World, decision: str | None = None) -> dict[str, Any]:
    response = world.client.get(f"/api/t/{TEAM}/decisions/{decision or world.decision}")
    assert response.status_code == 200, response.text
    shown: dict[str, Any] = response.json()
    return shown


def signed_by_luis(world: World, type_: str, data: dict[str, Any]) -> str:
    with TeamNode(world.home, TEAM) as node:
        draft = node.draft(type_, data)
    assert draft.id is not None
    assert world.page.sign(world.luis, draft.id).status_code == 201
    return draft.id


def signed_from_the_view(world: World, type_: str, data: dict[str, Any]) -> dict[str, Any]:
    draft = world.made(type_, data)
    assert world.page.sign(world.luis, draft["id"]).status_code == 201
    return draft


def chain(shown: dict[str, Any]) -> list[tuple[str, str]]:
    return [(c["id"], c["state"]) for c in shown["chain"]]


def test_a_proposed_decision_with_its_anchors_and_actions(world: World) -> None:
    shown = view(world)
    assert shown["id"] == world.decision
    assert shown["decision"]["subject"] == "Where drafts live"
    assert shown["decision"]["state"] == "proposed"
    assert shown["decision"]["supersedes"] == {}
    assert shown["proposed"]["actor"] == {
        "kind": "agent",
        "person": "p_luis",
        "tool": "claude-code",
    }
    assert isinstance(shown["proposed"]["ms"], int)
    assert shown["anchors"] == [FILE]
    assert shown["rule"] is None
    assert shown["scope_title"] is None  # the team scope
    assert shown["steps"] == []
    assert shown["gates"] == {}
    assert shown["person"] == "p_luis"
    assert shown["actions"] == ["decision.signed", "decision.rejected"]
    assert shown["drafts"] == []
    assert chain(shown) == [(world.decision, "proposed")]
    assert shown["replacements"] == []  # nothing to supersede yet
    missing = world.client.get(f"/api/t/{TEAM}/decisions/sha256:{'2' * 64}")
    assert missing.status_code == 404
    # The id of another entity is not a decision.
    assert world.client.get(f"/api/t/{TEAM}/decisions/{world.signal}").status_code == 404


def test_sign_then_supersede_with_a_new_proposal(world: World) -> None:
    signed = world.made("decision.signed", {"proposal": world.decision, "choice": "a"})
    assert view(world)["drafts"] == [
        {"id": signed["id"], "short": signed["short"], "type": "decision.signed"}
    ]
    assert world.page.sign(world.luis, signed["id"]).status_code == 201
    shown = view(world)
    assert shown["decision"]["state"] == "signed" and shown["decision"]["choice"] == "a"
    assert shown["actions"] == ["decision.superseded"]
    [step] = shown["steps"]
    assert step["id"] == signed["id"] and step["type"] == "decision.signed"
    assert step["actor"] == {"kind": "person", "person": "p_luis"}
    assert step["choice"] == "a" and isinstance(step["ms"], int)
    assert step["supersedes"] == [] and step["superseded_by"] == []

    # The person proposes the new decision, then supersedes the original with it.
    proposal = world.made("decision.proposed", SHARED)
    assert proposal["person"] == "p_luis" and proposal["data"] == SHARED
    superseding = world.made(
        "decision.superseded", {"original": world.decision, "by": proposal["id"]}
    )
    assert superseding["context"]["subject"] == "Where drafts live"
    assert superseding["context"]["decision_state"] == "signed"
    assert superseding["context"]["by_subject"] == SHARED["subject"]
    assert superseding["context"]["by_draft"] == proposal["short"]
    assert superseding["blocked_by"] == [proposal["short"]]
    assert view(world)["drafts"] == [
        {"id": superseding["id"], "short": superseding["short"], "type": "decision.superseded"}
    ]
    # One unsigned draft acts on a decision at a time.
    again = world.act("decision.superseded", {"original": world.decision, "by": proposal["id"]})
    assert again.status_code == 409 and superseding["short"] in again.json()["detail"]
    for draft in (proposal, superseding):
        assert world.page.sign(world.luis, draft["id"]).status_code == 201

    # In force until the new decision is signed; the chain links both.
    new = proposal["id"]
    shown = view(world)
    assert shown["decision"]["state"] == "signed" and shown["decision"]["pending_by"] == new
    assert chain(shown) == [(world.decision, "signed"), (new, "proposed")]
    first, second = shown["steps"]
    assert second["type"] == "decision.superseded" and "choice" not in second
    assert second["by"] == new and second["by_subject"] == SHARED["subject"]
    assert first["superseded_by"] == [second["id"]] and second["supersedes"] == [first["id"]]
    replacing = view(world, new)
    assert chain(replacing) == chain(shown)
    assert replacing["decision"]["replaces"] == [world.decision]
    assert replacing["actions"] == ["decision.signed", "decision.rejected"]

    signed_from_the_view(world, "decision.signed", {"proposal": new, "choice": "b"})
    shown = view(world)
    assert shown["decision"]["state"] == "superseded" and shown["decision"]["superseded_by"] == new
    assert chain(shown) == [(world.decision, "superseded"), (new, "signed")]
    assert shown["actions"] == [] and shown["replacements"] == []
    assert view(world, new)["actions"] == ["decision.superseded"]
    assert world.state()["invalid_by_authority"] == []


def test_a_chain_of_three_decisions(world: World) -> None:
    # Phase 4: "Supersession chain of three decisions resolves correctly in UI and API".
    first = world.decision
    signed_from_the_view(world, "decision.signed", {"proposal": first, "choice": "a"})
    # The second decision is proposed by an agent; the view offers it as a replacement.
    second = world.agent("decision.proposed", SHARED)
    assert [(r["id"], r["subject"]) for r in view(world)["replacements"]] == [
        (second, SHARED["subject"])
    ]
    signed_from_the_view(world, "decision.superseded", {"original": first, "by": second})
    signed_from_the_view(world, "decision.signed", {"proposal": second, "choice": "b"})
    # The third is the person's own proposal.
    hosted = {**SHARED, "subject": "Where drafts live, in the hosted mode", "recommended": "a"}
    proposal = world.made("decision.proposed", hosted)
    third = proposal["id"]
    superseding = world.made("decision.superseded", {"original": second, "by": third})
    for draft in (proposal, superseding):
        assert world.page.sign(world.luis, draft["id"]).status_code == 201
    signed_from_the_view(world, "decision.signed", {"proposal": third, "choice": "a"})

    expected = [(first, "superseded"), (second, "superseded"), (third, "signed")]
    for decision in (first, second, third):
        shown = view(world, decision)
        assert chain(shown) == expected
    links = {c["id"]: c for c in view(world, first)["chain"]}
    assert links[first]["superseded_by"] == second and links[second]["superseded_by"] == third
    assert links[second]["replaces"] == [first] and links[third]["replaces"] == [second]
    assert [links[d]["subject"] for d in (first, second, third)] == [
        "Where drafts live",
        SHARED["subject"],
        hosted["subject"],
    ]
    assert links[third]["choice"] == "a" and links[third]["alternatives"] == SHARED["alternatives"]
    assert [view(world, d)["actions"] for d in (first, second, third)] == [
        [],
        [],
        ["decision.superseded"],
    ]
    assert world.state()["invalid_by_authority"] == []


def test_what_the_view_cannot_supersede(world: World) -> None:
    other = world.agent("decision.proposed", SHARED)
    # A proposed decision is signed or rejected first.
    response = world.act("decision.superseded", {"original": world.decision, "by": other})
    assert response.status_code == 409 and "proposed" in response.json()["detail"]
    unknown = world.act("decision.superseded", {"original": "sha256:" + "0" * 64, "by": other})
    assert unknown.status_code == 409
    # Core's model checks the data: a supersession names the new decision.
    no_by = world.act("decision.superseded", {"original": world.decision, "choice": "b"})
    assert no_by.status_code == 422 and "by" in no_by.json()["detail"]
    signed_from_the_view(world, "decision.signed", {"proposal": world.decision, "choice": "a"})
    # The new decision is open: not the original, not rejected, known to the node.
    rejected = world.agent("decision.proposed", {**SHARED, "subject": "Drafts in the browser"})
    signed_from_the_view(world, "decision.rejected", {"proposal": rejected})
    for by in (world.decision, rejected, "sha256:" + "1" * 64, world.signal):
        response = world.act("decision.superseded", {"original": world.decision, "by": by})
        assert response.status_code == 409, by
        assert "cannot replace" in response.json()["detail"]
    # Nor an unsigned draft of another type.
    handled = world.made("signal.handled", {"signal": world.signal, "action": "Rotated"})
    response = world.act("decision.superseded", {"original": world.decision, "by": handled["id"]})
    assert response.status_code == 409 and "cannot replace" in response.json()["detail"]
    # A rejected decision stays rejected.
    shown = view(world, rejected)
    assert shown["decision"]["state"] == "rejected" and shown["actions"] == []
    assert [s["type"] for s in shown["steps"]] == ["decision.rejected"]
    response = world.act("decision.superseded", {"original": rejected, "by": other})
    assert response.status_code == 409 and "rejected" in response.json()["detail"]
    assert [d["type"] for d in world.page.drafts()] == ["signal.handled"]


def test_a_rule_and_the_gates_that_evaluate_it(world: World) -> None:
    decision = world.agent(
        "decision.proposed",
        {
            "subject": "Payments stay out of inventory",
            "alternatives": ["enforce", "allow"],
            "recommended": 0,
            "scope": world.initiative,
            "anchors": [],
            "rule": RULE,
        },
    )
    gate = signed_by_luis(
        world, "gate.configured", {"point": "merge", "rules": [decision], "strict": False}
    )
    signed_by_luis(world, "gate.configured", {"point": "close", "rules": [], "strict": False})
    with TeamNode(world.home, TEAM) as node:
        event, result = node.emitter.emit(
            "gate.evaluated",
            node.emitter.system_actor("agatha"),
            {
                "gate": gate,
                "target": PR,
                "commit": "c1",
                "scanner_version": "s1",
                "index_hash": "h1",
                "rule_versions": [decision],
                "result": "failed",
                "violations": [],
            },
        )
        # An evaluation that did not enforce this rule is not shown with it (0025.4).
        other, _ = node.emitter.emit(
            "gate.evaluated",
            node.emitter.system_actor("agatha"),
            {
                "gate": gate,
                "target": {**PR, "number": 8},
                "commit": "c0",
                "scanner_version": "none",
                "index_hash": "none",
                "rule_versions": [],
                "result": "passed",
                "violations": [],
            },
        )
    assert result.status is Status.VALID, result
    shown = view(world, decision)
    assert shown["rule"] == RULE
    assert shown["scope_title"] == "Phase 4"
    assert list(shown["gates"]) == [gate]
    listed = shown["gates"][gate]
    assert (listed["point"], listed["strict"], listed["rules"]) == ("merge", False, [decision])
    assert listed["results"] == {
        "pr:github.com/acme/api#7": {"result": "failed", "evaluation": event["id"]},
        "pr:github.com/acme/api#8": {"result": "passed", "evaluation": other["id"]},
    }
    # Its evaluations and disputes: node/tests/test_gate_views.py.
    assert [e["id"] for e in listed["evaluations"]] == [event["id"]]
    assert listed["disputes"] == []


def test_the_node_serves_the_view_at_its_path(world: World, tmp_path: Any) -> None:
    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>Agatha</title>")
    client = TestClient(create_app(world.home, web_dir=web))
    page = client.get(f"/t/{TEAM}/decisions/{world.decision}")
    assert page.status_code == 200 and "<title>Agatha</title>" in page.text
    assert page.headers["x-frame-options"] == "DENY"
