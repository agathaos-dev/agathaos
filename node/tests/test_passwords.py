"""Username and password sign-in (decision a61640f5): reads and drafts, never signs."""

import sqlite3

import pytest
from agatha_node import passwords
from agatha_node.access import AccountSessions
from agatha_node.api import create_app
from agatha_node.config import Home
from agatha_node.team import TeamNode
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_hosted import HOSTED, TEAM, HostedTeam, draft, home, login, sign, team

__all__ = ["home", "team"]  # pytest fixtures of test_hosted

SECRET = "correct horse battery staple"
BOARD = f"/api/t/{TEAM}/board"


@pytest.fixture(autouse=True)
def cheap_scrypt(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(passwords, "SCRYPT_N", 2**4)


@pytest.fixture
def app(home: Home) -> FastAPI:
    logins = AccountSessions.open(home)
    app = create_app(home, logins=logins)
    passwords.add_routes(app, home, logins)
    return app


def browser(app: FastAPI) -> TestClient:
    return TestClient(app, base_url="https://testserver", headers={"origin": HOSTED})


def owner(app: FastAPI, team: HostedTeam, person: str = "p_luis") -> TestClient:
    client = browser(app)
    assert login(client, team.person(person)).status_code == 200
    return client


def put(client: TestClient, username: str = "luis", password: str = SECRET) -> int:
    body = {"username": username, "password": password}
    return client.put("/api/account/password", json=body).status_code


def enter(client: TestClient, username: str = "luis", password: str = SECRET) -> int:
    body = {"username": username, "password": password}
    return client.post("/api/login/password", json=body).status_code


def test_a_password_session_reads_and_drafts_but_only_a_passkey_signs(
    app: FastAPI, home: Home, team: HostedTeam
) -> None:
    luis = owner(app, team)
    assert put(luis, "Luis") == 200
    assert luis.get("/api/account/password").json() == {"username": "luis", "can_set": True}

    other = browser(app)
    assert enter(other) == 200
    assert other.get(BOARD).status_code == 200
    assert other.get("/api/account/password").json() == {"username": "luis", "can_set": False}
    assert put(other) == 403
    made = draft(other, "person.added", {"person": "p_dora", "name": "Dora"})
    assert sign(other, team.person("p_luis"), made["id"]).status_code == 201

    with sqlite3.connect(home.root / "sessions.db") as db:
        assert SECRET not in str(db.execute("SELECT * FROM account_passwords").fetchall())


def test_refusals_are_generic_and_rate_limited(app: FastAPI, team: HostedTeam) -> None:
    assert put(owner(app, team)) == 200
    ana = owner(app, team, "p_ana")
    assert put(ana, "LUIS") == 409
    assert put(ana, "ana", "short") == 422
    attacker = browser(app)
    assert enter(attacker, "nobody") == enter(attacker, password="guess") == 401
    for _ in range(passwords.MAX_FAILURES - 1):
        enter(attacker, password="guess")
    assert enter(attacker) == 429


def test_changing_the_password_or_revoking_the_passkey_ends_its_sessions(
    app: FastAPI, home: Home, team: HostedTeam
) -> None:
    luis = owner(app, team)
    assert put(luis) == 200
    other = browser(app)
    assert enter(other) == 200
    assert put(luis, password="a brand new password") == 200
    assert other.get(BOARD).status_code == 401
    assert luis.get(BOARD).status_code == 200

    assert enter(other, password="a brand new password") == 200
    with TeamNode(home, TEAM) as node:
        team.submit(node.store, "key.revoked", {"key": team.person("p_luis").key}, by="p_ana")
    assert other.get(BOARD).status_code == 401
    assert enter(other, password="a brand new password") == 401
