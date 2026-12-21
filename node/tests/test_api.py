"""HTTP API under /api/t/{team}, with FastAPI's TestClient (no network)."""

import json
from pathlib import Path
from typing import Any

import pytest
from agatha_node.api import create_app
from agatha_node.team import TeamNode
from fastapi.testclient import TestClient
from nodekit import Fleet, found_team


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path)


@pytest.fixture
def client(fleet: Fleet) -> TestClient:
    return TestClient(create_app(fleet.homes["n_luis_mac"]))


@pytest.fixture
def auth(fleet: Fleet) -> dict[str, str]:
    token = fleet.homes["n_luis_mac"].load().api_token
    return {"Authorization": f"Bearer {token}"}


def agent_draft(type_: str, data: dict[str, Any], **actor: str) -> dict[str, Any]:
    return {"type": type_, "actor": {"kind": "agent", "tool": "claude-code", **actor}, "data": data}


def test_node_info_and_state_summary(client: TestClient, fleet: Fleet) -> None:
    info = client.get("/api").json()
    assert info["node"] == "n_luis_mac" and info["teams"] == ["tm_test"]
    state = client.get("/api/t/tm_test/state").json()
    assert state["team"]["id"] == "tm_test"
    assert state["tasks_by_state"] == {"open": [fleet.task]}
    assert state["initiatives"][fleet.initiative]["state"] == "open"
    assert client.get("/api/t/tm_other/state").status_code == 404


def test_agent_drafts_are_signed_by_the_node(
    client: TestClient, fleet: Fleet, auth: dict[str, str]
) -> None:
    draft = agent_draft("session.started", {"task": fleet.task, "trace_level": 2})
    assert client.post("/api/t/tm_test/agent/events", json=draft).status_code == 401
    response = client.post("/api/t/tm_test/agent/events", json=draft, headers=auth)
    assert response.status_code == 201, response.text
    session = response.json()["id"]
    task = client.get(f"/api/t/tm_test/tasks/{fleet.task}").json()
    assert task["task"]["state"] == "in_progress"
    assert task["sessions"][session]["actor"] == {
        "kind": "agent",
        "person": "p_luis",
        "tool": "claude-code",
    }
    assert client.get("/api/t/tm_test/tasks/sha256:" + "0" * 64).status_code == 404


@pytest.mark.parametrize(
    "draft",
    [
        agent_draft("decision.signed", {"proposal": "x", "choice": 0}),
        agent_draft("queue.confirmed", {"proposal": "x", "tasks": []}),
        agent_draft("role.granted", {"person": "p_x", "role": "admin", "scope": "team"}),
        agent_draft("key.registered", {}),
        # Organizations and projects (invariant 5): created by persons only.
        agent_draft(
            "organization.created",
            {"name": "Acme", "webauthn_origins": ["http://localhost:7340"]},
        ),
        agent_draft(
            "project.created",
            {"project": "tm_x", "name": "X", "repos": ["github.com/acme/x"], "log": "acme/x"},
        ),
        agent_draft(
            "team.organization_set",
            {"organization": "org_acme", "project_event": "sha256:" + "0" * 64},
        ),
        {"type": "task.created", "actor": {"kind": "person", "person": "p_luis"}, "data": {}},
        {"type": "decision.superseded", "actor": {"kind": "system", "source": "x"}, "data": {}},
        agent_draft("no.such.type", {}),
        agent_draft("signal.raised", {"severity": 1, "reason": "r", "anchors": []}, person="p_ana"),
    ],
)
def test_person_only_types_and_other_identities_are_refused(
    client: TestClient, fleet: Fleet, auth: dict[str, str], draft: dict[str, Any]
) -> None:
    with TeamNode(fleet.homes["n_luis_mac"], "tm_test") as node:
        before = len(node.store)
    response = client.post("/api/t/tm_test/agent/events", json=draft, headers=auth)
    assert response.status_code == 403, response.text
    with TeamNode(fleet.homes["n_luis_mac"], "tm_test") as node:
        assert len(node.store) == before


def test_malformed_agent_drafts(client: TestClient, auth: dict[str, str]) -> None:
    url = "/api/t/tm_test/agent/events"
    assert client.post(url, content=b"{", headers=auth).status_code == 422
    assert client.post(url, json={"type": "step.recorded"}, headers=auth).status_code == 422
    bad = agent_draft("signal.raised", {"severity": 1, "reason": "r", "anchors": [], "x": 1.5})
    assert client.post(url, json=bad, headers=auth).status_code == 422
    # Missing data field: signed, stored as invalid, reported.
    missing = agent_draft("signal.raised", {"severity": 1, "anchors": []})
    response = client.post(url, json=missing, headers=auth)
    assert response.status_code == 422 and response.json()["status"] == "invalid"


def test_signed_events_are_stored_as_received(
    client: TestClient, fleet: Fleet, auth: dict[str, str]
) -> None:
    with TeamNode(fleet.homes["n_luis_mac"], "tm_test") as node:
        event = fleet.team.sign(
            node.store, "task.created", {"initiative": fleet.initiative, "title": "Two"}
        )
    url = "/api/t/tm_test/events"
    assert client.post(url, json=event).status_code == 401
    response = client.post(url, json=event, headers=auth)
    assert response.status_code == 201 and response.json()["status"] == "valid"
    assert client.post(url, json=event, headers=auth).json()["duplicate"] is True
    state = client.get("/api/t/tm_test/state").json()
    assert sorted(state["tasks_by_state"]["open"]) == sorted([fleet.task, event["id"]])
    tampered = {**event, "data": {**event["data"], "title": "Changed"}}
    response = client.post(url, json=tampered, headers=auth)
    assert response.status_code == 422 and response.json()["reason"] == "id_mismatch"
    orphan = {**event, "parents": ["sha256:" + "1" * 64]}
    from agatha_core.ids import compute_id

    orphan["id"] = compute_id(orphan)
    assert client.post(url, json=orphan, headers=auth).status_code == 202
    assert client.post(url, content=b"not json", headers=auth).status_code == 422


def test_invalid_events_are_stored_and_listed(
    client: TestClient, fleet: Fleet, auth: dict[str, str]
) -> None:
    # SPEC section 8: "Invalid events are stored and listed, never deleted or rewritten."
    url = "/api/t/tm_test/invalid"
    assert client.get(url).json() == {"events": []}
    with TeamNode(fleet.homes["n_luis_mac"], "tm_test") as node:
        event = fleet.team.sign(
            node.store, "task.created", {"initiative": fleet.initiative, "title": "Two"}
        )
    tampered = {**event, "data": {**event["data"], "title": "Changed"}}
    assert client.post("/api/t/tm_test/events", json=tampered, headers=auth).status_code == 422
    assert client.post("/api/t/tm_test/events", json=event, headers=auth).status_code == 201
    assert client.post("/api/t/tm_test/events", content=b"[]", headers=auth).status_code == 422
    listed = client.get(url).json()["events"]
    assert [(e["id"], e["type"], e["reason"]) for e in listed] == [
        (tampered["id"], "task.created", "id_mismatch"),
        (None, None, "envelope_invalid"),
    ]
    assert listed[0]["seq"] < listed[1]["seq"]  # in arrival order
    assert listed[0]["detail"] == "id does not match canonical body"
    remote = TestClient(create_app(fleet.homes["n_luis_mac"]), client=("10.1.2.3", 5555))
    assert remote.get(url).status_code == 401
    assert client.get("/api/t/tm_other/invalid").status_code == 404


def test_reads_from_outside_need_the_token(fleet: Fleet, auth: dict[str, str]) -> None:
    remote = TestClient(create_app(fleet.homes["n_luis_mac"]), client=("10.1.2.3", 5555))
    assert remote.get("/api/t/tm_test/state").status_code == 401
    assert remote.get("/api/t/tm_test/state", headers=auth).status_code == 200
    local = TestClient(create_app(fleet.homes["n_luis_mac"]), client=("127.0.0.1", 5555))
    assert local.get("/api/t/tm_test/state").status_code == 200


def test_passkey_routes_need_a_token(client: TestClient, auth: dict[str, str]) -> None:
    for path in ("register/options", "register/verify", "sign/options"):
        assert client.post(f"/api/t/tm_test/webauthn/{path}").status_code == 401
    response = client.post("/api/t/tm_test/webauthn/register/options", headers=auth)
    assert response.status_code == 200  # test_passkeys.py covers the flow


def test_decisions_queues_and_history(
    client: TestClient, fleet: Fleet, auth: dict[str, str]
) -> None:
    anchor = {
        "kind": "file",
        "repo": "github.com/acme/api",
        "path": "src/limiter.py",
        "commit": "abc",
    }
    proposal = agent_draft(
        "decision.proposed",
        {
            "subject": "Rate limiter algorithm",
            "alternatives": ["token bucket", "sliding window"],
            "recommended": 0,
            "scope": "team",
            "anchors": [anchor],
        },
    )
    response = client.post("/api/t/tm_test/agent/events", json=proposal, headers=auth)
    assert response.status_code == 201, response.text
    decision_id = response.json()["id"]
    decision = client.get(f"/api/t/tm_test/decisions/{decision_id}").json()
    assert decision["decision"]["state"] == "proposed"
    assert client.get("/api/t/tm_test/decisions/sha256:" + "2" * 64).status_code == 404

    queue = client.get("/api/t/tm_test/queue/p_luis").json()
    assert queue == {"person": "p_luis", "queue": None, "unconfirmed_proposals": {}}
    assert client.get("/api/t/tm_test/queue/p_nobody").status_code == 404

    found = client.get(
        "/api/t/tm_test/history",
        params={"anchor": json.dumps({"repo": "github.com/acme/api", "path": "src/limiter.py"})},
    ).json()
    assert [e["id"] for e in found["events"]] == [decision_id]
    none = client.get("/api/t/tm_test/history", params={"anchor": json.dumps({"path": "x"})})
    assert none.json()["events"] == []
    assert client.get("/api/t/tm_test/history", params={"anchor": "[]"}).status_code == 422
