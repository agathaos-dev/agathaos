"""`agatha verify` after 1,000 events (phase 2 acceptance) and on damaged stores."""

import time
from pathlib import Path
from typing import Any

import pytest
from agatha_core.validate import Reason, Status, Verdict
from agatha_node.cli import main
from agatha_node.team import TeamNode
from nodekit import Fleet, found_team


def run(capsys: pytest.CaptureFixture[str], home: Path, *argv: str) -> tuple[int, str]:
    code = main(["--home", str(home), *argv])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def emit_sessions(node: TeamNode, task: str, tool: str, count: int) -> None:
    """`count` events: sessions of ten steps each, ended."""
    emitter = node.emitter
    actor = emitter.agent_actor(tool)
    emitted = 0
    while emitted < count:
        session, result = emitter.emit("session.started", actor, {"task": task, "trace_level": 2})
        assert result.status is Status.VALID
        emitted += 1
        for _ in range(min(10, count - emitted - 1)):
            _, result = emitter.emit(
                "step.recorded", actor, {"session": session["id"], "anchors": []}
            )
            assert result.status is Status.VALID
            emitted += 1
        if emitted < count:
            _, result = emitter.emit("session.ended", actor, {"session": session["id"]})
            assert result.status is Status.VALID
            emitted += 1


def test_verify_passes_after_1000_events_on_two_nodes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet: Fleet = found_team(tmp_path)
    started = time.monotonic()
    with fleet.node("n_luis_mac") as a, fleet.node("n_ana_mac") as b:
        emit_sessions(a, fleet.task, "claude-code", 600)
        emit_sessions(b, fleet.task, "codex", 400)
        a.sync()
        b.sync()
        a.sync()
        assert a.state().to_json() == b.state().to_json()
        assert len(a.store.valid_events()) >= 1000
        assert a.state().doc["invalid_by_authority"] == []
    for name in ("n_luis_mac", "n_ana_mac"):
        code, output = run(capsys, fleet.homes[name].root, "verify")
        assert code == 0, output
        assert ": ok" in output and "valid" in output
    elapsed = time.monotonic() - started
    assert elapsed < 120, f"1,000 events took {elapsed:.1f} s"


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})
    with fleet.node("n_luis_mac") as node:
        emit_sessions(node, fleet.task, "claude-code", 12)
        node.sync()
    return fleet


def test_verify_detects_and_repairs_a_tampered_projection(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    home = fleet.homes["n_luis_mac"].root
    assert run(capsys, home, "verify")[0] == 0
    with fleet.node("n_luis_mac") as node:
        node.db.execute("UPDATE projection_entities SET doc = '{}' WHERE kind = 'tasks'")
    code, output = run(capsys, home, "verify")
    assert code == 1 and "stored projection differs" in output
    code, output = run(capsys, home, "verify", "--repair")
    assert code == 0 and "rewritten" in output
    assert run(capsys, home, "verify")[0] == 0


def test_verify_lists_invalid_events_without_failing(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    home = fleet.homes["n_luis_mac"].root
    with fleet.node("n_luis_mac") as node:
        event = fleet.team.sign(
            node.store, "task.created", {"initiative": fleet.initiative, "title": "X"}
        )
        tampered = {**event, "data": {**event["data"], "title": "Changed"}}
        stored = node.submit(tampered)
        assert stored.status is Status.INVALID
    code, output = run(capsys, home, "verify")
    # Stored and listed (SPEC section 8); a kept invalid event is not a problem.
    assert code == 0
    lines = output.splitlines()
    assert lines[0].endswith(": ok")
    assert lines[1:] == [
        "1 invalid event, stored and never applied:",
        f"  seq {stored.seq} {tampered['id']} task.created: id_mismatch "
        "(id does not match canonical body)",
    ]


def test_verify_reports_unimported_and_misnamed_log_files(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    home = fleet.homes["n_luis_mac"].root
    with fleet.node("n_luis_mac") as node:
        log = node.log.path
        files = node.log.event_files()
        content = (log / files[-1]).read_bytes()
    stray = log / "events" / "00" / ("0" * 64 + ".json")
    stray.parent.mkdir(exist_ok=True)
    stray.write_bytes(content)
    code, output = run(capsys, home, "verify")
    assert code == 1 and "not named after its event id" in output
    stray.unlink()

    # A file another node pushed but this node has not imported yet.
    with fleet.node("n_luis_mac") as node:
        event = fleet.team.sign(
            node.store, "task.created", {"initiative": fleet.initiative, "title": "X"}
        )
    from agatha_core.ids import event_file_bytes, event_path

    target = log / event_path(event["id"])
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(event_file_bytes(event))
    code, output = run(capsys, home, "verify")
    assert code == 1 and "not imported" in output
    assert run(capsys, home, "sync")[0] == 0
    assert run(capsys, home, "verify")[0] == 0


def submit_as_older_rules(node: TeamNode, event: dict[str, Any]) -> int:
    """Store `event` as a node whose older rules rejected it; returns its seq."""
    store = node.store
    current = store._check
    store._check = lambda e: (  # type: ignore[method-assign,assignment]
        Verdict(Status.INVALID, Reason.DATA_FIELD_MISSING, "data missing x")
        if e.get("id") == event["id"]
        else current(e)
    )
    try:
        result = node.submit(event)
    finally:
        del store._check
    assert result.status is Status.INVALID
    return result.seq


def test_verify_repair_accepts_what_older_rules_rejected(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    home = fleet.homes["n_luis_mac"].root
    with fleet.node("n_luis_mac") as node:
        event = fleet.team.sign(
            node.store, "task.created", {"initiative": fleet.initiative, "title": "Rejected once"}
        )
        seq = submit_as_older_rules(node, event)
    code, output = run(capsys, home, "verify")
    assert code == 1 and f"(row {seq}) is invalid in the store, valid when rebuilt" in output

    code, output = run(capsys, home, "verify", "--repair")

    assert code == 0, output
    assert "1 event changed status on a new check" in output
    assert run(capsys, home, "verify")[0] == 0
    with fleet.node("n_luis_mac") as node:
        titles = [t.get("title") for t in node.state().doc["tasks"].values()]
    assert "Rejected once" in titles
