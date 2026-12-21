"""The decision graph, as the node serves it (decision record 0195).

`GET /api/t/{team}/decision-graph` gives the decisions as nodes with their links,
their points among the merges, their areas and lineage (decision record 0198),
`GET /api/t/{team}/decisions/{id}/after` the merges after a decision's point, newest
first, and `GET /api/t/{team}/decisions/{id}/led-to` the decisions that led to it,
nearest first, computed by core from the State and the log. All are read-only and
sit behind the Progress page's read access: on a hosted node an observer signed in
reads them, and nobody reads them without a login.
"""

from pathlib import Path
from typing import Any

import pytest
from test_board_history_api import emitted, new_task
from test_decision_view import signed_by_luis
from test_hosted import TEAM, HostedTeam, client_of, login
from test_inbox_drafts import TEAM as LOCAL_TEAM
from test_inbox_drafts import World
from test_progress_api import hosted_home

REPO = "github.com/acme/api"
UNKNOWN = "sha256:" + "0" * 64


@pytest.fixture
def world(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> World:
    return World(tmp_path, capsys)


def merged(world: World, number: int, **data: Any) -> str:
    fields = {"kind": "pr_merged", "repo": REPO, "ref": number, "anchors": [], **data}
    return emitted(world, "delivery.observed", fields)


def graph_of(world: World) -> dict[str, Any]:
    response = world.client.get(f"/api/t/{LOCAL_TEAM}/decision-graph")
    assert response.status_code == 200, response.text
    shown: dict[str, Any] = response.json()
    return shown


def test_the_graph_and_the_merges_after_a_decision(world: World) -> None:
    merged(world, 7, merge_commit="m7")
    signed_by_luis(world, "decision.signed", {"proposal": world.decision, "choice": "b"})
    other = world.agent(
        "decision.proposed",
        {"subject": "Cache", "alternatives": ["LRU"], "recommended": 0, "scope": "team"}
        | {"anchors": []},
    )
    task = signed_by_luis(
        world,
        "task.created",
        {"initiative": world.initiative, "title": "Cache it", "implements": [other]},
    )
    merged(world, 8, merge_commit="m8", task=task)
    merged(world, 9)  # no merge commit
    new_task(world, "Untouched")

    graph = graph_of(world)
    nodes = {d["id"]: d for d in graph["decisions"]}
    assert list(nodes) == [world.decision, other]
    drafts = nodes[world.decision]
    assert drafts["subject"] == "Where drafts live" and drafts["state"] == "signed"
    assert drafts["alternatives"] == ["Files", "SQLite"]
    assert (drafts["recommended"], drafts["choice"], drafts["chosen"]) == (0, 1, "SQLite")
    assert drafts["merges"] == []
    assert drafts["point"]["number"] == 7 and drafts["point"]["merge_commit"] == "m7"
    cache = nodes[other]
    assert cache["state"] == "proposed" and cache["point"] is None
    assert [m["number"] for m in cache["merges"]] == [8]
    assert cache["implemented_by"] == [task] and cache["initiatives"] == [world.initiative]
    assert [(e["number"], e["merge_commit"]) for e in graph["timeline"]] == [
        (7, "m7"),
        (8, "m8"),
        (9, None),
    ]
    assert graph["timeline"][1]["decisions"] == [other]
    assert graph["edges"] == []
    assert graph["initiatives"][world.initiative]["title"] == "Phase 4"
    assert graph["tasks"] == {
        task: {"title": "Cache it", "state": "done", "initiative": world.initiative}
    }

    response = world.client.get(f"/api/t/{LOCAL_TEAM}/decisions/{world.decision}/after")
    assert response.status_code == 200, response.text
    shown = response.json()
    assert shown["decision"] == world.decision and shown["point"]["number"] == 7
    assert [m["number"] for m in shown["merges"]] == [8]
    assert [(m["number"], m["reason"]) for m in shown["unrevertable"]] == [(9, "no_merge_commit")]


def test_after_an_unsigned_or_unknown_decision(world: World) -> None:
    url = f"/api/t/{LOCAL_TEAM}/decisions/{{}}/after"
    response = world.client.get(url.format(world.decision))
    assert response.status_code == 409, response.text
    assert response.json()["reason"] == "not_signed"
    assert "only a signed decision" in response.json()["detail"]
    signed_by_luis(world, "decision.signed", {"proposal": world.decision, "choice": "a"})
    response = world.client.get(url.format(world.decision))
    assert response.status_code == 409  # signed, but nothing merged before it
    assert response.json()["reason"] == "no_merge_before"
    assert world.client.get(url.format(UNKNOWN)).status_code == 404
    assert world.client.get(url.format(world.initiative)).status_code == 404


def test_an_observer_signed_in_reads_the_graph_and_nobody_without_a_login(
    tmp_path: Path,
) -> None:
    team = HostedTeam()
    home = hosted_home(tmp_path, team)
    graph_url = f"/api/t/{TEAM}/decision-graph"
    after_url = f"/api/t/{TEAM}/decisions/{UNKNOWN}/after"
    led_to_url = f"/api/t/{TEAM}/decisions/{UNKNOWN}/led-to"
    anonymous = client_of(home)
    assert anonymous.get(graph_url).status_code == 401
    assert anonymous.get(after_url).status_code == 401
    assert anonymous.get(led_to_url).status_code == 401
    observer = client_of(home)
    assert login(observer, team.person("p_obs")).status_code == 200
    response = observer.get(graph_url)
    assert response.status_code == 200, response.text
    assert (response.json()["decisions"], response.json()["timeline"]) == ([], [])
    assert observer.get(after_url).status_code == 404
    assert observer.get(led_to_url).status_code == 404


def proposed(world: World, subject: str, *paths: str) -> str:
    anchors = [{"kind": "file", "repo": REPO, "path": p, "commit": "c0"} for p in paths]
    data = {"subject": subject, "alternatives": ["Yes", "No"], "recommended": 0, "scope": "team"}
    return world.agent("decision.proposed", data | {"anchors": anchors})


def test_the_graph_carries_areas_and_lineage_and_what_led_to_a_decision(world: World) -> None:
    # world.decision, "Where drafts live", anchors src/pay.py
    signed_by_luis(world, "decision.signed", {"proposal": world.decision, "choice": "b"})
    retry = proposed(world, "Retry payments", "src/pay.py", "src/retry.py")
    signed_by_luis(world, "decision.signed", {"proposal": retry, "choice": 0})
    # four more anchored decisions: src/pay.py is in 2 of 6, not more than a third
    others = [proposed(world, f"Other {n}", f"web/page{n}.tsx") for n in range(4)]

    graph = graph_of(world)
    nodes = {d["id"]: d for d in graph["decisions"]}
    assert nodes[retry]["files"] == ["src/pay.py", "src/retry.py"]
    assert (nodes[retry]["area"], nodes[others[0]]["area"]) == ("src", "web")
    assert (nodes[retry]["in_force"], nodes[others[0]]["in_force"]) == (True, False)
    assert nodes[world.decision]["on_path"] and not nodes[others[0]]["on_path"]
    assert graph["areas"] == [{"id": "src", "decisions": 2}, {"id": "web", "decisions": 4}]
    assert graph["present"] == [world.decision, retry]
    assert graph["edges"] == [
        {"from": retry, "to": world.decision, "kind": "builds_on", "files": ["src/pay.py"]}
    ]

    response = world.client.get(f"/api/t/{LOCAL_TEAM}/decisions/{retry}/led-to")
    assert response.status_code == 200, response.text
    assert response.json() == {
        "decision": retry,
        "led_to": [
            {
                "id": world.decision,
                "subject": "Where drafts live",
                "via": [{"from": retry, "kind": "builds_on", "files": ["src/pay.py"]}],
            }
        ],
    }
    response = world.client.get(f"/api/t/{LOCAL_TEAM}/decisions/{world.decision}/led-to")
    assert response.json() == {"decision": world.decision, "led_to": []}


def test_led_to_an_unknown_decision(world: World) -> None:
    url = f"/api/t/{LOCAL_TEAM}/decisions/{{}}/led-to"
    response = world.client.get(url.format(UNKNOWN))
    assert response.status_code == 404
    assert response.json() == {"detail": f"no decision {UNKNOWN}"}
    assert world.client.get(url.format(world.initiative)).status_code == 404
