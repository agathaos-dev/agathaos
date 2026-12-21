"""New tasks and new initiatives from the web (W1; decision 0133).

The Board says what its viewer may create, read from core: an initiative when they
are a decider of the team, a task in each initiative where they are a dev, with the
decisions such a task may implement. The node drafts `task.created` with no
proposal (its brief sealed into the draft's content) and `initiative.created`; an
initiative's brief is an `initiative.updated` drafted on the unsigned
`initiative.created`, so both are signed in one batch on the Sign page.
"""

from pathlib import Path
from typing import Any

import pytest
from agatha_node import drafts, inbox
from test_web_briefs import BRIEF, TEAM, World

NEW = {"title": "Payments", "repos": ["github.com/acme/pay"], "priority": 2}


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def created(world: World, type_: str, data: dict[str, Any], brief: str | None = None) -> Any:
    made = world.draft(type_, data, brief)
    assert made.status_code == 201, made.text
    return made.json()["draft"]


def test_the_board_says_what_its_viewer_may_create(world: World) -> None:
    decision = world.decision("Backoff")
    rejected = world.decision("Rejected")
    world.signed("decision.rejected", {"proposal": rejected})
    board = world.get("board", world.web)
    assert board["actions"] == ["initiative.created"]
    [initiative] = board["initiatives"]
    assert initiative["actions"] == ["initiative.updated", "task.created"]
    assert initiative["decisions"] == [{"id": decision, "subject": "Backoff", "state": "proposed"}]
    page = world.get(f"initiatives/{world.initiative}", world.web)
    assert page["actions"] == ["initiative.updated", "task.created"]
    assert page["decisions"] == initiative["decisions"]

    world.signed("initiative.cancelled", {"initiative": world.initiative})
    [initiative] = world.get("board", world.web)["initiatives"]
    assert initiative["actions"] == [] and "decisions" not in initiative
    assert world.get(f"initiatives/{world.initiative}", world.web)["decisions"] == []


def test_a_new_task_from_the_board_carries_its_brief_and_decisions(world: World) -> None:
    decision = world.decision("Backoff")
    data = {"initiative": world.initiative, "title": "Retries", "implements": [decision]}
    draft = created(world, "task.created", data, BRIEF)
    assert draft["type"] == "task.created" and draft["data"] == data
    assert draft["content"] == {"kind": "task.brief", "state": "available", "text": BRIEF}
    task = world.sign(draft["id"])

    board = world.get("board", world.web)
    cards = board["initiatives"][0]["tasks"]
    assert {"id": task, "title": "Retries", "state": "open"} == {
        k: v for k, v in cards[-1].items() if k in ("id", "title", "state")
    }
    shown = world.get(f"tasks/{task}", world.web)
    assert shown["brief"]["text"] == BRIEF and shown["brief"]["event"] == task
    assert [d["id"] for d in shown["implements"]] == [decision]
    # A task with no brief is a plain task.created.
    bare = created(world, "task.created", {"initiative": world.initiative, "title": "Bare"})
    assert "content" not in bare or bare["content"] is None


def test_a_new_initiative_and_its_brief_are_signed_in_one_batch(world: World) -> None:
    initiative = created(world, "initiative.created", NEW)
    assert initiative["data"] == NEW
    brief = created(
        world,
        "initiative.updated",
        {"initiative": initiative["id"], "changes": {}},
        "Take payments.",
    )
    assert brief["content"]["text"] == "Take payments."
    again = world.draft(
        "initiative.updated", {"initiative": initiative["id"], "changes": {}}, "Again"
    )
    assert again.status_code == 409 and "already acts" in again.json()["detail"]
    # Signed in order, as a batch stores them.
    created_id = world.sign(initiative["id"])
    world.sign(brief["id"])
    shown = world.get(f"initiatives/{created_id}", world.web)
    assert shown["initiative"] == NEW | {"state": "open"}
    assert shown["brief"]["text"] == "Take payments."
    assert [i["title"] for i in world.get("board", world.web)["initiatives"]] == [
        "Initiative",
        "Payments",
    ]


def test_discarding_a_new_initiative_discards_its_brief(world: World) -> None:
    initiative = created(world, "initiative.created", NEW)
    created(world, "initiative.updated", {"initiative": initiative["id"], "changes": {}}, "B")
    found = drafts.find(world.home, initiative["id"])
    assert found is not None
    with world.node() as node:
        gone = node.discard(found)
    assert [d.body["type"] for d in gone.discarded] == ["initiative.created", "initiative.updated"]


def test_what_the_new_forms_cannot_draft(world: World) -> None:
    missing = f"sha256:{'3' * 64}"
    unknown = world.draft("task.created", {"initiative": missing, "title": "T"}, "x")
    assert unknown.status_code == 409 and "no initiative" in unknown.json()["detail"]
    no_decision = world.draft(
        "task.created", {"initiative": world.initiative, "title": "T", "implements": [missing]}
    )
    assert no_decision.status_code == 409 and "no decision" in no_decision.json()["detail"]
    empty = world.draft("task.created", {"initiative": world.initiative, "title": "T"}, " ")
    assert empty.status_code == 422 and "empty" in empty.json()["detail"]
    slug = world.draft("initiative.created", NEW | {"repos": ["https://github.com/acme/pay"]})
    assert slug.status_code == 422
    no_title = world.draft("initiative.created", {"repos": [], "priority": 1})
    assert no_title.status_code == 422
    briefed = world.draft("initiative.created", NEW, "a brief")
    assert briefed.status_code == 422 and "carries no brief" in briefed.json()["detail"]
    # An initiative.updated names a signed initiative or an initiative.created draft.
    stray = world.draft("initiative.updated", {"initiative": missing, "changes": {}}, "x")
    assert stray.status_code == 409 and "no initiative" in stray.json()["detail"]
    # Without a web session or the API token, no draft.
    response = world.client.post(
        f"/api/t/{TEAM}/drafts", json={"type": "initiative.created", "data": NEW}
    )
    assert response.status_code == 401

    world.signed("initiative.cancelled", {"initiative": world.initiative})
    cancelled = world.draft("task.created", {"initiative": world.initiative, "title": "T"})
    assert cancelled.status_code == 409 and "cancelled" in cancelled.json()["detail"]


def test_who_may_create_is_read_from_core(world: World) -> None:
    # A dev of the team creates tasks, not initiatives; an observer neither
    # (core/tests/test_task_view.py).
    with world.node() as node:
        doc = node.refresh().doc
    roles = doc["roles"] | {"p_dev": {"team": ["dev"]}, "p_obs": {"team": ["observer"]}}
    doc = doc | {"roles": roles}
    task = {"initiative": world.initiative, "title": "T"}
    with pytest.raises(inbox.ActionRefused, match="cannot create an initiative") as refused:
        inbox.check_action(doc, "p_dev", "initiative.created", NEW, [])
    assert refused.value.status == 409
    inbox.check_action(doc, "p_dev", "task.created", task, [])
    with pytest.raises(inbox.ActionRefused, match="cannot create a task"):
        inbox.check_action(doc, "p_obs", "task.created", task, [])
