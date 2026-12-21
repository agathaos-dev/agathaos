"""GET /api/t/{team}/inbox/{person}: role-scoped items from the core projection.

A team with people in several roles; agents on two nodes raise and propose,
the nodes sync through the log remote, and each person's inbox is read from
p_luis's node. People who sign on both nodes before they sync make conflicts.
"""

from pathlib import Path
from typing import Any

import pytest
from agatha_core.projection import PROJECTION_VERSION, State
from agatha_core.sqldb import read_tables, write_tables
from agatha_node.api import create_app
from agatha_node.config import Home
from fastapi.testclient import TestClient
from nodekit import Fleet, found_team

FILE = {"kind": "file", "repo": "github.com/acme/api", "path": "src/pay.py", "commit": "c0"}


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    """p_luis: admin, decider, dev; p_ana: dev (both with a node); p_bea: decider;
    p_cruz: decider of the initiative; p_dora: observer."""
    fleet = found_team(tmp_path)
    with fleet.node("n_luis_mac") as node:
        fleet.team.add_person(node.store, "p_bea", roles=("decider",))
        fleet.team.add_person(node.store, "p_dora", roles=("observer",))
        fleet.team.add_person(node.store, "p_cruz")
        fleet.team.submit(
            node.store,
            "role.granted",
            {"person": "p_cruz", "role": "decider", "scope": fleet.initiative},
        )
        node.sync()
    return fleet


def post_draft(home: Home, draft: dict[str, Any]) -> str:
    """Submit an agent or system draft to a node's API; the node signs it."""
    client = TestClient(create_app(home))
    headers = {"Authorization": f"Bearer {home.load().api_token}"}
    response = client.post("/api/t/tm_test/agent/events", json=draft, headers=headers)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def agent(type_: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"type": type_, "actor": {"kind": "agent", "tool": "claude-code"}, "data": data}


def sync_all(fleet: Fleet) -> None:
    for name in ("n_ana_mac", "n_luis_mac"):
        with fleet.node(name) as node:
            node.sync()


def inbox(fleet: Fleet, person: str) -> dict[str, Any]:
    client = TestClient(create_app(fleet.homes["n_luis_mac"]))
    response = client.get(f"/api/t/tm_test/inbox/{person}")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def subjects(fleet: Fleet, person: str) -> list[str]:
    return [item["subject"] for item in inbox(fleet, person)["items"]]


def test_signal_raised_by_an_agent_appears_in_the_inbox_of_deciders_only(fleet: Fleet) -> None:
    # Phase 4 acceptance: raised by p_ana's agent on her node, read on p_luis's node.
    signal = post_draft(
        fleet.homes["n_ana_mac"],
        agent("signal.raised", {"severity": 3, "reason": "secret in log", "anchors": [FILE]}),
    )
    sync_all(fleet)
    assert subjects(fleet, "p_luis") == [signal]  # decider (and admin, dev)
    assert subjects(fleet, "p_bea") == [signal]  # decider
    assert subjects(fleet, "p_ana") == []  # dev, and the signal's own author
    assert subjects(fleet, "p_dora") == []  # observer
    assert subjects(fleet, "p_cruz") == []  # decider of an initiative, signal for the team

    (item,) = inbox(fleet, "p_bea")["items"]
    assert item["kind"] == "signal" and item["severity"] == 3
    assert item["anchors"] == [FILE]
    assert item["to"] == ["p_bea", "p_luis"]
    assert item["entity"]["reason"] == "secret in log"
    assert item["entity"]["state"] == "raised"
    assert item["entity"]["raised_by"] == {
        "kind": "agent",
        "person": "p_ana",
        "tool": "claude-code",
    }


def test_signal_scoped_to_an_initiative_reaches_its_deciders(fleet: Fleet) -> None:
    data = {"severity": 1, "reason": "flaky", "anchors": [], "scope": fleet.initiative}
    signal = post_draft(fleet.homes["n_ana_mac"], agent("signal.raised", data))
    sync_all(fleet)
    assert subjects(fleet, "p_cruz") == [signal]
    assert subjects(fleet, "p_bea") == [signal]
    assert subjects(fleet, "p_dora") == []


def test_items_are_role_scoped_ordered_and_carry_evidence(fleet: Fleet) -> None:
    luis = fleet.homes["n_luis_mac"]
    decision = post_draft(
        luis,
        agent(
            "decision.proposed",
            {
                "subject": "Retries",
                "alternatives": ["backoff", "queue"],
                "recommended": 0,
                "scope": "team",
                "anchors": [FILE],
            },
        ),
    )
    task_proposal = post_draft(
        luis, agent("task.proposed", {"initiative": fleet.initiative, "title": "Retry"})
    )
    queue = post_draft(
        luis,
        {
            "type": "queue.proposed",
            "actor": {"kind": "system", "source": "agatha"},
            "data": {"person": "p_ana", "tasks": [fleet.task], "basis": basis(fleet)},
        },
    )
    signal = post_draft(
        fleet.homes["n_ana_mac"],
        agent("signal.raised", {"severity": 2, "reason": "slow", "anchors": []}),
    )
    sync_all(fleet)
    evidence = post_draft(
        luis, agent("evidence.recorded", {"kind": "tests", "result": "failed", "refs": [signal]})
    )

    # Severity first (the signal), then oldest first.
    assert subjects(fleet, "p_luis") == [signal, decision, task_proposal, queue]
    assert subjects(fleet, "p_bea") == [signal, decision, queue]  # deciders; not task proposals
    assert subjects(fleet, "p_ana") == [task_proposal, queue]  # dev of the team; queue owner
    assert subjects(fleet, "p_dora") == []

    items = {item["kind"]: item for item in inbox(fleet, "p_luis")["items"]}
    assert set(items) == {"signal", "decision", "task_proposal", "queue_proposal"}
    assert items["signal"]["evidence"] == [
        {"id": evidence, "kind": "tests", "result": "failed", "anchors": []}
    ]
    assert items["decision"]["anchors"] == [FILE]
    assert items["decision"]["entity"]["subject"] == "Retries"
    assert items["task_proposal"]["entity"]["title"] == "Retry"
    assert items["queue_proposal"]["entity"]["person"] == "p_ana"


def test_inbox_of_an_unknown_person(fleet: Fleet) -> None:
    client = TestClient(create_app(fleet.homes["n_luis_mac"]))
    assert client.get("/api/t/tm_test/inbox/p_nobody").status_code == 404
    assert client.get("/api/t/tm_other/inbox/p_luis").status_code == 404
    body = inbox(fleet, "p_luis")
    assert body["person"] == "p_luis" and body["items"] == []
    remote = TestClient(create_app(fleet.homes["n_luis_mac"]), client=("10.1.2.3", 5555))
    assert remote.get("/api/t/tm_test/inbox/p_luis").status_code == 401


def test_a_projection_stored_by_an_older_core_is_rebuilt(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        doc = node.refresh().as_dict()
        del doc["inbox"], doc["projection_version"]
        write_tables(node.db, State(doc))
    assert inbox(fleet, "p_luis")["items"] == []
    with fleet.node("n_luis_mac") as node:
        assert read_tables(node.db).doc["projection_version"] == PROJECTION_VERSION


# -- conflicts: their events, and the action that resolves them -------------------

RETRIES = {
    "subject": "Retries",
    "alternatives": [{"id": "a", "title": "Backoff"}, {"id": "b", "title": "Queue"}],
    "recommended": "a",
    "scope": "team",
    "anchors": [FILE],
}


def sync(fleet: Fleet, *names: str) -> None:
    for name in names:
        with fleet.node(name) as node:
            node.sync()


def sign_on(fleet: Fleet, name: str, type_: str, data: dict[str, Any], by: str) -> str:
    """A person event signed with `by`'s passkey on top of node `name`'s log."""
    with fleet.node(name) as node:
        return str(fleet.team.submit(node.store, type_, data, by=by)["id"])


def act(fleet: Fleet, type_: str, data: dict[str, Any]) -> Any:
    """Ask p_luis's node for a draft acting on its inbox, as the web page does."""
    home = fleet.homes["n_luis_mac"]
    client = TestClient(create_app(home))
    headers = {"Authorization": f"Bearer {home.load().api_token}"}
    return client.post("/api/t/tm_test/drafts", json={"type": type_, "data": data}, headers=headers)


def signed(fleet: Fleet, response: Any) -> None:
    """Sign a draft `act` returned with p_luis's passkey, then drop the draft."""
    assert response.status_code == 201, response.text
    draft = response.json()["draft"]
    sign_on(fleet, "n_luis_mac", draft["type"], draft["data"], "p_luis")
    home = fleet.homes["n_luis_mac"]
    client = TestClient(create_app(home))
    headers = {"Authorization": f"Bearer {home.load().api_token}"}
    assert client.delete(f"/api/drafts/{draft['id']}", headers=headers).status_code == 200


def basis(fleet: Fleet, name: str = "n_luis_mac") -> dict[str, Any]:
    """A queue proposal's basis: the heads of a node's log."""
    with fleet.node(name) as node:
        return {"algorithm": "queue/1", "events": node.store.heads()}


def system(type_: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"type": type_, "actor": {"kind": "system", "source": "agatha"}, "data": data}


def decision_view(fleet: Fleet, decision: str) -> dict[str, Any]:
    client = TestClient(create_app(fleet.homes["n_luis_mac"]))
    response = client.get(f"/api/t/tm_test/decisions/{decision}")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def test_a_decision_conflict_shows_its_events_and_who_may_resolve_it(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        fleet.team.add_person(node.store, "p_gus", roles=("admin",))
    decision = post_draft(fleet.homes["n_luis_mac"], agent("decision.proposed", RETRIES))
    sync(fleet, "n_luis_mac", "n_ana_mac")
    # Signed on two nodes before they sync: concurrent signatures.
    by_luis = sign_on(
        fleet, "n_luis_mac", "decision.signed", {"proposal": decision, "choice": "a"}, "p_luis"
    )
    by_bea = sign_on(
        fleet, "n_ana_mac", "decision.signed", {"proposal": decision, "choice": "b"}, "p_bea"
    )
    sync(fleet, "n_ana_mac", "n_luis_mac")

    # Admins and deciders of the scope see it; deciders may resolve it.
    for person in ("p_ana", "p_dora", "p_cruz"):
        assert subjects(fleet, person) == []
    for person, actions in [
        ("p_luis", ["decision.superseded"]),
        ("p_bea", ["decision.superseded"]),
        ("p_gus", []),
    ]:
        (item,) = inbox(fleet, person)["items"]
        assert (item["kind"], item["conflict"], item["subject"]) == (
            "conflict",
            "decision_concurrent",
            decision,
        )
        assert item["resolution"] == "decision.superseded"
        assert item["actions"] == actions
    assert item["entity"]["subject"] == "Retries"  # the decision, for its alternatives
    assert item["anchors"] == [FILE]
    assert [e["id"] for e in item["conflict_events"]] == item["events"]
    assert sorted(item["events"]) == sorted([by_luis, by_bea])
    shown = {e["id"]: e for e in item["conflict_events"]}
    assert shown[by_bea]["type"] == "decision.signed"
    assert shown[by_bea]["actor"] == {"kind": "person", "person": "p_bea"}
    assert shown[by_bea]["data"] == {"proposal": decision, "choice": "b"}
    assert all(isinstance(e["ms"], int) and e["ms"] > 0 for e in shown.values())
    view = decision_view(fleet, decision)
    assert (view["actions"], view["resolution"]) == (["decision.superseded"], "decision.superseded")

    # p_luis resolves it from the inbox: a supersession by a new decision, shown on the item.
    new = post_draft(fleet.homes["n_luis_mac"], agent("decision.proposed", RETRIES))
    response = act(fleet, "decision.superseded", {"original": decision, "by": new})
    assert response.status_code == 201, response.text
    draft = response.json()["draft"]
    (item,) = [i for i in inbox(fleet, "p_luis")["items"] if i["kind"] == "conflict"]
    assert item["drafts"] == [
        {"id": draft["id"], "short": draft["short"], "type": "decision.superseded"}
    ]
    assert act(fleet, "decision.superseded", {"original": decision, "by": new}).status_code == 409
    # Once signed, it has both signatures in its history: the conflict is resolved, and
    # the new decision waits for its signature.
    sign_on(fleet, "n_luis_mac", "decision.superseded", draft["data"], "p_luis")
    assert subjects(fleet, "p_luis") == [new]


def test_a_decision_conflict_with_a_rejection_is_resolved_by_a_supersession(fleet: Fleet) -> None:
    # Spec question 0011, resolved: a supersession may resolve signed || rejected.
    decision = post_draft(fleet.homes["n_luis_mac"], agent("decision.proposed", RETRIES))
    sync(fleet, "n_luis_mac", "n_ana_mac")
    sign_on(fleet, "n_luis_mac", "decision.rejected", {"proposal": decision}, "p_luis")
    sign_on(fleet, "n_ana_mac", "decision.signed", {"proposal": decision, "choice": "b"}, "p_bea")
    sync(fleet, "n_ana_mac", "n_luis_mac")
    (item,) = inbox(fleet, "p_luis")["items"]
    assert item["conflict"] == "decision_concurrent"
    assert item["resolution"] == "decision.superseded"
    assert item["actions"] == ["decision.superseded"]
    assert {e["type"] for e in item["conflict_events"]} == {"decision.rejected", "decision.signed"}
    view = decision_view(fleet, decision)
    assert (view["actions"], view["resolution"]) == (["decision.superseded"], "decision.superseded")
    new = post_draft(fleet.homes["n_luis_mac"], agent("decision.proposed", RETRIES))
    response = act(fleet, "decision.superseded", {"original": decision, "by": new})
    assert response.status_code == 201, response.text
    sign_on(fleet, "n_luis_mac", "decision.superseded", response.json()["draft"]["data"], "p_luis")
    sign_on(fleet, "n_luis_mac", "decision.signed", {"proposal": new, "choice": "a"}, "p_luis")
    assert inbox(fleet, "p_luis")["items"] == []
    view = decision_view(fleet, decision)
    assert view["decision"]["state"] == "superseded" and view["decision"]["superseded_by"] == new
    assert [c["id"] for c in view["chain"]] == [decision, new]


def test_a_decision_conflict_of_two_rejections_offers_no_action(fleet: Fleet) -> None:
    decision = post_draft(fleet.homes["n_luis_mac"], agent("decision.proposed", RETRIES))
    new = post_draft(fleet.homes["n_luis_mac"], agent("decision.proposed", RETRIES))
    sync(fleet, "n_luis_mac", "n_ana_mac")
    sign_on(fleet, "n_luis_mac", "decision.rejected", {"proposal": decision}, "p_luis")
    sign_on(fleet, "n_ana_mac", "decision.rejected", {"proposal": decision}, "p_bea")
    sync(fleet, "n_ana_mac", "n_luis_mac")
    (item,) = [i for i in inbox(fleet, "p_luis")["items"] if i["kind"] == "conflict"]
    assert "resolution" not in item and item["actions"] == []
    refused = act(fleet, "decision.superseded", {"original": decision, "by": new})
    assert refused.status_code == 409
    assert "cannot supersede" in refused.json()["detail"]
    view = decision_view(fleet, decision)
    assert (view["actions"], view["resolution"]) == ([], None)


def test_a_queue_conflict_is_resolved_by_confirming_one_of_its_queues(fleet: Fleet) -> None:
    luis = fleet.homes["n_luis_mac"]
    with fleet.node("n_luis_mac") as node:
        second = fleet.team.task(node.store, fleet.initiative, "Second")
    tasks = [fleet.task, second]
    proposal = post_draft(
        luis, system("queue.proposed", {"person": "p_ana", "tasks": tasks, "basis": basis(fleet)})
    )
    sync(fleet, "n_luis_mac", "n_ana_mac")
    # A confirmation lists the proposal's tasks, each once.
    refused = act(fleet, "queue.confirmed", {"proposal": proposal, "tasks": [fleet.task]})
    assert refused.status_code == 422, refused.text
    by_ana = sign_on(
        fleet, "n_ana_mac", "queue.confirmed", {"proposal": proposal, "tasks": tasks}, "p_ana"
    )
    by_bea = sign_on(
        fleet,
        "n_luis_mac",
        "queue.confirmed",
        {"proposal": proposal, "tasks": tasks[::-1]},
        "p_bea",
    )
    sync(fleet, "n_ana_mac", "n_luis_mac")

    assert subjects(fleet, "p_ana") == []  # the owner is a dev; conflicts go to deciders
    (item,) = inbox(fleet, "p_luis")["items"]
    assert (item["conflict"], item["subject"], item["resolution"], item["actions"]) == (
        "queue_concurrent",
        "p_ana",
        "queue.confirmed",
        ["queue.confirmed"],
    )
    shown = {e["id"]: e for e in item["conflict_events"]}
    assert set(shown) == {by_ana, by_bea}
    assert shown[by_ana]["data"]["tasks"] == tasks
    assert shown[by_bea]["titles"] == {fleet.task: "Task", second: "Second"}

    # p_luis keeps p_bea's order with a confirmation that has both in its history.
    response = act(fleet, "queue.confirmed", shown[by_bea]["data"])
    assert response.status_code == 201, response.text
    draft = response.json()["draft"]
    assert draft["context"]["task_titles"] == {fleet.task: "Task", second: "Second"}
    (item,) = inbox(fleet, "p_luis")["items"]
    assert item["drafts"] == [
        {"id": draft["id"], "short": draft["short"], "type": "queue.confirmed"}
    ]
    assert act(fleet, "queue.confirmed", shown[by_ana]["data"]).status_code == 409
    sign_on(fleet, "n_luis_mac", "queue.confirmed", draft["data"], "p_luis")
    assert inbox(fleet, "p_luis")["items"] == []


def test_role_and_gate_conflicts_say_that_no_event_resolves_them(fleet: Fleet) -> None:
    luis = fleet.homes["n_luis_mac"]
    signal = post_draft(luis, agent("signal.raised", {"severity": 1, "reason": "x", "anchors": []}))
    with fleet.node("n_luis_mac") as node:
        gate = fleet.team.submit(
            node.store, "gate.configured", {"point": "merge", "rules": [], "strict": False}
        )["id"]
    sync(fleet, "n_luis_mac", "n_ana_mac")
    # p_luis revokes p_bea's decider role while p_bea, on another node, uses it.
    revoked = sign_on(
        fleet,
        "n_luis_mac",
        "role.revoked",
        {"person": "p_bea", "role": "decider", "scope": "team"},
        "p_luis",
    )
    used = sign_on(
        fleet, "n_ana_mac", "signal.handled", {"signal": signal, "action": "retried"}, "p_bea"
    )
    sync(fleet, "n_ana_mac", "n_luis_mac")
    # Two evaluations of the same inputs with different results.
    inputs = {
        "gate": gate,
        "target": {"kind": "pr", "repo": "github.com/acme/api", "number": 7},
        "commit": "c1",
        "scanner_version": "s1",
        "index_hash": "h1",
        "rule_versions": [],
        "violations": [],
    }
    evaluations = [
        post_draft(luis, system("gate.evaluated", {**inputs, "result": result}))
        for result in ("passed", "failed")
    ]

    items = {i["conflict"]: i for i in inbox(fleet, "p_luis")["items"]}
    assert set(items) == {"role_revoked_concurrently", "gate_disputed"}
    role = items["role_revoked_concurrently"]
    assert role["subject"] == "p_bea"
    shown = {e["id"]: e for e in role["conflict_events"]}
    assert (shown[revoked]["type"], shown[used]["type"]) == ("role.revoked", "signal.handled")
    assert shown[used]["actor"] == {"kind": "person", "person": "p_bea"}
    disputed = items["gate_disputed"]
    assert disputed["subject"] == gate
    results = {e["id"]: e["data"]["result"] for e in disputed["conflict_events"]}
    assert results == dict(zip(evaluations, ("passed", "failed"), strict=True))
    for item in items.values():
        assert "resolution" not in item
        assert item["actions"] == [] and item["drafts"] == []
    for person in ("p_bea", "p_ana", "p_dora", "p_cruz"):  # p_bea is no longer a decider
        assert subjects(fleet, person) == []


def test_dependency_proposals_of_one_proposer_fold_into_one_item_acted_on_by_lists(
    fleet: Fleet,
) -> None:
    luis = fleet.homes["n_luis_mac"]
    with fleet.node("n_luis_mac") as node:
        second = fleet.team.task(node.store, fleet.initiative, "Second")
        third = fleet.team.task(node.store, fleet.initiative, "Third")

    def depends(source: str, target: str) -> str:
        data = {"from": source, "to": target, "origin": "declared", "anchors": []}
        return post_draft(luis, agent("dependency.proposed", data))

    proposals = [depends(second, fleet.task), depends(third, fleet.task), depends(third, second)]
    [group] = [i for i in inbox(fleet, "p_luis")["items"] if i["kind"].startswith("dependency")]
    assert (group["kind"], group["subject"]) == ("dependency_proposals", proposals[0])
    assert group["proposals"] == proposals
    assert group["actions"] == ["dependency.confirmed", "proposal.dismissed"]
    assert group["task_titles"] == {fleet.task: "Task", second: "Second", third: "Third"}
    assert {p: e["from"] for p, e in group["entities"].items()} == dict(
        zip(proposals, [second, third, third], strict=True)
    )
    assert subjects(fleet, "p_ana") == []  # a dev: not hers to confirm

    listed = sorted(proposals[:2])
    response = act(fleet, "dependency.confirmed", {"proposals": listed})
    assert response.status_code == 201, response.text
    context = response.json()["draft"]["context"]
    assert context["proposal_kind"] == "dependency"
    assert [(d["id"], d["from_title"], d["to_title"]) for d in context["listed"]] == [
        (p, {proposals[0]: "Second", proposals[1]: "Third"}[p], "Task") for p in listed
    ]
    [group] = [i for i in inbox(fleet, "p_luis")["items"] if i["kind"].startswith("dependency")]
    assert [d["type"] for d in group["drafts"]] == ["dependency.confirmed"]
    # One unsigned draft acts on a proposal at a time; a list acts on all it names.
    assert act(fleet, "proposal.dismissed", {"proposal": proposals[0]}).status_code == 409
    both = sorted([proposals[0], proposals[2]])
    assert act(fleet, "proposal.dismissed", {"proposals": both}).status_code == 409
    not_all = sorted([proposals[2], fleet.task])
    assert act(fleet, "dependency.confirmed", {"proposals": not_all}).status_code == 409
    assert act(fleet, "dependency.confirmed", {"proposals": proposals[2:]}).status_code == 422
    signed(fleet, response)

    items = [i for i in inbox(fleet, "p_luis")["items"] if i["kind"].startswith("dependency")]
    assert [(i["kind"], i["subject"]) for i in items] == [("dependency_proposal", proposals[2])]
    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
    assert [doc["dependencies"][p]["state"] for p in proposals] == [
        "confirmed",
        "confirmed",
        "proposed",
    ]
    assert doc["tasks"][third]["blocked_by"] == [fleet.task]


def test_queue_and_dependency_proposals_carry_their_actions_and_are_acted_on(
    fleet: Fleet,
) -> None:
    luis = fleet.homes["n_luis_mac"]
    with fleet.node("n_luis_mac") as node:
        second = fleet.team.task(node.store, fleet.initiative, "Second")
    tasks = [fleet.task, second]
    queue = post_draft(
        luis, system("queue.proposed", {"person": "p_luis", "tasks": tasks, "basis": basis(fleet)})
    )
    dependency = post_draft(
        luis,
        agent(
            "dependency.proposed",
            {"from": second, "to": fleet.task, "origin": "declared", "anchors": []},
        ),
    )
    offered = post_draft(
        luis, agent("task.proposed", {"initiative": fleet.initiative, "title": "R"})
    )
    items = {i["subject"]: i for i in inbox(fleet, "p_luis")["items"]}
    assert items[queue]["actions"] == ["proposal.dismissed", "queue.confirmed"]
    assert items[queue]["task_titles"] == {fleet.task: "Task", second: "Second"}
    assert items[dependency]["actions"] == ["dependency.confirmed", "proposal.dismissed"]
    assert items[dependency]["task_titles"] == {fleet.task: "Task", second: "Second"}
    assert items[offered]["actions"] == ["proposal.dismissed", "task.created"]
    # p_ana is a dev: the dependency is not hers to confirm (its item is not in her inbox).
    assert dependency not in subjects(fleet, "p_ana")

    # Reorder and confirm the queue; one draft per queue at a time.
    response = act(fleet, "queue.confirmed", {"proposal": queue, "tasks": tasks[::-1]})
    assert response.status_code == 201, response.text
    draft = response.json()["draft"]
    assert draft["context"]["task_titles"] == {fleet.task: "Task", second: "Second"}
    assert act(fleet, "proposal.dismissed", {"proposal": queue}).status_code == 409
    items = {i["subject"]: i for i in inbox(fleet, "p_luis")["items"]}
    assert [d["type"] for d in items[queue]["drafts"]] == ["queue.confirmed"]
    signed(fleet, response)

    # Dismiss the dependency and the task proposal; confirm the dependency later anyway.
    for subject in (dependency, offered):
        response = act(fleet, "proposal.dismissed", {"proposal": subject})
        kind = response.json()["draft"]["context"]["proposal_kind"]
        assert kind == ("dependency" if subject == dependency else "task_proposal")
        signed(fleet, response)
    assert subjects(fleet, "p_luis") == []
    assert act(fleet, "proposal.dismissed", {"proposal": dependency}).status_code == 409
    signed(fleet, act(fleet, "dependency.confirmed", {"proposal": dependency}))
    response = act(fleet, "dependency.withdrawn", {"dependency": dependency})
    assert response.status_code == 201, response.text
    assert response.json()["draft"]["context"]["dependency"] == {
        "from": second,
        "to": fleet.task,
        "from_title": "Second",
        "to_title": "Task",
        "origin": "declared",
        "state": "confirmed",
    }
    assert act(fleet, "proposal.dismissed", {"proposal": fleet.task}).status_code == 409
    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
    assert doc["queues"]["p_luis"]["tasks"] == tasks[::-1]
    assert doc["tasks"][second]["state"] == "blocked"
