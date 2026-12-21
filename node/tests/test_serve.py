"""`agatha serve`: uvicorn on 127.0.0.1 and the periodic sync loop."""

import logging
import re
import socket
import threading
import time
from pathlib import Path

import httpx2
import pytest
import uvicorn
from agatha_node.api import WEB_PAGES, create_app
from agatha_node.config import ConfigError
from agatha_node.serve import (
    HOST,
    HOST6,
    WORKSPACE_WEB,
    bind,
    make_server,
    sync_all,
    sync_loop,
    web_dir,
)
from fastapi.testclient import TestClient
from nodekit import found_team, git


def started(server: uvicorn.Server, thread: threading.Thread) -> None:
    deadline = time.monotonic() + 10
    while not server.started:
        assert thread.is_alive() and time.monotonic() < deadline, "server did not start"
        time.sleep(0.05)


def test_server_answers_on_loopback(tmp_path: Path) -> None:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    server = make_server(fleet.homes["n_luis_mac"], port=0)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "server did not start"
            time.sleep(0.05)
        host, port = server.servers[0].sockets[0].getsockname()[:2]
        assert host == HOST
        response = httpx2.get(f"http://{HOST}:{port}/api/t/tm_test/state", timeout=5)
        assert response.status_code == 200
        assert response.json()["tasks_by_state"] == {"open": [fleet.task]}
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_sync_loop_syncs_every_team_until_stopped(tmp_path: Path) -> None:
    fleet = found_team(tmp_path)
    with fleet.node("n_ana_mac") as b:
        signal, _ = b.emitter.emit(
            "signal.raised",
            b.emitter.agent_actor("codex"),
            {"severity": 3, "reason": "flaky deploy", "anchors": []},
        )
    stop = threading.Event()
    thread = threading.Thread(target=sync_loop, args=(fleet.homes["n_ana_mac"], stop, 0.05))
    thread.start()
    time.sleep(0.5)
    stop.set()
    thread.join(timeout=10)
    assert not thread.is_alive()
    with fleet.node("n_luis_mac") as a:
        a.sync()
        assert signal["id"] in a.state().doc["signals"]


def test_each_sync_round_logs_its_duration(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # The background loop's cost is visible: one line a round (docs/decisions/0182).
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    stop = threading.Event()
    with caplog.at_level(logging.INFO, logger="agatha.serve"):
        thread = threading.Thread(target=sync_loop, args=(fleet.homes["n_luis_mac"], stop, 0.05))
        thread.start()
        time.sleep(0.5)
        stop.set()
        thread.join(timeout=10)
    rounds = [r.getMessage() for r in caplog.records if r.getMessage().startswith("sync round")]
    assert rounds and all(re.fullmatch(r"sync round: \d+ ms; next in 0.05 s", m) for m in rounds)


def test_sync_all_reports_failing_teams(tmp_path: Path) -> None:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    home = fleet.homes["n_luis_mac"]
    git(home.log_dir("tm_test"), "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    errors = sync_all(home)
    assert list(errors) == ["tm_test"] and "gone.git" in errors["tm_test"]


def test_localhost_answers_on_both_loopback_addresses(tmp_path: Path) -> None:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    server = make_server(fleet.homes["n_luis_mac"], port=0)
    sockets = bind(0)
    port = sockets[0].getsockname()[1]
    thread = threading.Thread(target=server.run, kwargs={"sockets": sockets}, daemon=True)
    thread.start()
    try:
        started(server, thread)
        hosts = [HOST] + ([f"[{HOST6}]"] if len(sockets) == 2 else [])
        for host in [*hosts, "localhost"]:
            response = httpx2.get(f"http://{host}:{port}/api", timeout=5)
            assert response.status_code == 200 and response.json()["node"] == "n_luis_mac"
        if socket.has_ipv6:
            assert len(sockets) == 2 and sockets[1].getsockname()[1] == port
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_web_app_and_its_pages_are_served(tmp_path: Path) -> None:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    web = tmp_path / "dist"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>Agatha</title>")
    (web / "assets" / "app.js").write_text("console.log(1)")
    client = TestClient(create_app(fleet.homes["n_luis_mac"], web_dir=web))
    for path in ("/", "/sign", "/register"):
        response = client.get(path)
        assert response.status_code == 200 and "<title>Agatha</title>" in response.text
        assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
        assert response.headers["referrer-policy"] == "no-referrer"
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/api").json()["web"] is True
    assert client.get("/api/t/tm_test/state").json()["team"]["id"] == "tm_test"
    assert client.get("/nothing").status_code == 404
    bare = TestClient(create_app(fleet.homes["n_luis_mac"]))
    assert bare.get("/api").json()["web"] is False and bare.get("/sign").status_code == 404


def test_every_page_of_the_app_serves_index_html_on_a_reload(tmp_path: Path) -> None:
    # A reload or a link opens the page itself, not only a navigation inside the
    # app: `/create` (P15.25) included. web/src/web.test.ts checks that every
    # path of web/src/routes.ts is in WEB_PAGES.
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>Agatha</title>")
    client = TestClient(create_app(fleet.homes["n_luis_mac"], web_dir=web))
    assert "create" in WEB_PAGES
    for page in WEB_PAGES:
        path = "/" + page.format(team="tm_test", decision_id="d", task_id="t", initiative_id="i")
        response = client.get(path)
        assert response.status_code == 200 and "<title>Agatha</title>" in response.text, path


def test_web_dir_comes_from_flag_environment_or_checkout(tmp_path: Path) -> None:
    built = tmp_path / "built"
    built.mkdir()
    (built / "index.html").write_text("x")
    assert web_dir(str(built), {}) == built
    assert web_dir(None, {"AGATHA_WEB_DIR": str(built)}) == built
    with pytest.raises(ConfigError, match="no index.html"):
        web_dir(str(tmp_path / "empty"), {})
    expected = WORKSPACE_WEB if (WORKSPACE_WEB / "index.html").is_file() else None
    assert web_dir(None, {}) == expected
    assert WORKSPACE_WEB.parent.name == "web" and (WORKSPACE_WEB.parent / "package.json").exists()


def test_serve_refuses_a_port_another_process_holds() -> None:
    for family, host in ((socket.AF_INET, HOST), (socket.AF_INET6, HOST6)):
        if family == socket.AF_INET6 and not socket.has_ipv6:
            continue
        squatter = socket.socket(family, socket.SOCK_STREAM)
        squatter.bind((host, 0))
        squatter.listen()
        port = squatter.getsockname()[1]
        try:
            with pytest.raises(ConfigError, match="already in use") as caught:
                bind(port)
            assert ("[::1]" in str(caught.value)) == (family == socket.AF_INET6)
        finally:
            squatter.close()


def test_the_cli_warns_when_two_servers_answer_on_localhost(tmp_path: Path) -> None:
    from agatha_node.cli import serve_problem
    from agatha_node.config import Home

    if not socket.has_ipv6:
        pytest.skip("no IPv6 on this machine")
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    impostor = Home(tmp_path / "impostor")
    impostor.init("n_impostor")
    v4 = bind(0)[0]  # only 127.0.0.1 for the node
    port = v4.getsockname()[1]
    v6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    v6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    v6.bind((HOST6, port))
    servers = [
        (make_server(fleet.homes["n_luis_mac"], port), [v4]),
        (make_server(impostor, port), [v6]),
    ]
    threads = [
        threading.Thread(target=s.run, kwargs={"sockets": socks}, daemon=True)
        for s, socks in servers
    ]
    for thread, (server, _) in zip(threads, servers, strict=True):
        thread.start()
        started(server, thread)
    try:
        problem = serve_problem(port)
        assert problem is not None and "two different servers" in problem
    finally:
        for server, _ in servers:
            server.should_exit = True
        for thread in threads:
            thread.join(timeout=10)
    assert serve_problem(port) is not None and "not running" in str(serve_problem(port))


def test_a_round_plans_only_when_the_log_changed_or_ingestion_ran(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Queues, overlaps and close gates read the log, ingested CI runs and clones only
    # (docs/decisions/0186): an unchanged log and no ingestion skip them.
    import agatha_node.serve as serve

    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    home = fleet.homes["n_luis_mac"]
    planned: list[str] = []
    from agatha_node.planning import propose_queue
    from agatha_node.team import TeamNode

    def counted(node: TeamNode) -> str | None:
        planned.append("queue")
        return propose_queue(node)

    monkeypatch.setattr(serve, "propose_queue", counted)
    memory: dict[str, object] = {}
    assert serve.round_all(home, memory, False) == {}
    assert serve.round_all(home, memory, False) == {}
    assert planned == ["queue"]
    assert serve.round_all(home, memory, True) == {}
    assert planned == ["queue"] * 2
    with fleet.node("n_luis_mac") as node:
        node.emitter.emit(
            "signal.raised",
            node.emitter.agent_actor("codex"),
            {"severity": 3, "reason": "flaky deploy", "anchors": []},
        )
    assert serve.round_all(home, memory, False) == {}
    assert serve.round_all(home, memory, False) == {}
    assert planned == ["queue"] * 3


def test_the_first_round_of_a_process_checks_invalid_events_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A verdict of an older core is checked again once per process: an upgrade
    # restarts it (docs/decisions/0204).
    import agatha_node.serve as serve
    from agatha_core.validate import Reason, Status, Verdict
    from agatha_node.team import TeamNode

    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    home = fleet.homes["n_luis_mac"]
    with fleet.node("n_luis_mac") as node:
        event = fleet.team.sign(
            node.store, "task.created", {"initiative": fleet.initiative, "title": "Rejected once"}
        )
        current = node.store._check
        node.store._check = lambda e: (  # type: ignore[method-assign,assignment]
            Verdict(Status.INVALID, Reason.DATA_FIELD_MISSING, "data missing x")
            if e.get("id") == event["id"]
            else current(e)
        )
        assert node.submit(event).status is Status.INVALID
    checks: list[str] = []
    recheck = TeamNode.recheck_invalid

    def counted(node: TeamNode) -> list[int]:
        checks.append(node.team)
        return recheck(node)

    monkeypatch.setattr(serve, "_rechecked", set())
    monkeypatch.setattr(TeamNode, "recheck_invalid", counted)
    memory: dict[str, object] = {}
    assert serve.round_all(home, memory, False) == {}
    assert serve.round_all(home, memory, False) == {}

    assert checks == [fleet.team.team]
    with fleet.node("n_luis_mac") as node:
        stored = node.store.get(event["id"])
        assert stored is not None and stored.status is Status.VALID
        assert "Rejected once" in [t.get("title") for t in node.state().doc["tasks"].values()]


def test_a_round_reports_each_failing_step(tmp_path: Path) -> None:
    import agatha_node.serve as serve

    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    home = fleet.homes["n_luis_mac"]
    git(home.log_dir("tm_test"), "remote", "set-url", "origin", str(tmp_path / "gone.git"))
    errors = serve.round_all(home, {}, False)
    assert list(errors) == ["tm_test sync"] and "gone.git" in errors["tm_test sync"]
