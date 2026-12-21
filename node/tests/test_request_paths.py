"""The hosted node's request paths (docs/decisions/0184).

No request touches a database on the event loop: the security middleware slides the
session cookie from what the route's use of the session said, and the async routes
read their body there and do the rest in the threadpool. A request reads each log's
projection from memory once it confirmed it; the drafts of one person are listed,
found and summarized without opening another person's or decrypting one twice;
one person's signature never waits for another's; the web app's files are sent
compressed, assets kept a year and pages asked again.
"""

import asyncio
import json
import threading
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import pytest
from agatha_node import drafts, passkeys
from agatha_node import team as team_module
from agatha_node.access import AccountSessions
from agatha_node.api import IMMUTABLE, create_app
from agatha_node.config import Home
from agatha_node.team import TeamNode, fresh_state, request_reads, team_doc
from fastapi.testclient import TestClient
from nodekit import Fleet, found_team, heads_of
from test_account_sessions import DAY_MS, Clock, client_on, signed_in_on
from test_hosted import TEAM, HostedTeam, draft, home, sign, team

__all__ = ["home", "team"]  # pytest fixtures of test_hosted


def on_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


@pytest.fixture
def on_the_loop(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What opened a store or the sessions' database while an event loop ran in its
    thread: nothing may (a worker thread of the threadpool runs no loop)."""
    found: list[str] = []
    opened = TeamNode.__init__
    locked = AccountSessions._locked

    def node_init(self: TeamNode, *args: Any, **kwargs: Any) -> None:
        if on_loop():
            found.append(f"store of {args[1] if len(args) > 1 else kwargs.get('team')}")
        opened(self, *args, **kwargs)

    def sessions_locked(self: AccountSessions) -> AbstractContextManager[Any]:
        if on_loop():
            found.append("sessions")
        return locked(self)

    monkeypatch.setattr(TeamNode, "__init__", node_init)
    monkeypatch.setattr(AccountSessions, "_locked", sessions_locked)
    return found


def test_the_middleware_slides_the_cookie_with_no_database_access(
    home: Home, team: HostedTeam, on_the_loop: list[str]
) -> None:
    clock = Clock()
    client = signed_in_on(home, team, "p_luis", clock=clock)
    on_the_loop.clear()
    clock.ms += 2 * DAY_MS  # the next use renews the session
    response = client.get(f"/api/t/{TEAM}/board")
    assert response.status_code == 200
    assert "set-cookie" in response.headers  # the cookie slid with the session
    again = client.get(f"/api/t/{TEAM}/board")
    assert again.status_code == 200 and "set-cookie" not in again.headers  # renewed already
    assert on_the_loop == []


def test_no_async_route_opens_a_store_on_the_event_loop(
    home: Home, team: HostedTeam, on_the_loop: list[str]
) -> None:
    token = {"Authorization": f"Bearer {home.load().api_token}"}
    client = client_on(home)
    luis = team.person("p_luis")
    with TeamNode(home, TEAM) as node:
        heads = heads_of(node.store)
    event = luis.sign(TEAM, "person.added", {"person": "p_dora", "name": "Dora"}, heads, 10**13)
    stored = client.post(f"/api/t/{TEAM}/events", content=json.dumps(event), headers=token)
    assert stored.status_code == 201, stored.text
    agent = {
        "type": "signal.raised",
        "actor": {"kind": "agent", "tool": "claude-code"},
        "data": {"severity": 1, "reason": "a test", "anchors": []},
    }
    emitted = client.post(f"/api/t/{TEAM}/agent/events", json=agent, headers=token)
    # Stored, as invalid: the server's node key is not registered in this log.
    assert emitted.json()["reason"] == "unknown_key", emitted.text
    # A hosted account's drafts, refused without its signature: still read off the loop.
    path = f"/api/t/{TEAM}/account/drafts"
    assert client.post(path, json={"drafts": []}).status_code == 401
    assert client.request("DELETE", path + "/sha256:00").status_code == 401
    assert on_the_loop == []


# -- the projection, once per request ----------------------------------------------


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, nodes={"n_laptop": "p_luis"})


def test_a_request_confirms_a_logs_tables_once_and_reads_it_from_memory_after(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = fleet.homes["n_laptop"]
    config = home.load()
    with fleet.node("n_laptop") as node:
        fresh_state(node)  # the tables are written
    checks: list[str] = []
    tables_of = team_module._tables_of

    def counted(node: TeamNode) -> Any:
        checks.append(node.team)
        return tables_of(node)

    monkeypatch.setattr(team_module, "_tables_of", counted)
    opens: list[str] = []
    init = TeamNode.__init__

    def opened(self: TeamNode, *args: Any, **kwargs: Any) -> None:
        opens.append("open")
        init(self, *args, **kwargs)

    monkeypatch.setattr(TeamNode, "__init__", opened)
    with request_reads():
        first = team_doc(home, config, fleet.team.team)
        second = team_doc(home, config, fleet.team.team)
        with fleet.node("n_laptop") as node:
            third = fresh_state(node).doc
    assert first == second == third and first is not second  # each caller its own copy
    assert checks == [fleet.team.team]  # one check of the tables in the request
    assert len(opens) == 2  # the second read opened nothing
    # Outside a request, as before: each read checks the tables.
    team_doc(home, config, fleet.team.team)
    assert len(checks) == 2


def test_a_request_reads_its_own_writes(fleet: Fleet) -> None:
    home = fleet.homes["n_laptop"]
    config = home.load()
    with request_reads():
        before = team_doc(home, config, fleet.team.team)
        assert before is not None
        with fleet.node("n_laptop") as node:
            fleet.team.submit(node.store, "person.added", {"person": "p_dora", "name": "Dora"})
            # A TeamNode of the log is open (it may have appended): read it again.
            during = team_doc(home, config, fleet.team.team)
            node.refresh()
        after = team_doc(home, config, fleet.team.team)
    assert during is not None and after is not None
    assert "p_dora" not in before["persons"]
    assert "p_dora" in after["persons"] and after["events"] == before["events"] + 1


# -- drafts ------------------------------------------------------------------------


def test_drafts_are_opened_once_found_by_name_and_another_persons_never_opened(
    home: Home, team: HostedTeam, monkeypatch: pytest.MonkeyPatch
) -> None:
    luis, ana = signed_in_on(home, team, "p_luis"), signed_in_on(home, team, "p_ana")
    mine = [draft(luis, "person.added", {"person": f"p_l{n}", "name": "L"}) for n in range(5)]
    draft(ana, "person.added", {"person": "p_dora", "name": "Dora"})
    opened: list[str] = []
    real = drafts._opened

    def counted(home_: Home, doc: dict[str, Any]) -> dict[str, Any]:
        opened.append(str(doc["person"]))
        return real(home_, doc)

    monkeypatch.setattr(drafts, "_opened", counted)
    drafts._opened_files.clear()
    listed = luis.get("/api/drafts").json()["drafts"]
    assert [d["id"] for d in listed] == [d["id"] for d in mine]
    assert [d["blocked_by"] for d in listed][1:] == [[d["short"]] for d in mine[:-1]]
    assert opened == ["p_luis"] * 5  # each once; p_ana's sealed draft stays closed
    assert luis.get("/api/drafts").json()["drafts"] == listed
    assert len(opened) == 5  # unchanged files are not opened again
    found = drafts.find(home, mine[2]["id"])
    assert found is not None and found.id == mine[2]["id"]
    assert drafts.find(home, "sha256:" + "0" * 64) is None
    assert drafts.find(home, "../../etc/passwd") is None
    assert len(opened) == 5


def test_a_rewritten_draft_file_is_read_again(home: Home, team: HostedTeam) -> None:
    luis = signed_in_on(home, team, "p_luis")
    first = draft(luis, "person.added", {"person": "p_dora", "name": "Dora"})
    second = draft(luis, "person.added", {"person": "p_eva", "name": "Eva"})
    assert luis.delete(f"/api/drafts/{first['id']}").status_code == 200
    # The second draft was rebuilt without the first among its parents: a new file.
    (rebuilt,) = luis.get("/api/drafts").json()["drafts"]
    assert rebuilt["id"] != second["id"] and rebuilt["blocked_by"] == []
    assert drafts.find(home, second["id"]) is None


# -- locks -------------------------------------------------------------------------


def test_one_persons_chain_lock_never_waits_for_anothers() -> None:
    chains = passkeys._ChainLocks()
    holding, release = threading.Event(), threading.Event()

    def hold() -> None:
        with chains.held((TEAM, "p_luis")):
            holding.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    holding.wait(5)
    started = time.monotonic()
    with chains.held((TEAM, "p_ana")):
        assert time.monotonic() - started < 0.5
    waited: list[float] = []

    def wait_for_luis() -> None:
        began = time.monotonic()
        with chains.held((TEAM, "p_luis"), (TEAM, "p_ana")):
            waited.append(time.monotonic() - began)

    waiter = threading.Thread(target=wait_for_luis)
    waiter.start()
    time.sleep(0.2)
    assert waited == []  # p_luis's chain is held
    release.set()
    thread.join(5)
    waiter.join(5)
    assert len(waited) == 1 and waited[0] >= 0.2


def test_two_persons_sign_at_once(home: Home, team: HostedTeam) -> None:
    luis, ana = signed_in_on(home, team, "p_luis"), signed_in_on(home, team, "p_ana")
    made = {
        "p_luis": draft(luis, "person.added", {"person": "p_dora", "name": "Dora"}),
        "p_ana": draft(ana, "person.added", {"person": "p_eva", "name": "Eva"}),
    }
    results: dict[str, int] = {}

    def signing(name: str, client: TestClient) -> None:
        results[name] = sign(client, team.person(name), made[name]["id"]).status_code

    threads = [
        threading.Thread(target=signing, args=(n, c)) for n, c in (("p_luis", luis), ("p_ana", ana))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert results == {"p_luis": 201, "p_ana": 201}
    with TeamNode(home, TEAM) as node:
        persons = fresh_state(node).doc["persons"]
    assert {"p_dora", "p_eva"} <= set(persons)


# -- the web app's files -------------------------------------------------------------


@pytest.fixture
def web(tmp_path: Path) -> Path:
    web = tmp_path / "web"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>Agatha</title>" + " " * 2000)
    (web / "assets" / "index-abc123.js").write_text("console.log('agatha');\n" * 200)
    return web


def test_assets_are_compressed_and_kept_and_pages_asked_again(home: Home, web: Path) -> None:
    client = TestClient(create_app(home, web_dir=web), base_url="https://testserver")
    gzip = {"accept-encoding": "gzip"}
    asset = client.get("/assets/index-abc123.js", headers=gzip)
    assert asset.status_code == 200 and asset.text.startswith("console.log")
    assert asset.headers["content-encoding"] == "gzip"
    assert asset.headers["cache-control"] == IMMUTABLE
    for page in ("/", "/board", "/settings/account"):
        found = client.get(page, headers=gzip)
        assert found.status_code == 200, page
        assert found.headers["cache-control"] == "no-cache", page
        assert found.headers["content-encoding"] == "gzip", page
        assert found.headers["x-frame-options"] == "DENY"  # the security headers stay
    # API answers keep no Cache-Control of the web app's.
    assert "cache-control" not in client.get("/api").headers
    assert client.get("/assets/missing.js").headers.get("cache-control") != IMMUTABLE


@pytest.fixture(autouse=True)
def _fresh_caches() -> Iterator[None]:
    yield
    drafts._opened_files.clear()
