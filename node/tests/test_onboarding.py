"""First run, invitations that can be sent again, and a passkey registered from a
request token in the web (P15.5).

`GET /api/onboarding` reads where a person is from the node's config, its drafts
and core's projection: nothing is stored, so leaving and coming back resumes the
step. Every step is drafted through the routes the web uses and signed with a
software passkey (nodekit); the terminal steps run the commands the page shows.
"""

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
from agatha_node import keyrequest
from agatha_node.access import issue_code
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.emit import wall_ms
from fastapi.testclient import TestClient
from nodekit import InvitePage, Page, Person, bare_remote
from test_members_api import TEAM, World

ORG = "org_acme"
PROJECT = "tm_payments"
ORIGIN = "http://localhost:7340"


class Clock:
    def __init__(self) -> None:
        self.now = 1_793_000_000_000

    def __call__(self) -> int:
        return self.now


def steps(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/onboarding")
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()
    return found


def states(client: TestClient) -> dict[str, str]:
    return {s["step"]: s["state"] for s in steps(client)["steps"]}


def sign_all(page: Page, person: Person) -> list[str]:
    signed = []
    while ready := [d for d in page.drafts() if d["ready"] and not d["blocked_by"]]:
        for draft in ready:
            response = page.sign(person, draft["id"])
            assert response.status_code == 201, response.text
            signed.append(str(draft["type"]))
    return signed


def cli(home: Home, capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    code = main(["--home", str(home.root), *argv])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    return captured.out


def test_first_run_resumes_at_each_step_until_a_first_signed_decision(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = Home(tmp_path / "h")
    out = cli(home, capsys, "init", "--node", "n_luis_mac")
    assert "agatha open start" in out
    client = TestClient(create_app(home))
    first = steps(client)
    assert first["hosted"] is False and first["current"] == "organization"
    assert [s["step"] for s in first["steps"]] == [
        "organization", "project", "repository", "passkey", "session", "decision",
    ]  # fmt: skip
    assert set(states(client).values()) == {"todo"}

    # 1. The organization: drafted from the page, then its passkey on the Register page.
    page = Page(client, issue_code(home, wall_ms()))
    response = client.post(
        "/api/organizations",
        json={
            "organization": ORG, "name": "Acme", "person": "p_luis",
            "log_remote": bare_remote(tmp_path / "org.git"), "origins": [ORIGIN],
        },
        headers=page.headers,
    )  # fmt: skip
    assert response.status_code == 201, response.text
    waiting = steps(client)["steps"][0]
    assert waiting == {
        "step": "organization", "state": "waiting", "organization": ORG, "page": "register",
    }  # fmt: skip
    luis = Person("p_luis")
    assert page.register(luis, ORG).status_code == 200
    assert steps(client)["steps"][0]["page"] == "sign"
    sign_all(page, luis)
    assert states(client)["organization"] == "done"
    assert steps(client)["current"] == "project"

    # 2. A project with its repository, a new log.
    response = client.post(
        f"/api/o/{ORG}/projects",
        json={
            "name": "Payments", "repos": ["github.com/acme/pay"],
            "log_remote": bare_remote(tmp_path / "pay.git"),
        },
        headers=page.headers,
    )  # fmt: skip
    assert response.status_code == 201, response.text
    assert states(client)["project"] == "waiting"
    sign_all(page, luis)
    found = {s["step"]: s for s in steps(client)["steps"]}
    assert found["project"]["state"] == "done" and found["project"]["project"] == PROJECT
    # The passkey that founded the organization signs in the project log too.
    assert found["passkey"]["state"] == "done" and found["passkey"]["person"] == "p_luis"
    assert found["repository"] == {
        "step": "repository", "state": "todo", "project": PROJECT,
        "repos": ["github.com/acme/pay"], "linked": [],
    }  # fmt: skip
    assert steps(client)["current"] == "repository"

    # 3. The checkout, linked with the command the page shows.
    checkout = tmp_path / "pay"
    checkout.mkdir()
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    cli(home, capsys, "repo", "link", "--team", PROJECT, "--path", str(checkout),
        "--repo", "github.com/acme/pay")  # fmt: skip
    found = {s["step"]: s for s in steps(client)["steps"]}
    assert found["repository"]["state"] == "done"
    assert found["repository"]["linked"] == [str(checkout.resolve())]
    assert steps(client)["current"] == "session"
    assert found["session"]["task"] is None  # no task yet: the page offers to create one

    # 5. A first task, then the agent session the page shows the command of.
    cli(home, capsys, "initiative", "create", "--team", PROJECT, "--title", "Payments v1",
        "--port", "1", "--no-open")  # fmt: skip
    sign_all(page, luis)
    [initiative] = steps(client)["steps"][4]["initiatives"]
    assert initiative["title"] == "Payments v1"
    cli(home, capsys, "task", "create", "--team", PROJECT, "--title", "Retry webhooks",
        "--initiative", initiative["id"], "--port", "1", "--no-open")  # fmt: skip
    sign_all(page, luis)
    task = steps(client)["steps"][4]["task"]
    assert task is not None
    out = cli(home, capsys, "session", "start", "--team", PROJECT, "--task", task,
              "--path", str(checkout))  # fmt: skip
    session = re.search(r"session (sha256:[0-9a-f]+) started", out)
    assert session is not None
    found = {s["step"]: s for s in steps(client)["steps"]}
    assert found["session"]["state"] == "done"
    assert found["session"]["sessions"] == [session.group(1)]
    assert steps(client)["current"] == "decision"

    # 6. The agent proposes a decision; the person signs it.
    token = home.load().api_token
    response = client.post(
        f"/api/t/{PROJECT}/agent/events",
        json={
            "type": "decision.proposed",
            "actor": {"kind": "agent", "tool": "claude-code"},
            "data": {
                "subject": "Retry with backoff", "scope": "team",
                "alternatives": ["Exponential", "Fixed"], "recommended": 0, "anchors": [],
            },
        },
        headers={"Authorization": f"Bearer {token}"},
    )  # fmt: skip
    assert response.status_code == 201, response.text
    proposal = response.json()["id"]
    assert states(client)["decision"] == "waiting"
    cli(home, capsys, "decision", "sign", proposal, "--choice", "0", "--team", PROJECT,
        "--port", "1", "--no-open")  # fmt: skip
    assert sign_all(page, luis) == ["decision.signed"]
    assert set(states(client).values()) == {"done"}
    assert steps(client)["current"] is None


def test_an_expired_invitation_is_sent_again_without_starting_over(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World(tmp_path, capsys)
    clock = Clock()
    client = TestClient(create_app(world.home, now_ms=clock))
    page = Page(client, issue_code(world.home, clock()))
    for type_, data in (
        ("person.added", {"person": "p_ana", "name": "Ana"}),
        ("role.granted", {"person": "p_ana", "role": "dev", "scope": "team"}),
    ):
        response = client.post(
            f"/api/t/{TEAM}/drafts", json={"type": type_, "data": data}, headers=page.headers
        )
        assert response.status_code == 201, response.text
    sign_all(page, world.luis)
    events = world.doc()["events"]

    def invite() -> str:
        response = client.post(
            f"/api/t/{TEAM}/invitations", json={"person": "p_ana"}, headers=page.headers
        )
        assert response.status_code == 201, response.text
        assert response.json()["state"] == "sent"
        return str(response.json()["url"].split("#c=")[1])

    def state() -> dict[str, Any]:
        response = client.get(f"/api/t/{TEAM}/invitations", headers=page.headers)
        assert response.status_code == 200, response.text
        [found] = response.json()["invitations"]
        assert found["person"] == "p_ana" and found["invited_by"] == "p_luis"
        return dict(found)

    assert client.get(f"/api/t/{TEAM}/invitations").status_code == 401
    stale = invite()
    assert state()["state"] == "sent"
    clock.now += 16 * 60 * 1000  # past the 15 minutes of a link
    assert state()["state"] == "expired"
    assert client.post("/api/web/invitation", json={"code": stale}).status_code == 401

    # Sent again: a new link; Ana is still a member with her role, nothing to sign again.
    fresh = invite()
    assert state()["state"] == "sent"
    assert page.drafts() == [] and world.doc()["events"] == events
    invited = InvitePage(client, fresh)
    # The page says what the passkey is for, and at which domain it works.
    assert invited.invitation["origin"] == ORIGIN
    assert invited.invitation["rp_id"] == "localhost"
    assert state()["state"] == "used"
    ana = Person("p_ana")
    assert invited.register(ana).status_code == 200
    assert sign_all(page, world.luis) == ["key.registered"]
    assert [k["key_class"] for k in world.member("p_ana")["keys"]] == ["presence"]


def test_a_request_token_is_registered_only_once_the_fingerprints_match(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World(tmp_path, capsys)
    page = world.page
    for type_, data in (
        ("person.added", {"person": "p_agatha_server", "name": "Agatha server"}),
        ("role.granted", {"person": "p_agatha_server", "role": "observer", "scope": "team"}),
    ):
        assert world.draft(type_, data).status_code == 201
    server = Person("p_agatha_server", device="temporary")
    request = keyrequest.KeyRequest(TEAM, "p_agatha_server", "k_agatha_server_0a1b2c3d",
                                    server.public_key())  # fmt: skip

    def post(token: str, matches: bool = False) -> Any:
        return world.client.post(
            f"/api/t/{TEAM}/key-requests",
            json={"token": token, "matches": matches},
            headers=page.headers,
        )

    assert world.client.post(f"/api/t/{TEAM}/key-requests", json={"token": "x"}).status_code == 401
    assert post("not a token").status_code == 422
    # The person may be added by a draft not signed yet: the admin signs both in order.
    checked = post(request.token)
    assert checked.status_code == 200, checked.text
    assert checked.json() == {
        "person": "p_agatha_server", "key": request.key,
        "fingerprint": request.fingerprint, "phrase": request.phrase, "registered": False,
    }  # fmt: skip
    assert [d["type"] for d in page.drafts()] == ["person.added", "role.granted"]

    # Another key for the same person: another fingerprint, nothing drafted.
    other = keyrequest.KeyRequest(TEAM, "p_agatha_server", "k_agatha_server_99999999",
                                  Person("p_mallory").public_key())  # fmt: skip
    assert post(other.token).json()["fingerprint"] != request.fingerprint
    assert len(page.drafts()) == 2

    made = post(request.token, matches=True)
    assert made.status_code == 200, made.text
    draft = made.json()["draft"]
    assert draft["type"] == "key.registered" and draft["person"] == "p_luis"
    assert draft["context"]["fingerprint"] == request.fingerprint
    assert post(request.token, matches=True).json()["draft"]["id"] == draft["id"]  # once
    assert sign_all(page, world.luis) == ["person.added", "role.granted", "key.registered"]
    assert post(request.token).json()["registered"] is True
    assert world.doc()["keys"][request.key]["person"] == "p_agatha_server"

    # Another team's token, or a person nobody added, is refused.
    elsewhere = keyrequest.KeyRequest("tm_other", "p_x", "k_x_0a1b2c3d", server.public_key())
    assert post(elsewhere.token).status_code == 409
    stranger = keyrequest.KeyRequest(TEAM, "p_x", "k_x_0a1b2c3d", server.public_key())
    assert "add them first" in post(stranger.token).json()["detail"]


def test_key_request_says_when_new_is_needed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    world = World(tmp_path, capsys)
    out = world.cli("key", "request", "--presence", "--port", "1", "--no-open")
    assert "--new" in out and "lost" in out
