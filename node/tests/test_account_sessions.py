"""Account sessions apart from signing (decisions 5f7c3535 and ec1fecee, record 0160).

A node keeps each account session as the digest of an opaque token, in a
node-wide table: it survives a restart, reaches every tab that carries its
cookie, slides for 30 days of use, is listed and revoked from Settings, and ends
at once when the log revokes its person's key or role. A hosted node opens one
at a passkey sign-in; a local node once, from the entry code `agatha open`
prints. A session never signs: a person event still takes a passkey assertion
over that event.
"""

import sqlite3
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_encode
from agatha_core.validate import Status
from agatha_node.access import ACCOUNT_TTL_MS, AccountSessions, Login, issue_code, wall_ms
from agatha_node.api import create_app
from agatha_node.config import Home
from agatha_node.login import COOKIE
from agatha_node.team import DATABASE_URL, STORES, TeamNode
from fastapi.testclient import TestClient
from nodekit import T0
from pgkit import fresh_database, postgres_url
from test_hosted import HOSTED, TEAM, HostedTeam, draft, home, login, sign, team

__all__ = ["home", "team"]  # pytest fixtures of test_hosted

DAY_MS = 24 * 60 * 60 * 1000


class Clock:
    def __init__(self) -> None:
        self.ms = T0

    def __call__(self) -> int:
        return self.ms


def client_on(home: Home, clock: Clock | None = None, agent: str = "testclient") -> TestClient:
    """A browser of the hosted node, served by a node process of its own."""
    logins = AccountSessions.open(home, now_ms=clock or Clock())
    client = TestClient(create_app(home, logins=logins), base_url="https://testserver")
    client.headers.update({"origin": HOSTED, "user-agent": agent})
    return client


def signed_in_on(home: Home, team: HostedTeam, person: str, **kw: object) -> TestClient:
    client = client_on(home, **kw)  # type: ignore[arg-type]
    response = login(client, team.person(person))
    assert response.status_code == 200, response.text
    return client


def board(client: TestClient) -> int:
    return client.get(f"/api/t/{TEAM}/board").status_code


def test_a_session_survives_a_restart_and_only_its_digest_is_stored(
    home: Home, team: HostedTeam
) -> None:
    before = signed_in_on(home, team, "p_luis")
    token = before.cookies[COOKIE]
    assert board(before) == 200
    restarted = client_on(home)  # a new process: nothing kept in memory
    restarted.cookies.set(COOKIE, token)
    assert board(restarted) == 200
    with sqlite3.connect(home.root / "sessions.db") as db:
        rows = db.execute("SELECT * FROM account_sessions").fetchall()
    assert len(rows) == 1 and token not in str(rows)
    assert (home.root / "sessions.db").stat().st_mode & 0o077 == 0


def test_a_second_tab_is_signed_in(home: Home, team: HostedTeam) -> None:
    first = signed_in_on(home, team, "p_luis")
    second = client_on(home)  # another tab of the same browser sends the same cookie
    assert board(second) == 401
    second.cookies.set(COOKIE, first.cookies[COOKIE])
    assert board(second) == 200
    assert second.get("/api").json()["persons"] == {TEAM: "p_luis"}


def local(home: Home) -> Home:
    config = home.load()
    config.hosted = None
    home.save(config)
    return home


def entered(home: Home) -> str:
    """The cookie a browser gets once for the entry code `agatha open` printed."""
    client = TestClient(create_app(home))
    response = client.post("/api/web/session", json={"code": issue_code(home, wall_ms())})
    assert response.status_code == 200, response.text
    assert "HttpOnly" in response.headers["set-cookie"]
    return str(response.cookies[COOKIE])


def test_a_local_node_is_entered_once_for_every_tab_and_restart(home: Home) -> None:
    token = entered(local(home))
    for _ in range(2):  # two tabs, each of a node process of its own (a restart)
        tab = TestClient(create_app(home))
        assert tab.get("/api/drafts").status_code == 401  # no cookie: no session
        assert tab.get("/api").json()["signed_in"] is False
        tab.cookies.set(COOKIE, token)
        assert tab.get("/api/drafts").status_code == 200
        assert tab.get("/api").json()["signed_in"] is True
    [listed] = tab.get("/api/account/sessions").json()["sessions"]
    assert listed["current"] and listed["logins"] == []
    # A write with the cookie from another site, or another port of localhost, is refused.
    for origin in ("https://attacker.example", "http://localhost:3000"):
        refused = tab.delete("/api/drafts/x", headers={"origin": origin})
        assert refused.status_code == 403, origin
    own = tab.delete("/api/drafts/x", headers={"origin": "http://testserver"})
    assert own.status_code == 404  # reached the route: no such draft
    assert tab.delete(f"/api/account/sessions/{listed['id']}").status_code == 200
    assert tab.get("/api/drafts").status_code == 401


def test_revoking_the_node_persons_roles_ends_the_local_session(
    home: Home, team: HostedTeam
) -> None:
    token = entered(local(home))
    tab = TestClient(create_app(home))
    tab.cookies.set(COOKIE, token)
    assert tab.get("/api/drafts").status_code == 200
    with TeamNode(home, TEAM) as node:
        team.submit(
            node.store, "role.revoked", {"person": "p_server", "role": "observer", "scope": "team"}
        )
    assert tab.get("/api/drafts").status_code == 401
    with sqlite3.connect(home.root / "sessions.db") as db:
        assert db.execute("SELECT count(*) FROM account_sessions").fetchone() == (0,)


def test_a_hosted_node_opens_no_session_from_an_entry_code(home: Home) -> None:
    client = client_on(home)
    response = client.post("/api/web/session", json={"code": issue_code(home, T0)})
    assert response.status_code == 403


def test_a_session_slides_and_ends_after_thirty_days_without_use(
    home: Home, team: HostedTeam
) -> None:
    clock = Clock()
    client = signed_in_on(home, team, "p_luis", clock=clock)
    assert ACCOUNT_TTL_MS == 30 * DAY_MS
    for _ in range(4):  # used every 25 days: a hundred days signed in
        clock.ms += 25 * DAY_MS
        response = client.get(f"/api/t/{TEAM}/board")
        assert response.status_code == 200
        # The cookie slides with the session.
        assert f"Max-Age={ACCOUNT_TTL_MS // 1000}" in response.headers["set-cookie"]
    clock.ms += ACCOUNT_TTL_MS
    assert board(client) == 401
    clock.ms -= ACCOUNT_TTL_MS
    assert board(client) == 401  # an expired session is gone for good


def test_revoking_the_key_ends_the_session(home: Home, team: HostedTeam) -> None:
    ana = signed_in_on(home, team, "p_ana")
    luis = signed_in_on(home, team, "p_luis")
    assert board(ana) == 200
    with TeamNode(home, TEAM) as node:
        team.submit(node.store, "key.revoked", {"key": team.person("p_ana").key})
    assert board(ana) == 401  # at once, on the next request
    assert board(luis) == 200
    with sqlite3.connect(home.root / "sessions.db") as db:
        assert db.execute("SELECT count(*) FROM account_sessions").fetchone() == (1,)


def test_revoking_the_last_role_ends_the_session(home: Home, team: HostedTeam) -> None:
    cruz = signed_in_on(home, team, "p_cruz")
    assert board(cruz) == 200
    with TeamNode(home, TEAM) as node:
        team.submit(
            node.store, "role.revoked", {"person": "p_cruz", "role": "dev", "scope": "team"}
        )
    assert board(cruz) == 401


def test_settings_lists_and_revokes_the_signed_in_devices(home: Home, team: HostedTeam) -> None:
    laptop = signed_in_on(home, team, "p_luis", agent="Laptop browser")
    phone = signed_in_on(home, team, "p_luis", agent="Phone browser")
    ana = signed_in_on(home, team, "p_ana", agent="Ana's browser")
    assert client_on(home).get("/api/account/sessions").status_code == 401

    listed = laptop.get("/api/account/sessions").json()["sessions"]
    assert sorted(s["device"] for s in listed) == ["Laptop browser", "Phone browser"]
    [current] = [s for s in listed if s["current"]]
    assert current["device"] == "Laptop browser"
    assert current["logins"] == [
        {"team": TEAM, "person": "p_luis", "key": team.person("p_luis").key, "password": False}
    ]
    assert current["expires_ms"] == current["used_ms"] + ACCOUNT_TTL_MS
    [other] = [s for s in listed if not s["current"]]

    [ana_session] = ana.get("/api/account/sessions").json()["sessions"]
    assert laptop.delete(f"/api/account/sessions/{ana_session['id']}").status_code == 404
    assert board(ana) == 200
    foreign = laptop.delete(
        f"/api/account/sessions/{other['id']}", headers={"origin": "https://attacker.example"}
    )
    assert foreign.status_code == 403  # a write with the cookie comes from the hosted origin

    assert laptop.delete(f"/api/account/sessions/{other['id']}").status_code == 200
    assert board(phone) == 401
    assert [s["device"] for s in laptop.get("/api/account/sessions").json()["sessions"]] == [
        "Laptop browser"
    ]
    assert laptop.post("/api/logout").status_code == 200
    assert board(laptop) == 401


def test_a_session_signs_no_person_event(home: Home, team: HostedTeam) -> None:
    luis = team.person("p_luis")
    client = signed_in_on(home, team, "p_luis")
    with TeamNode(home, TEAM) as node:
        before = len(node.store.valid_events())
    # No route turns a session into an event: stored events and agent drafts need the
    # API token, and a draft is not an event.
    assert client.post(f"/api/t/{TEAM}/events", content=b"{}").status_code == 401
    agent = {"type": "signal.raised", "actor": {"kind": "agent", "tool": "x"}, "data": {}}
    assert client.post(f"/api/t/{TEAM}/agent/events", json=agent).status_code == 401
    made = draft(client, "person.added", {"person": "p_dora", "name": "Dora"})
    # A signature that is not the passkey's assertion over this event is refused.
    forged = client.post(
        f"/api/drafts/{made['id']}/signature",
        json={
            "credential_id": b64url_encode(luis.credential),
            "client": b64url_encode(b"{}"),
            "authenticator": b64url_encode(b"\0" * 37),
            "signature": b64url_encode(b"\0" * 64),
        },
    )
    assert forged.status_code != 201
    with TeamNode(home, TEAM) as node:
        assert len(node.store.valid_events()) == before
        assert all(e["id"] != made["id"] for e in node.store.valid_events())
    # Only the passkey's assertion over the event decides.
    assert sign(client, luis, made["id"]).status_code == 201
    with TeamNode(home, TEAM) as node:
        [stored] = [r for r in node.store.rows(Status.VALID) if r.id == made["id"]]
        assert stored.event is not None and stored.event["signature"]["scheme"] == "webauthn-es256"


@pytest.fixture(scope="module")
def pg_server() -> Iterator[str]:
    with postgres_url() as url:
        yield url


def test_sessions_are_kept_in_postgres_on_a_server(pg_server: str) -> None:
    import psycopg

    pg_url = fresh_database(pg_server)
    clock = Clock()
    login_ = Login(TEAM, "p_luis", "k_1")
    first = AccountSessions.open(Home(Path("/unused")), pg_url, now_ms=clock)
    token = first.mint(login_, device="browser")
    second = AccountSessions.open(Home(Path("/unused")), pg_url, now_ms=clock)
    assert second.get(token, TEAM) == login_
    clock.ms += ACCOUNT_TTL_MS
    assert second.all(token) == ()
    with psycopg.connect(pg_url) as conn:
        assert conn.execute("SELECT count(*) FROM agatha_node.account_sessions").fetchone() == (0,)


def test_a_session_reads_the_logs_outside_the_sessions_lock(pg_server: str) -> None:
    # Checking a session against the logs is the slow part of a signed-in request:
    # another session's request does not wait for it (docs/decisions/0182). On
    # Postgres, every use shares one connection instead of connecting.
    import psycopg

    pg_url = fresh_database(pg_server)
    sessions = AccountSessions.open(Home(Path("/unused")), pg_url)
    slow, quick = Login(TEAM, "p_luis", "k_1"), Login(TEAM, "p_ana", "k_2")
    slow_token, quick_token = sessions.mint(slow), sessions.mint(quick)
    reading, release = threading.Event(), threading.Event()

    def check(found: Login) -> bool:
        if found == slow:
            reading.set()
            assert release.wait(10)
        return True

    sessions.check = check
    result: list[tuple[Login, ...]] = []
    thread = threading.Thread(target=lambda: result.append(sessions.all(slow_token)))
    thread.start()
    assert reading.wait(10)
    quick_result: list[tuple[Login, ...]] = []
    other = threading.Thread(target=lambda: quick_result.append(sessions.all(quick_token)))
    other.start()
    other.join(timeout=5)
    answered = list(quick_result)  # while the slow check still runs
    release.set()
    thread.join()
    other.join()
    assert answered == [(quick,)]
    assert result == [(slow,)]
    with psycopg.connect(pg_url) as conn:
        backends = conn.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()"
        ).fetchone()
    assert backends == (2,)  # the sessions' one connection, and this one


def test_a_login_another_request_removed_stays_removed(pg_server: str) -> None:
    pg_url = fresh_database(pg_server)
    sessions = AccountSessions.open(Home(Path("/unused")), pg_url)
    kept, revoked = Login(TEAM, "p_luis", "k_1"), Login("tm_other", "p_luis", "k_1")
    token = sessions.mint(kept, revoked)
    reading, release = threading.Event(), threading.Event()
    first = [True]

    def check(found: Login) -> bool:
        if found == revoked and first[0]:  # the first request still sees it standing
            first[0] = False
            reading.set()
            assert release.wait(10)
            return True
        return found != revoked

    sessions.check = check
    result: list[tuple[Login, ...]] = []
    thread = threading.Thread(target=lambda: result.append(sessions.all(token)))
    thread.start()
    assert reading.wait(10)
    assert sessions.all(token) == (kept,)  # a second request drops the revoked login
    release.set()
    thread.join()
    assert result == [(kept,)]
    assert sessions.all(token) == (kept,)


@pytest.fixture
def on_postgres(pg_server: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The server's logs and sessions in Postgres (listed before `home`, which joins)."""
    monkeypatch.setenv(DATABASE_URL, fresh_database(pg_server))
    yield
    STORES.clear()


def test_a_signed_in_request_opens_no_connection_once_warm(
    on_postgres: None, home: Home, team: HostedTeam, monkeypatch: pytest.MonkeyPatch
) -> None:
    # On a Postgres with a tenth of a CPU, each new connection costs a backend process
    # and its schema check: `GET /api` with a session took seconds while it took a
    # fraction of one without (docs/decisions/0182). A session opened by a sign-in link
    # (no passkey) and a passkey session both check their logins on pooled stores.
    import psycopg

    as_luis = signed_in_on(home, team, "p_luis")
    made = as_luis.post(f"/api/t/{TEAM}/sign-in-links", json={"person": "p_server"})
    assert made.status_code == 201, made.text
    linked = client_on(home)
    code = made.json()["url"].removeprefix(f"{HOSTED}/join#e=")
    assert linked.post("/api/login/email/redeem", json={"code": code}).status_code == 200
    for client in (as_luis, linked):  # warm: the pool holds the logs' stores
        assert client.get("/api").json()["persons"]
    connects: list[object] = []
    connect = psycopg.connect

    def counted(*args: object, **kwargs: object) -> object:
        connects.append(args)
        return connect(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(psycopg, "connect", counted)
    for client in (as_luis, linked, as_luis, linked):
        assert client.get("/api").json()["persons"] == {
            TEAM: "p_luis" if client is as_luis else "p_server"
        }
        assert client.get(f"/api/t/{TEAM}/board").status_code == 200
    assert connects == []


def test_a_signed_in_request_sends_few_statements_once_warm(
    on_postgres: None, home: Home, team: HostedTeam, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each statement is a round trip to a Postgres that may be on another machine: a
    # request confirms each log's projection once and reads it from memory after,
    # and keeps what it derives per log state (docs/decisions/0184). The counts may
    # not grow.
    import psycopg

    as_luis = signed_in_on(home, team, "p_luis")
    made = draft(as_luis, "person.added", {"person": "p_dora", "name": "Dora"})
    requests: dict[str, Callable[[], Any]] = {
        "/api": lambda: as_luis.get("/api"),
        "board": lambda: as_luis.get(f"/api/t/{TEAM}/board"),
        "drafts": lambda: as_luis.get("/api/drafts"),
        "sign options": lambda: as_luis.post(
            "/api/webauthn/sign/options", json={"draft": made["id"]}
        ),
    }
    for request in requests.values():  # warm
        assert request().status_code == 200
    sent: list[object] = []
    execute = psycopg.Cursor.execute

    def counted(cursor: psycopg.Cursor[Any], *args: Any, **kwargs: Any) -> Any:
        sent.append(args[0])
        return execute(cursor, *args, **kwargs)

    monkeypatch.setattr(psycopg.Cursor, "execute", counted)
    counts = {}
    for name, request in requests.items():
        sent.clear()
        assert request().status_code == 200
        counts[name] = len(sent)
    # The log's: one query for rows added since (the pooled store), one confirming the
    # projection tables; the board also reads the log's ids. Before 0184: /api 5, sign
    # options 13.
    assert counts == {"/api": 2, "board": 3, "drafts": 2, "sign options": 2}
