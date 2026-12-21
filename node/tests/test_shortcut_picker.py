"""The Shortcut picker on a node (spec 06, "Shortcut connector"; decision 0192).

A person browses the token's Shortcut workspace through the node's routes,
imports the stories they pick as system proposals with their `task.created`
drafts, and the connector's poll then follows the edits of those stories, even
outside a mapped epic. Shortcut is never called: `shortcutkit.Workspace` answers
from `integrations/shortcut/tests/fixtures`, over HTTP on loopback for the routes
(as `agatha serve` would reach the API).
"""

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from agatha_node.api import create_app
from agatha_node.content import Content
from agatha_node.drafts import person_drafts, remove
from agatha_node.shortcut import PollReport, poll_all, poll_team, read_token, set_token
from agatha_node.shortcut_picker import API_ENV, IMPORT_MAX
from fastapi.testclient import TestClient
from nodekit import Fleet, found_team
from shortcutkit import TOKEN, Workspace

LUIS = "n_luis_mac"
ANA = "n_ana_mac"
TEAM = "tm_test"
PAYMENTS = "5f0a1b2c-0000-4000-8000-000000000001"
WEB = "5f0a1b2c-0000-4000-8000-000000000002"
ANA_SC = "6a0b1c2d-0000-4000-8000-0000000000a1"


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


def imported(fleet: Fleet, chosen: list[int], source: str | None = None) -> dict[str, Any]:
    response = api(fleet).post(
        f"/api/t/{TEAM}/shortcut/import",
        json={"initiative": fleet.initiative, "stories": chosen, "source": source},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def stories(fleet: Fleet, **params: Any) -> dict[str, Any]:
    response = api(fleet).get(f"/api/t/{TEAM}/shortcut/stories", params=params)
    assert response.status_code == 200, response.text
    return dict(response.json())


def ids(fleet: Fleet, **params: Any) -> list[int]:
    return [s["id"] for s in stories(fleet, **params)["stories"]]


def proposals(fleet: Fleet, node: str = LUIS) -> dict[int, tuple[str, dict[str, Any]]]:
    """Story id -> (proposal id, its document)."""
    with fleet.node(node) as team_node:
        doc = team_node.refresh().doc
    return {
        anchor["id"]: (proposal_id, proposal)
        for proposal_id, proposal in doc["task_proposals"].items()
        for anchor in proposal["tracker"]
    }


def sign_drafts(fleet: Fleet) -> dict[int, str]:
    """The person signs their acceptance drafts (with the test kit's key, as the
    passkey would on the Sign page): story -> Agatha task."""
    home = fleet.homes[LUIS]
    tasks = {}
    with fleet.node(LUIS) as node:
        by_proposal = {p: s for s, (p, _) in proposals(fleet).items()}
        for draft in person_drafts(home, TEAM, "p_luis"):
            data = draft.body["data"]
            event = fleet.team.submit(node.store, "task.created", data)
            tasks[by_proposal[data["proposal"]]] = str(event["id"])
            remove(home, draft)
        node.refresh()
    return tasks


def poll(fleet: Fleet, workspace: Workspace, budget: int = 100) -> PollReport:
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


def test_the_page_learns_the_workspace_never_the_token(fleet: Fleet, workspace: Workspace) -> None:
    found = api(fleet).get(f"/api/t/{TEAM}/shortcut").json()
    assert found["configured"] is True and found["can_import"] is True
    assert found["workspace"] == "Agatha test"
    assert [i["id"] for i in found["initiatives"]] == [fleet.initiative]
    assert found["import_max"] == IMPORT_MAX == 32
    assert TOKEN not in json.dumps(found)
    # Ana's node has no token of its own and none shared.
    assert api(fleet, ANA).get(f"/api/t/{TEAM}/shortcut").json()["configured"] is False


def test_the_workspace_lists_teams_epics_iterations_states_labels_and_members(
    fleet: Fleet, workspace: Workspace
) -> None:
    found = api(fleet).get(f"/api/t/{TEAM}/shortcut/workspace").json()
    assert found["teams"] == [{"id": PAYMENTS, "name": "Payments"}, {"id": WEB, "name": "Web"}]
    assert [e["id"] for e in found["epics"]] == [500, 600]  # 700 is archived
    assert [i["name"] for i in found["iterations"]] == ["Sprint 7", "Sprint 6"]
    assert [(s["name"], s["type"]) for s in found["states"]] == [
        ("Backlog", "unstarted"),
        ("In Development", "started"),
        ("Done", "done"),
    ]
    assert found["labels"] == ["agatha:open", "backend", "spike", "web"]
    assert [m["name"] for m in found["members"]] == ["Ana Pérez", "Bruno Lima"]


def test_stories_of_a_team_an_epic_an_iteration_or_a_search(
    fleet: Fleet, workspace: Workspace
) -> None:
    assert ids(fleet, epic=500) == [101, 102, 103]  # 104 is archived
    assert ids(fleet, group=WEB) == [201, 301, 302]  # 303 is done
    assert ids(fleet, iteration=7) == [101, 102, 301, 302]
    assert ids(fleet, query="board") == [301, 302]
    [row] = [s for s in stories(fleet, epic=500)["stories"] if s["id"] == 101]
    assert row == {
        "id": 101,
        "name": "Retry failed charges",
        "url": "https://app.shortcut.com/agatha-test/story/101",
        "state": 500001,
        "done": False,
        "labels": ["backend"],
        "owners": [ANA_SC],
        "epic": 500,
        "imported": False,
        "proposed": False,
        "worked": False,
    }
    # One source at a time.
    client = api(fleet)
    assert client.get(f"/api/t/{TEAM}/shortcut/stories").status_code == 422
    both = client.get(f"/api/t/{TEAM}/shortcut/stories", params={"epic": 500, "query": "x"})
    assert both.status_code == 422


def test_filters_by_state_label_owner_and_done(fleet: Fleet, workspace: Workspace) -> None:
    assert ids(fleet, group=WEB, include_done="true") == [201, 301, 302, 303]
    assert ids(fleet, group=WEB, state=500002) == [302]
    assert ids(fleet, iteration=7, label="web") == [301, 302]
    assert ids(fleet, iteration=7, owner=ANA_SC) == [101, 301]
    sent = json.loads(workspace.requests[-1].content)
    assert sent["owner_ids"] == [ANA_SC] and sent["archived"] is False
    assert sent["workflow_state_types"] == ["backlog", "unstarted", "started"]
    assert sent["includes_description"] is False
    # A search takes the same filters, applied to its results.
    assert ids(fleet, query="the", include_done="true") == [102, 301, 302, 303]
    assert ids(fleet, query="the") == [102, 301, 302]
    assert ids(fleet, query="the", owner=ANA_SC, include_done="true") == [301, 303]


def test_a_search_pages_with_shortcuts_next_token(fleet: Fleet, workspace: Workspace) -> None:
    for i in range(30):
        story_id = 900 + i
        workspace.stories[story_id] = {
            **workspace.stories[102],
            "id": story_id,
            "name": f"Generated story {i}",
            "app_url": f"https://app.shortcut.com/agatha-test/story/{story_id}",
        }
    first = stories(fleet, query="generated")
    assert len(first["stories"]) == 25 and first["next"] == "25"
    second = stories(fleet, query="generated", next=first["next"])
    assert len(second["stories"]) == 5 and second["next"] is None
    assert workspace.requests[-1].url.params["next"] == "25"


# -- import ------------------------------------------------------------------------


def test_importing_a_selection_gives_exactly_the_chosen_stories(
    fleet: Fleet, workspace: Workspace
) -> None:
    made = imported(fleet, [301, 101], source=f"group:{WEB}")
    found = proposals(fleet)
    assert sorted(found) == [101, 301]
    for story_id, (_, proposal) in found.items():
        assert proposal["proposed_by"] == {"node": LUIS, "source": "shortcut"}
        assert proposal["state"] == "proposed"
        assert proposal["tracker"] == [
            {
                "kind": "tracker",
                "system": "shortcut",
                "type": "story",
                "id": story_id,
                "url": f"https://app.shortcut.com/agatha-test/story/{story_id}",
            }
        ]
    [proposed] = [e for e in events_of(fleet, "task.proposed") if e["id"] == found[301][0]]
    assert proposed["actor"] == {"kind": "system", "node": LUIS, "source": "shortcut"}
    assert brief(fleet, proposed["content"]) == workspace.stories[301]["description"]
    shown = made["drafts"]
    assert [d["type"] for d in shown] == ["task.created", "task.created"]
    assert [d["data"]["proposal"] for d in shown] == [found[301][0], found[101][0]]
    assert all(d["person"] == "p_luis" for d in shown)
    # The page remembers the initiative chosen for where they were picked.
    status = api(fleet).get(f"/api/t/{TEAM}/shortcut").json()
    assert status["defaults"] == {f"group:{WEB}": fleet.initiative}
    rows = stories(fleet, iteration=7)["stories"]
    assert [(s["id"], s["proposed"], s["imported"]) for s in rows] == [
        (101, True, False),
        (102, False, False),
        (301, True, False),
        (302, False, False),
    ]
    assert sorted(sign_drafts(fleet)) == [101, 301]
    rows = stories(fleet, iteration=7)["stories"]
    assert [s["imported"] for s in rows] == [True, False, True, False]


def test_importing_again_is_refused_never_duplicated(fleet: Fleet, workspace: Workspace) -> None:
    imported(fleet, [301])
    client = api(fleet)
    body = {"initiative": fleet.initiative, "stories": [301, 302]}
    waiting = client.post(f"/api/t/{TEAM}/shortcut/import", json=body)
    assert waiting.status_code == 409 and "301" in waiting.json()["detail"]
    sign_drafts(fleet)
    again = client.post(f"/api/t/{TEAM}/shortcut/import", json=body)
    assert again.status_code == 409 and "already imported: 301" in again.json()["detail"]
    assert len(events_of(fleet, "task.proposed")) == 1


def test_discarded_drafts_or_a_mapped_epics_waiting_proposal_are_accepted_not_proposed_again(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, [302])
    for draft in person_drafts(fleet.homes[LUIS], TEAM, "p_luis"):
        api(fleet).delete(f"/api/drafts/{draft.id}")
    again = imported(fleet, [302])
    assert again["drafts"][0]["data"]["proposal"] == proposals(fleet)[302][0]
    # A mapped epic proposed 102 on its own; picking it drafts its acceptance.
    home = fleet.homes[LUIS]
    config = home.load()
    config.teams[TEAM].shortcut_epics = {"500": fleet.initiative}
    home.save(config)
    poll(fleet, workspace)
    waiting = proposals(fleet)[102][0]
    picked = imported(fleet, [102])
    assert picked["drafts"][0]["data"]["proposal"] == waiting
    assert len([p for p in proposals(fleet) if p == 102]) == 1


def test_a_person_without_dev_cannot_import(fleet: Fleet, workspace: Workspace) -> None:
    set_token(fleet.homes[ANA], TEAM, TOKEN)
    with fleet.node(ANA) as node:
        fleet.team.submit(
            node.store, "role.revoked", {"person": "p_ana", "role": "dev", "scope": "team"}
        )
    client = api(fleet, ANA)
    status = client.get(f"/api/t/{TEAM}/shortcut").json()
    assert (status["configured"], status["can_import"], status["initiatives"]) == (True, False, [])
    assert "workspace" not in status
    assert client.get(f"/api/t/{TEAM}/shortcut/workspace").status_code == 403
    assert client.get(f"/api/t/{TEAM}/shortcut/stories", params={"epic": 500}).status_code == 403
    refused = client.post(
        f"/api/t/{TEAM}/shortcut/import",
        json={"initiative": fleet.initiative, "stories": [101]},
    )
    assert refused.status_code == 403
    assert proposals(fleet, ANA) == {}


def test_one_import_holds_at_most_32_stories_and_no_archived_one(
    fleet: Fleet, workspace: Workspace
) -> None:
    client = api(fleet)
    path = f"/api/t/{TEAM}/shortcut/import"
    many = list(range(1000, 1000 + IMPORT_MAX + 1))
    body = {"initiative": fleet.initiative, "stories": many}
    assert client.post(path, json=body).status_code == 422
    assert workspace.requests == []  # refused before Shortcut is asked
    archived = client.post(path, json={"initiative": fleet.initiative, "stories": [101, 104]})
    assert archived.status_code == 409 and "104 is archived" in archived.json()["detail"]
    assert proposals(fleet) == {}


# -- updates -----------------------------------------------------------------------


def test_edits_of_picked_stories_are_followed_without_a_mapped_epic(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, [301, 302])
    tasks = sign_drafts(fleet)
    first = poll(fleet, workspace)  # each accepted story read once, then labeled
    assert first.updated == 0 and first.proposed == 0
    assert workspace.labels_of(301) == ["web", "agatha:open"]
    workspace.requests.clear()
    quiet = poll(fleet, workspace)
    assert (quiet.updated, quiet.requests) == (0, 1)  # one listing since the last poll
    assert "updated_at_start" in json.loads(workspace.requests[0].content)
    workspace.edit(301, name="Board columns from the projection")
    workspace.edit(302, description="Arrows move between cards.")
    report = poll(fleet, workspace)
    assert report.updated == 2 and report.proposed == 0
    updates = {e["data"]["task"]: e for e in events_of(fleet, "task.updated")}
    assert updates[tasks[301]]["data"]["changes"] == {"title": "Board columns from the projection"}
    assert brief(fleet, updates[tasks[302]]["content"]) == "Arrows move between cards."
    for event in updates.values():
        assert event["actor"] == {"kind": "system", "node": LUIS, "source": "shortcut"}
    # Seen once; a story nobody picked is never proposed from the picker's path.
    workspace.edit(201, name="Nobody picked me")
    later = poll(fleet, workspace)
    assert (later.updated, later.proposed) == (0, 0)
    assert sorted(proposals(fleet)) == [301, 302]


def test_a_team_with_no_epic_and_nothing_accepted_makes_no_request(
    fleet: Fleet, workspace: Workspace
) -> None:
    home = fleet.homes[LUIS]
    assert poll_team(home, TEAM, lambda token: workspace.client()) is None
    imported(fleet, [301])  # proposed, not accepted yet
    workspace.requests.clear()
    assert poll_team(home, TEAM, lambda token: workspace.client()) is None
    assert workspace.requests == []


# -- the token -----------------------------------------------------------------------


def test_the_token_never_appears_in_a_response_a_log_line_or_an_event(
    fleet: Fleet, workspace: Workspace, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    workspace.edit(301, description=f"pasted by mistake: {TOKEN}")
    client = api(fleet)
    texts = [
        client.get(f"/api/t/{TEAM}/shortcut").text,
        client.get(f"/api/t/{TEAM}/shortcut/workspace").text,
        client.get(f"/api/t/{TEAM}/shortcut/stories", params={"group": WEB}).text,
        client.post(
            f"/api/t/{TEAM}/shortcut/import",
            json={"initiative": fleet.initiative, "stories": [301]},
        ).text,
    ]
    sign_drafts(fleet)
    workspace.answers = [500]
    texts.append(json.dumps(poll_all(fleet.homes[LUIS])))
    set_token(fleet.homes[LUIS], TEAM, "refused-token-not-a-secret")
    refused = client.get(f"/api/t/{TEAM}/shortcut/workspace")
    assert refused.status_code == 502 and "refused" in refused.json()["detail"]
    texts.append(refused.text)
    texts.append(client.get(f"/api/t/{TEAM}/shortcut").text)
    texts.append(json.dumps(poll_all(fleet.homes[LUIS])))
    with fleet.node(LUIS) as node:
        stored = [json.dumps(e) for e in node.store.valid_events()]
    [proposed] = events_of(fleet, "task.proposed")
    for text in [*texts, *stored, caplog.text]:
        assert TOKEN not in text and "refused-token-not-a-secret" not in text
    assert "[REDACTED]" in brief(fleet, proposed["content"])


def test_a_shared_token_serves_every_team(fleet: Fleet) -> None:
    home = fleet.homes[ANA]
    assert read_token(home, TEAM) is None
    set_token(home, None, "shared-token")
    assert read_token(home, TEAM) == "shared-token"
    set_token(home, TEAM, "own-token")
    assert read_token(home, TEAM) == "own-token"
    config = home.config_path.read_text(encoding="utf-8")
    assert "shared-token" not in config and "own-token" not in config


# -- worked in Agatha (record 0191, as for ClickUp) ---------------------------------------


def test_a_task_worked_in_agatha_is_not_overwritten_and_the_picker_says_so(
    fleet: Fleet, workspace: Workspace
) -> None:
    imported(fleet, [301, 302])
    tasks = sign_drafts(fleet)
    poll(fleet, workspace)
    with fleet.node(LUIS) as node:
        fleet.team.submit(
            node.store,
            "task.updated",
            {"task": tasks[301], "changes": {"title": "Scope rewritten in Agatha"}},
        )
    workspace.edit(301, name="Edited in Shortcut", description="New in Shortcut.")
    workspace.edit(302, name="Not worked: followed")
    report = poll(fleet, workspace)
    assert report.updated == 1
    system = [e for e in events_of(fleet, "task.updated") if e["actor"]["kind"] == "system"]
    assert [e["data"]["task"] for e in system] == [tasks[302]]
    with fleet.node(LUIS) as node:
        doc = node.refresh().doc
    assert doc["tasks"][tasks[301]]["title"] == "Scope rewritten in Agatha"
    # Its label still follows the task's state.
    assert "agatha:open" in workspace.labels_of(301)
    rows = {s["id"]: s for s in stories(fleet, group=WEB)["stories"]}
    assert (rows[301]["imported"], rows[301]["worked"]) == (True, True)
    assert (rows[302]["imported"], rows[302]["worked"]) == (True, False)
    again = api(fleet).post(
        f"/api/t/{TEAM}/shortcut/import", json={"initiative": fleet.initiative, "stories": [301]}
    )
    assert again.status_code == 409


def test_a_mapped_epics_task_worked_in_agatha_is_not_overwritten(
    fleet: Fleet, workspace: Workspace
) -> None:
    home = fleet.homes[LUIS]
    config = home.load()
    config.teams[TEAM].shortcut_epics = {"500": fleet.initiative}
    home.save(config)
    poll(fleet, workspace)
    proposal, found = proposals(fleet)[101]
    with fleet.node(LUIS) as node:
        task = fleet.team.submit(
            node.store,
            "task.created",
            {"initiative": fleet.initiative, "title": found["title"], "proposal": proposal},
        )["id"]
        _, result = node.emitter.emit(
            "session.started",
            node.emitter.agent_actor("claude-code"),
            {"task": task, "trace_level": 2},
        )
    assert result.status.value == "valid"
    poll(fleet, workspace)
    workspace.edit(101, name="Renamed in Shortcut")
    assert poll(fleet, workspace).updated == 0
