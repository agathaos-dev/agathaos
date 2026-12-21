"""The gateway tells a daemon that is down from one that is slow (docs/decisions/0094).

On GitHub's runners a SQLite commit sometimes takes 0.5 to 1 s, and the agent
route commits the event, then the projection tables. In CI run 40155333596 the
daemon answered after 1.2 s; the gateway had given up at 1 s and queued a draft
the daemon then stored, so the agent was told "the Agatha daemon is down".
"""

import time
from pathlib import Path
from typing import Any

import pytest
from agatha_core.store import SQLiteEventStore
from agatha_node.gateway import Gateway
from nodekit import Fleet, found_team, running_daemon

AGENT = {"kind": "agent", "tool": "claude-code"}
SIGNAL = {"severity": 3, "reason": "Secret in a log", "anchors": []}
SLOW_COMMIT_S = 1.25  # longer than the gateway's whole budget was (1 s)


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})


def signals(fleet: Fleet) -> list[str]:
    with fleet.node("n_luis_mac") as node:
        return [e["id"] for e in node.store.valid_events() if e["type"] == "signal.raised"]


def test_a_daemon_with_a_slow_commit_is_not_down(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    append = SQLiteEventStore.append

    def slow_append(store: SQLiteEventStore, event: Any) -> Any:
        time.sleep(SLOW_COMMIT_S)
        return append(store, event)

    home = fleet.homes["n_luis_mac"]
    with running_daemon(home) as url:
        monkeypatch.setattr(SQLiteEventStore, "append", slow_append)
        gateway = Gateway(home, base_url=url)
        try:
            answer = gateway.emit("signal.raised", AGENT, SIGNAL)
        finally:
            gateway.close()
        monkeypatch.undo()
    assert answer is not None and answer["status"] == "valid", answer
    assert gateway.queued() == []  # queued too, it would be recorded twice
    assert signals(fleet) == [answer["id"]]


def test_a_daemon_that_does_not_listen_is_down(fleet: Fleet) -> None:
    gateway = Gateway(fleet.homes["n_luis_mac"], base_url="http://127.0.0.1:9")  # discard port
    try:
        assert gateway.emit("signal.raised", AGENT, SIGNAL) is None
    finally:
        gateway.close()
    assert len(gateway.queued()) == 1 and signals(fleet) == []


def test_empty_outboxes_build_no_client(fleet: Fleet, monkeypatch: pytest.MonkeyPatch) -> None:
    # The loop flushes every minute (docs/decisions/0186): nothing queued, no client.
    import agatha_node.gateway as gateway

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a gateway was built for an empty outbox")

    monkeypatch.setattr(gateway, "Gateway", refuse)
    assert gateway.flush_outboxes(fleet.homes["n_luis_mac"], "tm_test") == 0
