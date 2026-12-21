"""The web's Board and History, as the node serves them (decision 0109).

`GET /api/t/{team}/board` lists each initiative, in the order of its creation,
with its state and its tasks (title, state, the PRs that count, the tasks it
waits for), all read from core's projection. It is read-only: no route under
it writes, and reading it records nothing. `GET /api/t/{team}/history` lists
the events whose anchors or refs hold the wanted anchor's fields, with the
anchors that matched and the tasks and decisions each belongs to.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from agatha_core.validate import Status
from agatha_node.team import TeamNode
from test_decision_view import signed_by_luis
from test_inbox_drafts import FILE, TEAM, World

REPO = "github.com/acme/api"
PR = {"kind": "pr", "repo": REPO, "number": 7}
COMMIT = {"kind": "commit", "repo": REPO, "sha": "c1"}


@pytest.fixture
def world(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> World:
    return World(tmp_path, capsys)


def new_task(world: World, title: str, initiative: str | None = None) -> str:
    data = {"initiative": initiative or world.initiative, "title": title}
    return signed_by_luis(world, "task.created", data)


def emitted(world: World, type_: str, data: dict[str, Any], tool: str = "claude-code") -> str:
    """An agent event (system for deliveries), stored whatever its authority."""
    with TeamNode(world.home, TEAM) as node:
        emitter = node.emitter
        actor = (
            emitter.system_actor("github")
            if type_ == "delivery.observed"
            else emitter.agent_actor(tool)
        )
        event, result = emitter.emit(type_, actor, data)
    assert result.status is Status.VALID, result
    return str(event["id"])


def board(world: World) -> dict[str, Any]:
    response = world.client.get(f"/api/t/{TEAM}/board")
    assert response.status_code == 200, response.text
    shown: dict[str, Any] = response.json()
    return shown


def history(world: World, anchor: dict[str, Any]) -> dict[str, Any]:
    response = world.client.get(f"/api/t/{TEAM}/history", params={"anchor": json.dumps(anchor)})
    assert response.status_code == 200, response.text
    shown: dict[str, Any] = response.json()
    return shown


def test_the_board_lists_initiatives_with_their_tasks_and_computed_states(world: World) -> None:
    first = new_task(world, "Open one")
    working = new_task(world, "Working")
    reviewed = new_task(world, "Reviewed")
    waiting = new_task(world, "Waits")
    cancelled = new_task(world, "Dropped")
    emitted(world, "session.started", {"task": working, "trace_level": 2})
    session = emitted(world, "session.started", {"task": reviewed, "trace_level": 2})
    commit = {"kind": "commit", "repo": REPO, "ref": "c1", "anchors": [COMMIT], "session": session}
    emitted(world, "delivery.observed", commit)
    opened = {"kind": "pr_opened", "repo": REPO, "ref": 7, "anchors": [PR, COMMIT]}
    emitted(world, "delivery.observed", opened)
    dependency = {"from": waiting, "to": first, "origin": "declared", "anchors": []}
    proposal = emitted(world, "dependency.proposed", dependency)
    signed_by_luis(world, "dependency.confirmed", {"proposal": proposal})
    signed_by_luis(world, "task.cancelled", {"task": cancelled})
    later = signed_by_luis(
        world, "initiative.created", {"title": "Phase 5", "repos": [REPO], "priority": 2}
    )

    shown = board(world)
    with TeamNode(world.home, TEAM) as node:
        assert shown["at"] == node.state().doc["at"]
    assert [(i["id"], i["title"], i["state"]) for i in shown["initiatives"]] == [
        (world.initiative, "Phase 4", "in_progress"),
        (later, "Phase 5", "open"),
    ]
    phase4, phase5 = shown["initiatives"]
    assert {k: v for k, v in phase5.items() if k not in ("actions", "decisions")} == {
        "id": later, "title": "Phase 5", "state": "open", "priority": 2, "repos": [REPO],
        "tasks": [],
    }  # fmt: skip
    # What the node's person may create from the Board (decision 0133).
    assert shown["actions"] == ["initiative.created"]
    assert phase5["actions"] == ["initiative.updated", "task.created"]

    def card(task: str, title: str, state: str, **extra: Any) -> dict[str, Any]:
        empty: dict[str, Any] = {
            "prs": [],
            "blocked_by": [],
            "assignee": None,
            "open_decisions": 0,
            "evidence": 0,
        }
        return {"id": task, "title": title, "state": state, **empty, **extra}

    luis = {"person": "p_luis", "name": "p_luis"}
    assert phase4["tasks"] == [
        card(first, "Open one", "open"),
        card(working, "Working", "in_progress", assignee=luis),
        card(
            reviewed,
            "Reviewed",
            "in_review",
            assignee=luis,
            prs=[{"repo": REPO, "number": 7, "state": "open"}],
        ),  # fmt: skip
        card(waiting, "Waits", "blocked", blocked_by=[first]),
        card(cancelled, "Dropped", "cancelled"),
    ]


def test_the_board_shows_the_viewers_queue_to_reorder(world: World) -> None:
    first, second = new_task(world, "First"), new_task(world, "Second")
    assert board(world)["queue"] == {
        "person": "p_luis",
        "proposal": None,
        "tasks": [],
        "confirmed": [],
    }
    with TeamNode(world.home, TEAM) as node:
        data = {
            "person": "p_luis",
            "tasks": [first, second],
            "basis": {"algorithm": "queue/1", "events": node.store.heads()},
        }
        proposal, result = node.emitter.emit(
            "queue.proposed", node.emitter.system_actor("agatha"), data
        )
    assert result.status is Status.VALID
    shown = board(world)["queue"]
    assert shown["proposal"] == proposal["id"]
    assert [(t["id"], t["title"], t["state"]) for t in shown["tasks"]] == [
        (first, "First", "open"),
        (second, "Second", "open"),
    ]
    signed_by_luis(world, "queue.confirmed", {"proposal": proposal["id"], "tasks": [second, first]})
    shown = board(world)["queue"]
    assert (shown["proposal"], [t["id"] for t in shown["confirmed"]]) == (None, [second, first])


def test_a_card_names_its_assignee_open_decisions_and_evidence(world: World) -> None:
    """P15.18: the markers of a compact card, read from the State. The person whose
    confirmed queue holds a task comes before the person of its sessions."""
    task = signed_by_luis(
        world,
        "task.created",
        {"initiative": world.initiative, "title": "Marked", "implements": [world.decision]},
    )
    session = emitted(world, "session.started", {"task": task, "trace_level": 2})
    emitted(
        world,
        "evidence.recorded",
        {"session": session, "kind": "tests", "result": "ok", "refs": []},
    )
    shown = board(world)["initiatives"][0]["tasks"][-1]
    assert (shown["assignee"], shown["open_decisions"], shown["evidence"]) == (
        {"person": "p_luis", "name": "p_luis"},
        1,
        1,
    )
    signed_by_luis(world, "decision.signed", {"proposal": world.decision, "choice": "b"})
    assert board(world)["initiatives"][0]["tasks"][-1]["open_decisions"] == 0


def test_the_board_is_read_only(world: World) -> None:
    task = new_task(world, "Board task")
    with TeamNode(world.home, TEAM) as node:
        before = node.store.canonical_ids()
    drafts = world.page.drafts()
    assert board(world)["initiatives"][0]["tasks"][0]["id"] == task
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert world.client.request(method, f"/api/t/{TEAM}/board").status_code == 405
    with TeamNode(world.home, TEAM) as node:
        assert node.store.canonical_ids() == before
    assert world.page.drafts() == drafts
    assert world.client.get("/api/t/tm_other/board").status_code == 404


def test_the_history_of_a_file_names_the_tasks_and_decisions_of_its_events(
    world: World,
) -> None:
    task = new_task(world, "Pay")
    session = emitted(world, "session.started", {"task": task, "trace_level": 2})
    at_line = {**FILE, "commit": "c1", "line": 12}
    attempt = emitted(
        world,
        "attempt.recorded",
        {"session": session, "result": "discarded", "anchors": [at_line], "note": "too slow"},
    )
    # Another tool records on the session: stored, invalid by authority, still listed.
    refused = emitted(
        world,
        "attempt.recorded",
        {"session": session, "result": "accepted", "anchors": [FILE]},
        tool="codex",
    )
    elsewhere = {**FILE, "path": "src/other.py"}
    emitted(world, "attempt.recorded",
            {"session": session, "result": "accepted", "anchors": [elsewhere]})  # fmt: skip
    signed_by_luis(world, "decision.signed", {"proposal": world.decision, "choice": "b"})

    file = {"kind": "file", "repo": FILE["repo"], "path": FILE["path"]}
    shown = history(world, file)
    assert shown["anchor"] == file
    assert [e["id"] for e in shown["events"]] == [world.decision, attempt, refused]
    proposed, recorded, invalid = shown["events"]
    assert proposed["type"] == "decision.proposed" and proposed["anchors"] == [FILE]
    assert proposed["decisions"] == [world.decision] and proposed["tasks"] == []
    assert recorded["anchors"] == [at_line] and recorded["data"]["note"] == "too slow"
    assert recorded["tasks"] == [task] and recorded["decisions"] == []
    assert recorded["actor"]["tool"] == "claude-code"
    assert isinstance(recorded["clock"]["ms"], int)
    assert "invalid" not in recorded
    assert invalid["invalid"] == "not_session_owner" and invalid["tasks"] == [task]
    assert shown["tasks"] == {task: {"title": "Pay", "state": "in_progress"}}
    assert shown["decisions"] == {world.decision: {"subject": "Where drafts live",
                                                   "state": "signed"}}  # fmt: skip

    # One commit only, or a line: the fields of the wanted anchor all match.
    assert [e["id"] for e in history(world, {**file, "line": 12})["events"]] == [attempt]
    assert [e["id"] for e in history(world, FILE)["events"]] == [world.decision, refused]
    nothing = history(world, {"kind": "symbol", "repo": REPO, "symbol": "x"})
    assert nothing["events"] == [] and nothing["tasks"] == {} and nothing["decisions"] == {}
