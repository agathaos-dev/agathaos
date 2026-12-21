"""One task as the web's Task view reads it (decision 0060).

`GET /api/t/{team}/tasks/{id}` returns core's task document with what the view
shows next to it, read from core (`agatha_core.task_view`): why the task is in
its state, one timeline in canonical order, the decisions in its scope, the
gate results on it and on its PRs, and what this node's person may sign on it.
Session summaries come decrypted by the node only to a caller with the API
token or a web session. A person cancels a task from the view with a person
draft, signed on the Sign page like the inbox's drafts.
"""

from pathlib import Path
from typing import Any

import pytest
from agatha_core.validate import Status
from agatha_node.access import AccountSessions
from agatha_node.api import create_app
from agatha_node.team import TeamNode
from fastapi.testclient import TestClient
from nodekit import Fleet, found_team
from test_decision_view import signed_by_luis
from test_inbox_drafts import TEAM, World
from test_summaries import gateway_for, summarize

REPO = "github.com/acme/api"
COMMIT = {"kind": "commit", "repo": REPO, "sha": "c1"}
PR = {"kind": "pr", "repo": REPO, "number": 7}
RUN = {"kind": "ci", "provider": "github-actions", "run": 1}


@pytest.fixture
def world(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> World:
    return World(tmp_path, capsys)


def new_task(world: World, title: str = "Task view") -> str:
    return signed_by_luis(world, "task.created", {"initiative": world.initiative, "title": title})


def view(world: World, task: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
    response = world.client.get(f"/api/t/{TEAM}/tasks/{task}", headers=headers)
    assert response.status_code == 200, response.text
    shown: dict[str, Any] = response.json()
    return shown


def system(world: World, type_: str, data: dict[str, Any]) -> str:
    with TeamNode(world.home, TEAM) as node:
        event, result = node.emitter.emit(type_, node.emitter.system_actor("agatha"), data)
    assert result.status is Status.VALID, result
    return str(event["id"])


def test_an_open_task_with_its_basis_timeline_and_actions(world: World) -> None:
    task = new_task(world)
    shown = view(world, task)
    assert shown["id"] == task
    assert shown["task"]["title"] == "Task view" and shown["task"]["state"] == "open"
    assert shown["initiative_title"] == "Phase 4"
    assert shown["basis"] == [{"code": "no_session"}]
    [created] = shown["timeline"]
    assert created["id"] == task and created["type"] == "task.created"
    assert created["actor"] == {"kind": "person", "person": "p_luis"}
    assert created["data"] == {"initiative": world.initiative, "title": "Task view"}
    assert isinstance(created["ms"], int) and "invalid" not in created
    assert shown["sessions"] == {} and shown["evidence"] == {}
    assert shown["gate_results"] == {} and shown["gates"] == {}
    # The team's decision is in the scope of every task.
    [decision] = shown["decisions"]
    assert decision["id"] == world.decision and decision["subject"] == "Where drafts live"
    assert decision["state"] == "proposed"
    assert shown["tasks"] == {} and shown["anchors"] == []
    assert shown["person"] == "p_luis"
    assert shown["actions"] == ["task.updated", "task.cancelled"]
    assert shown["drafts"] == []
    missing = world.client.get(f"/api/t/{TEAM}/tasks/sha256:{'2' * 64}")
    assert missing.status_code == 404
    # The id of another entity is not a task.
    assert world.client.get(f"/api/t/{TEAM}/tasks/{world.decision}").status_code == 404


def test_sessions_prs_evidence_and_gates_on_one_timeline(world: World) -> None:
    task = new_task(world)
    gate = signed_by_luis(world, "gate.configured", {"point": "close", "rules": [],
                                                     "strict": False})  # fmt: skip
    session = world.agent("session.started", {"task": task, "trace_level": 2})
    commit = system(
        world,
        "delivery.observed",
        {"kind": "commit", "repo": REPO, "ref": "c1", "anchors": [COMMIT], "session": session},
    )
    opened = system(
        world,
        "delivery.observed",
        {"kind": "pr_opened", "repo": REPO, "ref": 7, "anchors": [PR, COMMIT]},
    )
    ci = system(world, "evidence.recorded", {"kind": "ci", "result": "success",
                                             "refs": [RUN, COMMIT]})  # fmt: skip
    evaluation = system(
        world,
        "gate.evaluated",
        {
            "gate": gate,
            "target": task,
            "commit": "c1",
            "scanner_version": "s1",
            "index_hash": "h1",
            "rule_versions": [],
            "result": "failed",
            "violations": [],
        },
    )
    shown = view(world, task)
    assert shown["task"]["state"] == "in_review"
    assert shown["task"]["prs"] == [{"repo": REPO, "number": 7, "state": "open"}]
    assert shown["basis"] == [
        {"code": "pr_open", "repo": REPO, "number": 7},
        {"code": "close_gate", "gate": gate, "result": "failed"},
    ]
    assert [e["id"] for e in shown["timeline"]] == [task, session, commit, opened, ci, evaluation]
    assert shown["timeline"][1]["actor"] == {"kind": "agent", "person": "p_luis",
                                             "tool": "claude-code"}  # fmt: skip
    assert list(shown["sessions"]) == [session]
    assert shown["sessions"][session]["state"] == "started"
    # CI evidence on a commit of the task's PR: listed with what it refers to.
    assert list(shown["evidence"]) == [ci]
    assert shown["evidence"][ci]["kind"] == "ci" and shown["evidence"][ci]["result"] == "success"
    assert shown["evidence"][ci]["refs"] == [RUN, COMMIT]
    assert shown["evidence"][ci]["actor"]["kind"] == "system"
    assert "task" not in shown["evidence"][ci]  # through the PR, not recorded on the task
    assert shown["gate_results"] == {gate: {task: {"result": "failed", "evaluation": evaluation}}}
    assert shown["gates"] == {
        gate: {"point": "close", "rules": [], "strict": False, "enforces": []}
    }
    assert shown["anchors"] == [COMMIT, PR, RUN]


def test_blockers_are_named_with_their_titles(world: World) -> None:
    task, other = new_task(world), new_task(world, "Second")
    proposal = world.agent(
        "dependency.proposed", {"from": task, "to": other, "origin": "declared", "anchors": []}
    )
    signed_by_luis(world, "dependency.confirmed", {"proposal": proposal})
    shown = view(world, task)
    assert shown["task"]["state"] == "blocked"
    assert shown["basis"] == [{"code": "blocked_by", "task": other, "state": "open"}]
    assert shown["tasks"] == {other: {"title": "Second", "state": "open"}}
    assert [e["type"] for e in shown["timeline"]] == [
        "task.created",
        "dependency.proposed",
        "dependency.confirmed",
    ]


def test_cancel_from_the_view(world: World) -> None:
    task = new_task(world)
    draft = world.made("task.cancelled", {"task": task})
    assert draft["context"]["task_title"] == "Task view"
    assert draft["context"]["task_state"] == "open"
    assert view(world, task)["drafts"] == [
        {"id": draft["id"], "short": draft["short"], "type": "task.cancelled"}
    ]
    # One unsigned draft acts on a task at a time.
    again = world.act("task.cancelled", {"task": task})
    assert again.status_code == 409 and draft["short"] in again.json()["detail"]
    assert world.page.sign(world.luis, draft["id"]).status_code == 201

    shown = view(world, task)
    assert shown["task"]["state"] == "cancelled"
    assert shown["basis"] == [{"code": "cancelled", "event": draft["id"]}]
    assert shown["timeline"][-1]["type"] == "task.cancelled"
    assert shown["actions"] == ["task.updated"] and shown["drafts"] == []  # no cancelling again
    response = world.act("task.cancelled", {"task": task})
    assert response.status_code == 409 and "cancelled" in response.json()["detail"]
    assert world.state()["invalid_by_authority"] == []


def test_what_the_view_cannot_cancel(world: World) -> None:
    unknown = world.act("task.cancelled", {"task": "sha256:" + "0" * 64})
    assert unknown.status_code == 409 and "no task" in unknown.json()["detail"]
    no_task = world.act("task.cancelled", {})
    assert no_task.status_code == 422 and "task" in no_task.json()["detail"]
    # A task proposal is accepted from the inbox, not cancelled.
    proposal = world.act("task.cancelled", {"task": world.proposal})
    assert proposal.status_code == 409
    assert world.page.drafts() == []


def test_a_decision_in_an_initiative_lists_its_tasks(world: World) -> None:
    task = new_task(world)
    scoped = world.agent(
        "decision.proposed",
        {
            "subject": "Timeline order",
            "alternatives": ["canonical", "wall clock"],
            "recommended": 0,
            "scope": world.initiative,
            "anchors": [],
        },
    )
    shown = world.client.get(f"/api/t/{TEAM}/decisions/{scoped}").json()
    assert shown["tasks"] == [{"id": task, "title": "Task view", "state": "open"}]
    assert [d["id"] for d in view(world, task)["decisions"]] == [world.decision, scoped]
    # A team decision covers every task: the view does not list them.
    assert world.client.get(f"/api/t/{TEAM}/decisions/{world.decision}").json()["tasks"] == []


def test_the_node_serves_the_view_at_its_path(world: World, tmp_path: Path) -> None:
    task = new_task(world)
    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>Agatha</title>")
    client = TestClient(create_app(world.home, web_dir=web))
    page = client.get(f"/t/{TEAM}/tasks/{task}")
    assert page.status_code == 200 and "<title>Agatha</title>" in page.text
    assert page.headers["x-frame-options"] == "DENY"


# -- session summaries -------------------------------------------------------------------


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, encryption=True)


def test_summaries_only_to_a_caller_with_the_api_token_or_a_web_session(
    fleet: Fleet, tmp_path: Path
) -> None:
    ended = summarize(gateway_for(fleet, "n_luis_mac", tmp_path), fleet.task, "Built the view.")
    assert ended.summary == "recorded"
    home = fleet.homes["n_luis_mac"]
    sessions = AccountSessions.open(home)
    client = TestClient(create_app(home, logins=sessions))
    url = f"/api/t/tm_test/tasks/{fleet.task}"

    # Reads from loopback need no token, so they get no plaintext (spec question 0006).
    anonymous = client.get(url).json()["sessions"][ended.id]
    assert anonymous["content"]["suppressed"] is False and "summary" not in anonymous
    wrong = client.get(url, headers={"Authorization": "Bearer nope"}).json()
    assert "summary" not in wrong["sessions"][ended.id]

    web = {"cookie": f"agatha_login={sessions.mint_local()}"}
    api = {"Authorization": f"Bearer {home.load().api_token}"}
    for headers in (web, api):
        summary = client.get(url, headers=headers).json()["sessions"][ended.id]["summary"]
        assert summary == {"state": "available", "text": "Built the view."}
    # The timeline's session.ended entry carries no plaintext either.
    timeline = client.get(url, headers=web).json()["timeline"]
    assert "Built the view." not in str(timeline)
