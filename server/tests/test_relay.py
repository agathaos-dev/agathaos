"""The relay (phase 13, docs/specs/07-hosted.md "Relay", docs/decisions/0144): two
nodes subscribed to a server see each other's events within 2 s; with the relay
down they converge through git; a relayed event its writer never pushed reaches
git through the server; forged or invalid events are stored and flagged, never
fanned out."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from agatha_core.canonical import canonical_bytes
from agatha_core.crypto import sign_ed25519
from agatha_core.ids import event_path
from agatha_core.validate import Status
from agatha_node import cli
from agatha_node.config import ConfigError, Home
from agatha_node.relay import (
    POST_PATH,
    SKEW_MS,
    STREAM_PATH,
    SUBSCRIBED_SYNC_FACTOR,
    RelayAuthError,
    RelayClient,
    RelayClients,
    auth_header,
    check_auth,
    check_relay_url,
)
from agatha_node.serve import sync_loop
from agatha_node.team import TeamNode, fresh_state
from agatha_server.main import create_server_app
from agatha_server.relay import Hub
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from nodekit import Fleet, found_team, git
from starlette.websockets import WebSocketDisconnect

NODES = {"n_luis_mac": "p_luis", "n_ana_mac": "p_ana", "n_server": "p_server"}


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, NODES)


def emit_signal(node: TeamNode, reason: str = "relay") -> dict[str, Any]:
    event, result = node.emitter.emit(
        "signal.raised",
        node.emitter.agent_actor("claude-code"),
        {"severity": 1, "reason": reason, "anchors": []},
    )
    assert result.status is Status.VALID
    return event


def has(fleet: Fleet, name: str, event_id: str) -> bool:
    with fleet.node(name) as node:
        stored = node.store.get(event_id)
        return stored is not None and stored.status is Status.VALID


def remote_files(fleet: Fleet, tmp_path: Path) -> set[str]:
    check = tmp_path / "check"
    if check.exists():
        git(check, "pull", "-q", "origin", "main")
    else:
        git(tmp_path, "clone", "-q", fleet.remote, "check")
    return {str(p.relative_to(check)) for p in (check / "events").glob("*/*")}


def signed_headers(home: Home, team: str, method: str, path: str, ms: int | None = None) -> str:
    config = home.load()
    when = int(time.time() * 1000) if ms is None else ms
    return auth_header(team, method, path, config.key, home.private_key(config), when)


def set_relay(home: Home, url: str, team: str) -> None:
    argv = ["--home", str(home.root), "relay", "set", url, "--project", team]
    assert cli.main(argv) == 0


@contextmanager
def running_server(home: Home, hub: Hub | None = None) -> Iterator[str]:
    """The server app for `home` on a free port, in a thread; yields its base URL."""
    app = create_server_app(home, None, hub=hub)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def wait_for(condition: Any, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return bool(condition())


# -- authentication ------------------------------------------------------------


def test_relay_requests_are_signed_by_a_registered_node_key(fleet: Fleet) -> None:
    team = fleet.team.team
    path = POST_PATH.format(team=team)
    home = fleet.homes["n_luis_mac"]
    now = int(time.time() * 1000)
    with fleet.node("n_server") as server:
        doc, store = fresh_state(server).doc, server.store

        def check(header: str | None, method: str = "POST", at: int = now) -> str:
            return check_auth(header, team, method, path, doc, store, at)

        good = signed_headers(home, team, "POST", path, now)
        assert check(good) == home.load().key
        refused = [
            None,
            "Bearer token",
            good,  # signed for POST, presented for GET
            signed_headers(home, team, "POST", path, now - SKEW_MS - 1),
            signed_headers(home, team, "POST", "/api/t/other/events/relay", now),
            auth_header(team, "POST", path, home.load().key, Ed25519PrivateKey.generate(), now),
            auth_header(team, "POST", path, "k_unknown", Ed25519PrivateKey.generate(), now),
            # A presence key is not a node key, whatever signs.
            auth_header(team, "POST", path, "k_luis_passkey", Ed25519PrivateKey.generate(), now),
        ]
        for i, header in enumerate(refused):
            with pytest.raises(RelayAuthError):
                check(header, "GET" if i == 2 else "POST")


def test_relay_urls_are_origins() -> None:
    assert check_relay_url("https://app.example.com/") == "https://app.example.com"
    for bad in ("ftp://x", "app.example.com", "https://app.example.com/api", "https://x/?a=1"):
        with pytest.raises(ConfigError):
            check_relay_url(bad)


def test_unauthenticated_posts_and_subscriptions_are_refused(fleet: Fleet) -> None:
    team = fleet.team.team
    with TestClient(create_server_app(fleet.homes["n_server"], None)) as client:
        assert client.post(POST_PATH.format(team=team), content=b"{}").status_code == 401
        assert client.post(POST_PATH.format(team="tm_none"), content=b"{}").status_code == 404
        with pytest.raises(WebSocketDisconnect) as closed:
            with client.websocket_connect(STREAM_PATH.format(team=team)) as ws:
                ws.receive_text()
        assert closed.value.code == 1008


def test_the_relay_opens_no_store_on_the_event_loop(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The relay's routes are async (a WebSocket): they read the body and talk to
    # subscribers on the loop, and open the log in the threadpool (docs/decisions/0184).
    on_loop: list[str] = []
    init = TeamNode.__init__

    def opened(self: TeamNode, *args: Any, **kwargs: Any) -> None:
        try:
            asyncio.get_running_loop()
            on_loop.append("store")
        except RuntimeError:
            pass
        init(self, *args, **kwargs)

    monkeypatch.setattr(TeamNode, "__init__", opened)
    home, team = fleet.homes["n_server"], fleet.team.team
    with fleet.node("n_luis_mac") as node:
        event = emit_signal(node)
    path = POST_PATH.format(team=team)
    with TestClient(create_server_app(home, None)) as client:
        signed = {"authorization": signed_headers(fleet.homes["n_luis_mac"], team, "POST", path)}
        posted = client.post(path, content=canonical_bytes(event), headers=signed)
        assert posted.status_code in (200, 201), posted.text
        assert client.post(path, content=b"{}").status_code == 401
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(STREAM_PATH.format(team=team)) as ws:
                ws.receive_text()
    assert on_loop == []


# -- fan-out -------------------------------------------------------------------


def test_forged_and_invalid_events_are_stored_and_flagged_never_fanned_out(fleet: Fleet) -> None:
    team = fleet.team.team
    path = POST_PATH.format(team=team)
    luis = fleet.homes["n_luis_mac"]
    hub = Hub()
    with fleet.node("n_luis_mac") as a:
        good = emit_signal(a, "good")
        # Forged: a person event signed by a node key (invariant 4) ...
        draft = {k: v for k, v in emit_signal(a, "x").items() if k not in ("id", "signature")}
        draft["actor"] = {"kind": "person", "person": "p_luis"}
        forged = sign_ed25519(draft, luis.private_key(luis.load()), luis.load().key)
        # ... an event whose signature does not match its data, and a non-event.
        tampered = {**good, "data": {**good["data"], "reason": "changed"}}
    app = create_server_app(fleet.homes["n_server"], None, hub=hub)
    with TestClient(app) as client:
        queue = asyncio.Queue[bytes | None]()
        hub._subscribers[team].add(queue)  # a subscriber, as a WebSocket connection adds one

        def post(body: bytes) -> Any:
            headers = {"Authorization": signed_headers(luis, team, "POST", path)}
            return client.post(path, content=body, headers=headers)

        for bad in (canonical_bytes(forged), canonical_bytes(tampered), b"not json"):
            response = post(bad)
            assert response.status_code == 422, response.json()
            assert response.json()["relayed"] == 0
        assert queue.empty()
        response = post(canonical_bytes(good))
        assert (response.status_code, response.json()["relayed"]) == (201, 1)
        assert post(canonical_bytes(good)).json()["duplicate"] is True
        assert queue.qsize() == 1
    with fleet.node("n_server") as server:
        invalid = list(server.store.rows(Status.INVALID))
        assert len(invalid) == 3  # stored and flagged (invariant 2)
        assert server.store.get(good["id"]) is not None


def test_a_pending_event_is_fanned_out_once_its_parent_arrives(fleet: Fleet) -> None:
    team = fleet.team.team
    path = POST_PATH.format(team=team)
    luis = fleet.homes["n_luis_mac"]
    hub = Hub()
    with fleet.node("n_luis_mac") as a:
        parent, child = emit_signal(a, "parent"), emit_signal(a, "child")
    with TestClient(create_server_app(fleet.homes["n_server"], None, hub=hub)) as client:
        queue = asyncio.Queue[bytes | None]()
        hub._subscribers[team].add(queue)
        headers = {"Authorization": signed_headers(luis, team, "POST", path)}
        first = client.post(path, content=canonical_bytes(child), headers=headers)
        assert (first.status_code, first.json()["relayed"]) == (202, 0)
        second = client.post(path, content=canonical_bytes(parent), headers=headers)
        assert (second.status_code, second.json()["relayed"]) == (201, 2)
        assert queue.qsize() == 2


# -- acceptance ------------------------------------------------------------------


def test_two_subscribed_nodes_see_an_event_within_two_seconds_and_git_gets_it(
    fleet: Fleet, tmp_path: Path
) -> None:
    with running_server(fleet.homes["n_server"]) as url:
        for name in ("n_luis_mac", "n_ana_mac"):
            set_relay(fleet.homes[name], url, fleet.team.team)
        a = RelayClient(fleet.homes["n_luis_mac"], fleet.team.team)
        b = RelayClient(fleet.homes["n_ana_mac"], fleet.team.team)
        stop = threading.Event()
        threads = [threading.Thread(target=c.run, args=(stop,), daemon=True) for c in (a, b)]
        for t in threads:
            t.start()
        try:
            assert wait_for(lambda: a.subscribed.is_set() and b.subscribed.is_set(), 10)
            with fleet.node("n_luis_mac") as node:
                written = emit_signal(node, "from luis")
            start = time.monotonic()
            assert wait_for(lambda: has(fleet, "n_ana_mac", written["id"]), 2.0)
            assert time.monotonic() - start < 2.0
            # The other way round, from a second process's write on Ana's node.
            with fleet.node("n_ana_mac") as node:
                back = emit_signal(node, "from ana")
            assert wait_for(lambda: has(fleet, "n_luis_mac", back["id"]), 2.0)
            assert a.posted == 1 and b.posted == 1  # nothing echoed back
        finally:
            stop.set()
            for t in threads:
                t.join(timeout=5)
    # Luis never pushed: the server's sync puts the relayed event in git.
    assert event_path(written["id"]) not in remote_files(fleet, tmp_path)
    with fleet.node("n_server") as server:
        server.sync()
    assert event_path(written["id"]) in remote_files(fleet, tmp_path)


def test_with_the_relay_down_nodes_converge_through_git(fleet: Fleet) -> None:
    for name in ("n_luis_mac", "n_ana_mac"):
        set_relay(fleet.homes[name], "http://127.0.0.1:9", fleet.team.team)  # nothing listens there
    clients = RelayClients(fleet.homes["n_luis_mac"])
    clients.start()
    try:
        time.sleep(0.3)
        assert not clients.all_subscribed()
        with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
            from_a, from_b = emit_signal(a, "a"), emit_signal(b, "b")
            a.sync()
            b.sync()
            a.sync()
            assert a.state().to_json() == b.state().to_json()
            assert {from_a["id"], from_b["id"]} <= {e["id"] for e in a.store.valid_events()}
    finally:
        clients.stop()


class Waits:
    """A stop event that records each wait instead of sleeping."""

    def __init__(self, rounds: int) -> None:
        self.waits: list[float] = []
        self.rounds = rounds

    def is_set(self) -> bool:
        return len(self.waits) >= self.rounds * SUBSCRIBED_SYNC_FACTOR

    def wait(self, timeout: float) -> bool:
        self.waits.append(timeout)
        return self.is_set()


def test_git_sync_slows_down_while_subscribed(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    import agatha_node.serve as serve

    syncs: list[int] = []

    def round_all(home: Home, planned: dict[str, Any], ingested: bool) -> dict[str, str]:
        syncs.append(1)
        return {}

    monkeypatch.setattr(serve, "round_all", round_all)
    home = fleet.homes["n_luis_mac"]

    def rounds(subscribed: bool) -> int:
        syncs.clear()
        stop = Waits(rounds=2)
        sync_loop(home, stop, 1.0, subscribed=lambda: subscribed)  # type: ignore[arg-type]
        return len(syncs)

    # The same time (2 * factor intervals): a sync per interval, or one per factor.
    assert rounds(False) == 2 * SUBSCRIBED_SYNC_FACTOR
    assert rounds(True) == 2


def test_a_subscriber_too_far_behind_is_dropped() -> None:
    # The hub keeps at most `queue_max` bodies per subscriber (docs/decisions/0186):
    # past that its stream ends, and its node syncs over git and subscribes again.
    async def run() -> None:
        hub = Hub(queue_max=3)
        slow, quick = hub.subscribe("tm_test"), hub.subscribe("tm_test")
        hub.publish("tm_test", [b"1", b"2"])
        assert [quick.get_nowait(), quick.get_nowait()] == [b"1", b"2"]
        hub.publish("tm_test", [b"3", b"4"])
        assert hub.subscribers("tm_test") == 1
        assert slow.qsize() == 1 and slow.get_nowait() is None
        assert [quick.get_nowait(), quick.get_nowait()] == [b"3", b"4"]

    asyncio.run(run())


def test_a_client_polling_with_nothing_new_opens_no_team(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The client polls five times a second (docs/decisions/0186): it reads max(seq)
    # on one connection and opens the team only when a row was stored since.
    import httpx2

    home = fleet.homes["n_luis_mac"]
    set_relay(home, "http://127.0.0.1:9", fleet.team.team)
    client = RelayClient(home, fleet.team.team)
    posted: list[bytes] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        posted.append(request.content)
        return httpx2.Response(201, json={})

    client.http = httpx2.Client(base_url=client.relay, transport=httpx2.MockTransport(answer))
    opened: list[int] = []
    real = client._node

    def counted() -> TeamNode:
        opened.append(1)
        return real()

    monkeypatch.setattr(client, "_node", counted)
    try:
        assert client.post_new() == 0 and len(opened) == 1
        assert client.post_new() == 0 and len(opened) == 1
        with fleet.node("n_luis_mac") as node:
            emit_signal(node, "new")
        assert client.post_new() == 1 and len(opened) == 2 and len(posted) == 1
        assert client.post_new() == 0 and len(opened) == 2
    finally:
        client._last_seq.close()
