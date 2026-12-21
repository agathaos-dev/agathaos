"""The ClickUp connector on a node (spec 06, "ClickUp connector"; decision 0188).

A person browses a ClickUp workspace through the node's routes, imports the
tasks they pick as system proposals with their `task.created` drafts, and the
node then follows the edits of those tasks. ClickUp is never called:
`clickupkit.Workspace` answers from `integrations/clickup/tests/fixtures`, over
HTTP on loopback for the routes (as `agatha serve` would reach the API).
"""

import io
import json
import logging
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.clickup import (
    API_ENV,
    IMPORT_MAX,
    Bookkeeping,
    PollReport,
    poll_all,
    poll_team,
    read_token,
    set_token,
)
from agatha_node.config import Home
from agatha_node.content import Content
from agatha_node.drafts import person_drafts, remove
from clickupkit import TOKEN, Workspace
from fastapi.testclient import TestClient
from nodekit import Fleet, found_team

LUIS = "n_luis_mac"
ANA = "n_ana_mac"
TEAM = "tm_test"


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    fleet = found_team(tmp_path, nodes={LUIS: "p_luis", ANA: "p_ana"}, encryption=True)
    set_token(fleet.homes[LUIS], TEAM, TOKEN)
    return fleet


@pytest.fixture
def workspace(monkeypatch: pytest.MonkeyPatch) -> Iterator[Workspace]:
    found = Workspace()
    with found.serve() as url:
        monkeypatch.setenv(API_ENV, url)
        yield found


def api(fleet: Fleet, node: str = LUIS) -> TestClient:
    home = fleet.homes[node]
    client = TestClient(create_app(home))
    client.headers["Authorization"] = f"Bearer {home.load().api_token}"
    return client


def imported(fleet: Fleet, chosen: list[str], list_id: str = "5001") -> dict[str, Any]:
    response = api(fleet).post(
        f"/api/t/{TEAM}/clickup/import",
        json={"list_id": list_id, "initiative": fleet.initiative, "tasks": chosen},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def proposals(fleet: Fleet, node: str = LUIS) -> dict[str, tuple[str, dict[str, Any]]]:
    """ClickUp task id -> (proposal id, its document)."""
    with fleet.node(node) as team_node:
        doc = team_node.refresh().doc
    return {
        anchor["id"]: (proposal_id, proposal)
        for proposal_id, proposal in doc["task_proposals"].items()
        for anchor in proposal["tracker"]
    }


def sign_drafts(fleet: Fleet) -> dict[str, str]:
    """The person signs their acceptance drafts (here with the test kit's key, as the
    passkey would on the Sign page): ClickUp task -> Agatha task."""
    home = fleet.homes[LUIS]
    tasks = {}
    with fleet.node(LUIS) as node:
        by_proposal = {p: t for t, (p, _) in proposals(fleet).items()}
        for draft in person_drafts(home, TEAM, "p_luis"):
            data = draft.body["data"]
            event = fleet.team.submit(node.store, "task.created", data)
            tasks[by_proposal[data["proposal"]]] = str(event["id"])
            remove(home, draft)
        node.refresh()
    return tasks


def poll(fleet: Fleet, workspace: Workspace, budget: int = 40) -> PollReport:
    report = poll_team(fleet.homes[LUIS], TEAM, lambda token: workspace.client(budget))
    assert report is not None
    return report


def brief(fleet: Fleet, content: dict[str, Any]) -> str:
    with fleet.node(LUIS) as node:
        opened = Content(node, node.refresh().doc).text(content, "task.brief")
    assert opened["state"] == "available", opened
    return str(opened["text"])


def events_of(fleet: Fleet, type_: str) -> list[dict[str, Any]]:
    with fleet.node(LUIS) as node:
        return [e for e in node.store.valid_events() if e["type"] == type_]


# -- browsing ----------------------------------------------------------------------


def test_the_page_learns_whether_a_token_is_configured_never_the_token(
    fleet: Fleet, workspace: Workspace
) -> None:
    found = api(fleet).get(f"/api/t/{TEAM}/clickup").json()
    assert found["configured"] is True and found["can_import"] is True
    assert found["workspaces"] == [{"id": "9001", "name": "Agatha test"}]
    assert [i["id"] for i in found["initiatives"]] == [fleet.initiative]
    assert found["import_max"] == IMPORT_MAX
    # Ana's node has no token of its own and none shared.
    assert api(fleet, ANA).get(f"/api/t/{TEAM}/clickup").json()["configured"] is False
    assert TOKEN not in json.dumps(found)


def test_browsing_the_hierarchy_includes_folderless_lists(
    fleet: Fleet, workspace: Workspace
) -> None:
    client = api(fleet)
    spaces = client.get(f"/api/t/{TEAM}/clickup/workspaces/9001").json()
    assert spaces == {"spaces": [{"id": "7001", "name": "Product"}]}
    space = client.get(f"/api/t/{TEAM}/clickup/spaces/7001").json()
    assert space["folders"] == [
        {"id": "6001", "name": "Roadmap", "lists": [{"id": "5001", "name": "Sprint 1"}]}
    ]
    assert space["lists"] == [{"id": "5002", "name": "Inbox"}, {"id": "5003", "name": "Backlog"}]
    assert space["tags"] == ["backend", "web"]
    listed = client.get(f"/api/t/{TEAM}/clickup/lists/5001").json()
    assert [s["status"] for s in listed["statuses"]] == ["to do", "in progress", "complete"]
    assert listed["members"] == [
        {"id": "101", "name": "Ana Pérez"},
        {"id": "102", "name": "Bruno Lima"},
    ]


def test_tasks_page_by_page_with_subtasks_showing_their_parent(
    fleet: Fleet, workspace: Workspace
) -> None:
    client = api(fleet)
    first = client.get(f"/api/t/{TEAM}/clickup/lists/5003/tasks").json()
    second = client.get(f"/api/t/{TEAM}/clickup/lists/5003/tasks", params={"page": 1}).json()
    assert (len(first["tasks"]), first["last_page"]) == (100, False)
    assert (len(second["tasks"]), second["last_page"], second["page"]) == (30, True, 1)
    sprint = client.get(f"/api/t/{TEAM}/clickup/lists/5001/tasks").json()["tasks"]
    assert [t["id"] for t in sprint] == ["86a1", "86a2", "86a4"]
    subtask = sprint[2]
    assert subtask["parent"] == {"id": "86a1", "name": "Sign in with passkeys"}
    assert sprint[0] == {
        "id": "86a1",
        "name": "Sign in with passkeys",
        "status": "to do",
        "closed": False,
        "url": "https://app.clickup.com/t/86a1",
        "tags": ["backend"],
        "assignees": ["Ana Pérez"],
        "imported": False,
        "proposed": False,
        "worked": False,
    }
    # Only a parent filtered out of the page is read on its own.
    workspace.seen.clear()
    only = client.get(
        f"/api/t/{TEAM}/clickup/lists/5001/tasks", params={"tag": "backend", "status": "to do"}
    ).json()["tasks"]
    assert [t["id"] for t in only] == ["86a1", "86a4"]
    assert len(workspace.seen) == 1


def test_filters_by_status_tag_assignee_and_closed(fleet: Fleet, workspace: Workspace) -> None:
    client = api(fleet)
    path = f"/api/t/{TEAM}/clickup/lists/5001/tasks"

    def ids(**params: Any) -> list[str]:
        return [t["id"] for t in client.get(path, params=params).json()["tasks"]]

    assert ids(status="in progress") == ["86a2"]
    assert ids(tag="web") == ["86a2"]
    assert ids(assignee="101") == ["86a1", "86a4"]
    assert ids(include_closed="true") == ["86a1", "86a2", "86a3", "86a4"]
    assert ids(status=["to do", "in progress"]) == ["86a1", "86a2", "86a4"]
    closed = client.get(path, params={"include_closed": "true"}).json()["tasks"][2]
    assert closed["closed"] is True


# -- import ------------------------------------------------------------------------


def test_importing_a_selection_gives_exactly_the_chosen_tasks(
    fleet: Fleet, workspace: Workspace
) -> None:
    made = imported(fleet, ["86a1", "86a4"])
    found = proposals(fleet)
    assert sorted(found) == ["86a1", "86a4"]
    for task_id, (_, proposal) in found.items():
        assert proposal["proposed_by"] == {"node": LUIS, "source": "clickup"}
        assert proposal["state"] == "proposed"
        assert proposal["initiative"] == fleet.initiative
        assert proposal["tracker"] == [
            {
                "kind": "tracker",
                "system": "clickup",
                "type": "task",
                "id": task_id,
                "url": f"https://app.clickup.com/t/{task_id}",
            }
        ]
    [proposed] = [e for e in events_of(fleet, "task.proposed") if e["id"] == found["86a1"][0]]
    assert proposed["actor"] == {"kind": "system", "node": LUIS, "source": "clickup"}
    assert brief(fleet, proposed["content"]) == workspace.tasks["86a1"]["markdown_description"]
    # One task.created draft each, in the order chosen, for the person to sign at once.
    shown = made["drafts"]
    assert [d["type"] for d in shown] == ["task.created", "task.created"]
    assert [d["data"]["proposal"] for d in shown] == [found["86a1"][0], found["86a4"][0]]
    assert [d["data"]["title"] for d in shown] == [
        "Sign in with passkeys",
        "Tests for passkey sign-in",
    ]
    assert all(d["person"] == "p_luis" for d in shown)
    # The list remembers the initiative chosen for it.
    listed = api(fleet).get(f"/api/t/{TEAM}/clickup/lists/5001").json()
    assert listed["default_initiative"] == fleet.initiative
    rows = api(fleet).get(f"/api/t/{TEAM}/clickup/lists/5001/tasks").json()["tasks"]
    assert [(t["id"], t["proposed"], t["imported"]) for t in rows] == [
        ("86a1", True, False),
        ("86a2", False, False),
        ("86a4", True, False),
    ]
    tasks = sign_drafts(fleet)
    assert sorted(tasks) == ["86a1", "86a4"]
    rows = api(fleet).get(f"/api/t/{TEAM}/clickup/lists/5001/tasks").json()["tasks"]
    assert [t["imported"] for t in rows] == [True, False, True]


def test_importing_again_is_refused_never_duplicated(fleet: Fleet, workspace: Workspace) -> None:
    imported(fleet, ["86a1"])
    client = api(fleet)
    body = {"list_id": "5001", "initiative": fleet.initiative, "tasks": ["86a1", "86a2"]}
    waiting = client.post(f"/api/t/{TEAM}/clickup/import", json=body)
    assert waiting.status_code == 409 and "86a1" in waiting.json()["detail"]
    sign_drafts(fleet)
    again = client.post(f"/api/t/{TEAM}/clickup/import", json=body)
    assert again.status_code == 409 and "already imported: 86a1" in again.json()["detail"]
    assert len(events_of(fleet, "task.proposed")) == 1
    assert sorted(proposals(fleet)) == ["86a1"]


def test_an_import_whose_drafts_were_discarded_accepts_its_proposal_again(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, ["86a2"])
    home = fleet.homes[LUIS]
    for draft in person_drafts(home, TEAM, "p_luis"):
        api(fleet).delete(f"/api/drafts/{draft.id}")
    again = imported(fleet, ["86a2"])
    assert len(proposals(fleet)) == 1
    assert again["drafts"][0]["data"]["proposal"] == proposals(fleet)["86a2"][0]


def test_a_person_without_dev_cannot_import(fleet: Fleet, workspace: Workspace) -> None:
    set_token(fleet.homes[ANA], TEAM, TOKEN)
    with fleet.node(ANA) as node:
        fleet.team.submit(
            node.store, "role.revoked", {"person": "p_ana", "role": "dev", "scope": "team"}
        )
    client = api(fleet, ANA)
    status = client.get(f"/api/t/{TEAM}/clickup").json()
    assert (status["configured"], status["can_import"], status["initiatives"]) == (True, False, [])
    assert "workspaces" not in status
    assert client.get(f"/api/t/{TEAM}/clickup/lists/5001/tasks").status_code == 403
    refused = client.post(
        f"/api/t/{TEAM}/clickup/import",
        json={"list_id": "5001", "initiative": fleet.initiative, "tasks": ["86a1"]},
    )
    assert refused.status_code == 403
    assert proposals(fleet, ANA) == {}


def test_an_import_checks_size_and_list(fleet: Fleet, workspace: Workspace) -> None:
    client = api(fleet)
    path = f"/api/t/{TEAM}/clickup/import"
    many = [f"9g{i:03d}" for i in range(IMPORT_MAX + 1)]
    body = {"list_id": "5003", "initiative": fleet.initiative, "tasks": many}
    assert client.post(path, json=body).status_code == 422
    wrong = {"list_id": "5002", "initiative": fleet.initiative, "tasks": ["86a1"]}
    assert client.post(path, json=wrong).status_code == 409
    assert proposals(fleet) == {}


# -- updates -----------------------------------------------------------------------


def test_a_changed_title_or_description_gives_one_task_updated(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, ["86a1", "86a2"])
    tasks = sign_drafts(fleet)
    first = poll(fleet, workspace)  # each accepted task read once; nothing changed
    assert (first.updated, first.requests) == (0, 3)  # two GET task, one listing
    workspace.edit("86a1", name="Sign in with a passkey")
    workspace.edit("86a2", markdown_description="Columns by **computed** state.")
    report = poll(fleet, workspace)
    assert (report.updated, report.requests) == (2, 1)
    updates = {e["data"]["task"]: e for e in events_of(fleet, "task.updated")}
    assert updates[tasks["86a1"]]["data"]["changes"] == {"title": "Sign in with a passkey"}
    assert "content" not in updates[tasks["86a1"]]
    assert updates[tasks["86a2"]]["data"]["changes"] == {}
    assert brief(fleet, updates[tasks["86a2"]]["content"]) == "Columns by **computed** state."
    for event in updates.values():
        assert event["actor"] == {"kind": "system", "node": LUIS, "source": "clickup"}
        assert event["data"]["anchors"][0]["system"] == "clickup"
    with fleet.node(LUIS) as node:
        doc = node.refresh().doc
    assert doc["tasks"][tasks["86a1"]]["title"] == "Sign in with a passkey"
    assert doc["invalid_by_authority"] == []
    # Seen once: the next poll emits nothing more.
    assert poll(fleet, workspace).updated == 0


def test_an_unchanged_poll_emits_nothing_and_makes_no_full_listing(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, ["86a1"])
    imported(fleet, ["86b1"], list_id="5002")
    sign_drafts(fleet)
    poll(fleet, workspace)
    events = len(events_of(fleet, "task.updated"))
    workspace.seen.clear()
    report = poll(fleet, workspace)
    assert (report.updated, report.requests) == (0, 2)  # one per list holding imported tasks
    assert len(events_of(fleet, "task.updated")) == events
    assert all(s.param("date_updated_gt") for s in workspace.seen)
    assert sorted(workspace.task_lists()) == ["5001", "5002"]
    # Other tasks of a list edited: listed, but nothing is emitted for them.
    workspace.edit("86a2", name="Not imported")
    assert poll(fleet, workspace).updated == 0


def test_a_team_without_imported_tasks_makes_no_request(fleet: Fleet, workspace: Workspace) -> None:
    assert poll_team(fleet.homes[LUIS], TEAM, lambda token: workspace.client()) is None
    imported(fleet, ["86a1"])  # proposed, not accepted yet
    workspace.seen.clear()
    assert poll_team(fleet.homes[LUIS], TEAM, lambda token: workspace.client()) is None
    assert workspace.seen == []


def test_an_edit_made_while_the_drafts_waited_is_followed(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, ["86a1"])
    workspace.edit("86a1", name="Edited before signing")
    tasks = sign_drafts(fleet)
    assert poll(fleet, workspace).updated == 1
    [update] = events_of(fleet, "task.updated")
    assert update["data"] == {
        "task": tasks["86a1"],
        "changes": {"title": "Edited before signing"},
        "anchors": [update["data"]["anchors"][0]],
    }


def test_a_rate_limit_stops_the_poll_and_the_next_goes_on(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, ["86a1"])
    sign_drafts(fleet)
    workspace.edit("86a1", name="After the limit")
    workspace.answers = [429]
    stopped = poll(fleet, workspace)
    assert stopped.updated == 0 and "stopped" in stopped.notes[0]
    assert poll(fleet, workspace).updated == 1


# -- worked in Agatha (Agatha decision sha256:a1d394b6…) ---------------------------


def test_a_task_a_person_updated_is_not_overwritten_by_a_later_clickup_edit(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, ["86a1", "86a2"])
    tasks = sign_drafts(fleet)
    poll(fleet, workspace)
    with fleet.node(LUIS) as node:
        fleet.team.submit(
            node.store,
            "task.updated",
            {"task": tasks["86a1"], "changes": {"title": "Scope rewritten in Agatha"}},
        )
    workspace.edit("86a1", name="Edited in ClickUp", markdown_description="New in ClickUp.")
    workspace.edit("86a2", name="Not worked: followed")
    report = poll(fleet, workspace)
    assert report.updated == 1
    with fleet.node(LUIS) as node:
        doc = node.refresh().doc
    assert doc["tasks"][tasks["86a1"]]["title"] == "Scope rewritten in Agatha"
    assert doc["tasks"][tasks["86a2"]]["title"] == "Not worked: followed"
    [system] = [e for e in events_of(fleet, "task.updated") if e["actor"]["kind"] == "system"]
    assert system["data"]["task"] == tasks["86a2"]
    rows = api(fleet).get(f"/api/t/{TEAM}/clickup/lists/5001/tasks").json()["tasks"]
    assert [(t["id"], t["imported"], t["worked"]) for t in rows] == [
        ("86a1", True, True),
        ("86a2", True, False),
        ("86a4", False, False),
    ]


def test_a_task_with_a_session_is_no_longer_followed_and_cannot_be_imported_again(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, ["86a1"])
    tasks = sign_drafts(fleet)
    with fleet.node(LUIS) as node:
        emitter = node.emitter
        _, result = emitter.emit(
            "session.started",
            emitter.agent_actor("claude-code"),
            {"task": tasks["86a1"], "trace_level": 2},
        )
    assert result.status.value == "valid"
    workspace.edit("86a1", name="Edited in ClickUp")
    workspace.seen.clear()
    assert poll(fleet, workspace).updated == 0
    assert workspace.seen == []  # its only list holds no followed task: no request
    assert events_of(fleet, "task.updated") == []
    again = api(fleet).post(
        f"/api/t/{TEAM}/clickup/import",
        json={"list_id": "5001", "initiative": fleet.initiative, "tasks": ["86a1"]},
    )
    assert again.status_code == 409 and "already imported: 86a1" in again.json()["detail"]
    assert len(events_of(fleet, "task.proposed")) == 1


# -- the status in ClickUp (Agatha decision sha256:325da99f…) ------------------------


def start_session(fleet: Fleet, task: str) -> None:
    with fleet.node(LUIS) as node:
        emitter = node.emitter
        _, result = emitter.emit(
            "session.started", emitter.agent_actor("claude-code"), {"task": task, "trace_level": 2}
        )
    assert result.status.value == "valid"


def puts(workspace: Workspace) -> list[tuple[str, Any]]:
    return [(s.path, s.body) for s in workspace.seen if s.method == "PUT"]


def test_a_status_is_chosen_per_list_from_its_statuses(fleet: Fleet, workspace: Workspace) -> None:
    client = api(fleet)
    path = f"/api/t/{TEAM}/clickup/lists/5001/working"
    assert client.get(f"/api/t/{TEAM}/clickup/lists/5001").json()["working_status"] is None
    assert client.put(path, json={"status": "done"}).status_code == 422
    chosen = client.put(path, json={"status": "in progress"})
    assert chosen.status_code == 200 and chosen.json() == {"working_status": "in progress"}
    assert client.get(f"/api/t/{TEAM}/clickup/lists/5001").json()["working_status"] == "in progress"
    assert client.get(f"/api/t/{TEAM}/clickup/lists/5002").json()["working_status"] is None
    assert client.put(path, json={"status": None}).json() == {"working_status": None}
    assert client.get(f"/api/t/{TEAM}/clickup/lists/5001").json()["working_status"] is None
    assert puts(workspace) == []  # choosing writes nothing to ClickUp


def test_a_worked_task_is_set_to_the_chosen_status_once(fleet: Fleet, workspace: Workspace) -> None:
    api(fleet).put(f"/api/t/{TEAM}/clickup/lists/5001/working", json={"status": "in progress"})
    imported(fleet, ["86a1", "86a4"])
    tasks = sign_drafts(fleet)
    poll(fleet, workspace)
    assert puts(workspace) == []  # imported, not worked: ClickUp is not written
    start_session(fleet, tasks["86a1"])
    report = poll(fleet, workspace)
    assert report.statuses == 1
    assert puts(workspace) == [("/api/v2/task/86a1", {"status": "in progress"})]
    assert workspace.tasks["86a1"]["status"]["status"] == "in progress"
    # Written once: a person moves it back in ClickUp, and Agatha leaves it there.
    workspace.edit("86a1", status={"status": "to do", "type": "open"})
    assert poll(fleet, workspace).statuses == 0
    assert len(puts(workspace)) == 1
    assert workspace.tasks["86a1"]["status"]["status"] == "to do"


def test_a_list_with_no_status_chosen_is_never_written(fleet: Fleet, workspace: Workspace) -> None:
    imported(fleet, ["86b1"], list_id="5002")
    tasks = sign_drafts(fleet)
    start_session(fleet, tasks["86b1"])
    assert poll(fleet, workspace).statuses == 0
    assert puts(workspace) == []


def test_a_rate_limit_or_a_refusal_is_retried_at_the_next_poll_without_duplicating(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, ["86a1"])
    tasks = sign_drafts(fleet)
    poll(fleet, workspace)
    start_session(fleet, tasks["86a1"])
    home = fleet.homes[LUIS]
    book = Bookkeeping.load(home, TEAM)
    book.working["5001"] = "removed from the list since"  # ClickUp refuses it
    book.save(home, TEAM)
    refused = poll(fleet, workspace)
    assert refused.statuses == 0 and "status not set" in refused.notes[0]
    api(fleet).put(f"/api/t/{TEAM}/clickup/lists/5001/working", json={"status": "in progress"})
    workspace.answers = [429]
    stopped = poll(fleet, workspace)
    assert stopped.statuses == 0 and "stopped" in stopped.notes[0]
    assert poll(fleet, workspace).statuses == 1
    assert poll(fleet, workspace).statuses == 0
    answered = [s for s in workspace.seen if s.method == "PUT"]
    assert [s.body["status"] for s in answered] == [
        "removed from the list since",
        "in progress",
        "in progress",
    ]  # refused, rate-limited, then written: one write ClickUp took
    assert Bookkeeping.load(home, TEAM).written == {"86a1"}


# -- the token -----------------------------------------------------------------------


def test_the_token_never_appears_in_a_response_a_log_line_or_an_event(
    fleet: Fleet, workspace: Workspace, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    workspace.edit("86a1", markdown_description=f"pasted by mistake: {TOKEN}")
    client = api(fleet)
    texts = [
        client.get(f"/api/t/{TEAM}/clickup").text,
        client.get(f"/api/t/{TEAM}/clickup/spaces/7001").text,
        client.get(f"/api/t/{TEAM}/clickup/lists/5001/tasks").text,
        client.post(
            f"/api/t/{TEAM}/clickup/import",
            json={"list_id": "5001", "initiative": fleet.initiative, "tasks": ["86a1"]},
        ).text,
    ]
    sign_drafts(fleet)
    workspace.answers = [500]
    texts.append(json.dumps(poll_all(fleet.homes[LUIS])))
    set_token(fleet.homes[LUIS], TEAM, "pk_refused_token")
    texts.append(client.get(f"/api/t/{TEAM}/clickup/spaces/7001").text)
    texts.append(json.dumps(poll_all(fleet.homes[LUIS])))
    with fleet.node(LUIS) as node:
        stored = [json.dumps(e) for e in node.store.valid_events()]
    [proposed] = events_of(fleet, "task.proposed")[-1:]
    for text in [*texts, *stored, caplog.text]:
        assert TOKEN not in text and "pk_refused_token" not in text
    assert "[REDACTED]" in brief(fleet, proposed["content"])


def test_the_token_is_a_private_file_and_a_shared_one_serves_every_team(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = fleet.homes[ANA]
    assert read_token(home, TEAM) is None
    monkeypatch.setattr("sys.stdin", io.StringIO("pk_from_stdin\n"))
    assert main(["--home", str(home.root), "clickup", "token", "--team", TEAM]) == 0
    path = home.clickup_token_path(TEAM)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert read_token(home, TEAM) == "pk_from_stdin"
    path.unlink()
    set_token(home, None, "pk_shared")
    assert read_token(home, TEAM) == "pk_shared"
    assert "pk_" not in home.config_path.read_text(encoding="utf-8")


def test_the_cli_records_a_list_as_a_fixture(
    fleet: Fleet, workspace: Workspace, tmp_path: Path
) -> None:
    out = tmp_path / "recorded.json"
    home: Home = fleet.homes[LUIS]
    argv = ["--home", str(home.root), "clickup", "record", "--team", TEAM]
    argv += ["--workspace", "9001", "--space", "7001", "--list", "5001", "-o", str(out)]
    assert main(argv) == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    assert doc["synthetic"] is False and len(doc["tasks"]) == 4
    assert TOKEN not in out.read_text(encoding="utf-8")
