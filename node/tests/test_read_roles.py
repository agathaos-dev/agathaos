"""Role-scoped reads on a hosted node (phase 10; SPEC section 3, decision 63cad4c5):
a person with only `client` reads no separable content through any endpoint, and an
`observer` reads the scope's.

The node of p_luis (admin, with its encryption key) is hosted at the team's origin;
p_cara (client) and p_olga (observer) sign in with their passkeys.
"""

from pathlib import Path

import pytest
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.validate import Status
from agatha_node import drafts
from agatha_node.api import create_app
from agatha_node.config import Home
from fastapi.testclient import TestClient
from nodekit import ORIGIN, Fleet, found_team

BRIEF = "Brief: retry with backoff, three times at most."
RATIONALE = "Rationale: fixed backoff synchronizes clients."


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"}, encryption=True)
    home = fleet.homes["n_luis_mac"]
    luis = fleet.team.people["p_luis"]
    with fleet.node("n_luis_mac") as node:
        fleet.team.add_person(node.store, "p_cara", roles=("client",))
        fleet.team.add_person(node.store, "p_olga", roles=("observer",))
        node.refresh()
        for type_, data, text in (
            ("task.created", {"initiative": fleet.initiative, "title": "Retries"}, BRIEF),
            (
                "decision.proposed",
                {
                    "subject": "Backoff",
                    "alternatives": ["exponential", "fixed"],
                    "recommended": 0,
                    "scope": "team",
                    "anchors": [],
                },
                RATIONALE,
            ),
        ):
            draft = node.draft(type_, data, brief=text)
            assert draft.id is not None
            event = drafts.signed_event(draft, luis.authenticator.signature_for(draft.id, luis.key))
            assert node.submit(event).status is Status.VALID
            drafts.remove(home, draft)
        node.refresh()
    config = home.load()
    config.hosted = ORIGIN
    home.save(config)
    return fleet


def signed_in(home: Home, fleet: Fleet, person: str) -> TestClient:
    client = TestClient(create_app(home), base_url="http://localhost:7340")
    client.headers["origin"] = ORIGIN
    who = fleet.team.people[person]
    options = client.post(f"/api/t/{fleet.team.team}/login/options").json()
    auth, client_data, sig = who.authenticator.assert_challenge(
        b64url_decode(options["publicKey"]["challenge"])
    )
    response = client.post(
        f"/api/t/{fleet.team.team}/login",
        json={
            "credential_id": b64url_encode(who.credential),
            "client": b64url_encode(client_data),
            "authenticator": b64url_encode(auth),
            "signature": b64url_encode(sig),
        },
    )
    assert response.status_code == 200, response.text
    return client


def answers(client: TestClient, fleet: Fleet, person: str) -> dict[str, str]:
    """Every read route of the team, with the ids the state names."""
    team = fleet.team.team
    state = client.get(f"/api/t/{team}/state").json()
    tasks = [t for ts in state["tasks_by_state"].values() for t in ts]
    board = client.get(f"/api/t/{team}/board").json()
    assert board
    paths = [
        "/api",
        "/api/drafts",
        f"/api/t/{team}/state",
        f"/api/t/{team}/board",
        f"/api/t/{team}/members",
        f"/api/t/{team}/gates",
        f"/api/t/{team}/invalid",
        f"/api/t/{team}/queue/{person}",
        f"/api/t/{team}/inbox/{person}",
        f"/api/t/{team}/initiatives/{fleet.initiative}",
        *(f"/api/t/{team}/tasks/{t}" for t in tasks),
    ]
    with fleet.node("n_luis_mac") as node:
        decisions = list(node.refresh().doc["decisions"])
    paths += [f"/api/t/{team}/decisions/{d}" for d in decisions]
    found = {}
    for path in paths:
        response = client.get(path)
        assert response.status_code == 200, (path, response.text)
        found[path] = response.text
    return found


def test_a_client_reads_no_separable_content_through_any_endpoint(fleet: Fleet) -> None:
    home = fleet.homes["n_luis_mac"]
    found = answers(signed_in(home, fleet, "p_cara"), fleet, "p_cara")
    leaks = [path for path, text in found.items() if BRIEF in text or RATIONALE in text]
    assert leaks == []
    assert any("Retries" in text for text in found.values())  # titles are not separable


def test_an_observer_reads_the_scopes_separable_content(fleet: Fleet) -> None:
    home = fleet.homes["n_luis_mac"]
    found = answers(signed_in(home, fleet, "p_olga"), fleet, "p_olga")
    assert any(BRIEF in text for path, text in found.items() if "/tasks/" in path)
    assert any(RATIONALE in text for path, text in found.items() if "/decisions/" in path)
