"""Briefs, rationale and implementation in the web's views (phase 6, T5b; decision 0121).

The Task view reads what an agent reads in `agatha_task_context`: the task's brief
with who wrote it, the decisions it implements (choice, rule and whether it is in
force, implementation, where its supersession chain ends, rationale), the open
questions about it and its dependencies. The Decision view adds the decision's
rationale and the tasks that implement it with their states, next to core's
`implementation`; an initiative's page shows its brief and tasks. Plaintext goes
only to a caller with the API token or a web session. From the page, a person
updates a task (title, `implements`, brief) and an initiative's brief through
drafts signed on the Sign page.
"""

from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_encode
from agatha_core.validate import Status
from agatha_node import drafts
from agatha_node.access import AccountSessions
from agatha_node.api import create_app
from agatha_node.config import Credential
from agatha_node.content import Content
from agatha_node.team import TeamNode
from fastapi.testclient import TestClient
from nodekit import credential_id, found_team

TEAM = "tm_test"
REPO = "github.com/acme/api"
PR = {"kind": "pr", "repo": REPO, "number": 7}
BRIEF = "## Scope\n\nRetry with **backoff**.\n\n- three retries at most"
RATIONALE = "Fixed delays pile up retries after an outage."
RULE = {"kind": "must_not_depend", "from": "src/pay/**", "to": "src/web/**"}
LOCKED = {"state": "unavailable", "reason": "no_access"}


class World:
    """A team (founder p_luis, decider and dev) whose node reads separable content."""

    def __init__(self, tmp_path: Path) -> None:
        self.fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"}, encryption=True)
        self.home = self.fleet.homes["n_luis_mac"]
        config = self.home.load()  # the founder's passkey, as if registered on this node
        luis = self.fleet.team.people["p_luis"]
        config.credentials[b64url_encode(credential_id(luis))] = Credential(
            luis.key, "p_luis", luis.public_key()
        )
        self.home.save(config)
        sessions = AccountSessions.open(self.home)
        self.client = TestClient(create_app(self.home, logins=sessions))
        self.web = {"cookie": f"agatha_login={sessions.mint_local()}"}
        self.initiative = self.fleet.initiative

    def node(self) -> TeamNode:
        return TeamNode(self.home, TEAM)

    def sign(self, draft: drafts.Draft | str) -> str:
        """Sign a draft with the founder's software passkey, as the Sign page does."""
        found = drafts.find(self.home, draft) if isinstance(draft, str) else draft
        assert found is not None and found.id is not None
        person = self.fleet.team.people["p_luis"]
        event = drafts.signed_event(found, person.authenticator.signature_for(found.id, person.key))
        with self.node() as node:
            result = node.submit(event)
        assert result.status is Status.VALID, result
        drafts.remove(self.home, found)
        return found.id

    def signed(self, type_: str, data: dict[str, Any], brief: str | None = None) -> str:
        with self.node() as node:
            draft = node.draft(type_, data, brief)
        return self.sign(draft)

    def emit(self, type_: str, data: dict[str, Any], text: str | None = None) -> str:
        """An event of claude-code (or of the node, for a delivery), with `text` as the
        rationale it carries."""
        with self.node() as node:
            doc = node.refresh().doc
            content = None
            if text is not None:
                plain = {"kind": "decision.rationale", "text": text}
                content = Content(node, doc).seal(data["scope"], plain)
            emitter = node.emitter
            actor = (
                emitter.system_actor("github")
                if type_ == "delivery.observed"
                else emitter.agent_actor("claude-code")
            )
            event, result = emitter.emit(type_, actor, data, content)
        assert result.status is Status.VALID, result
        return str(event["id"])

    def decision(self, subject: str, rule: dict[str, Any] | None = None) -> str:
        data: dict[str, Any] = {
            "subject": subject,
            "alternatives": ["exponential", "fixed"],
            "recommended": 0,
            "scope": "team",
            "anchors": [],
        }
        if rule is not None:
            data["rule"] = rule
        return self.emit("decision.proposed", data, RATIONALE)

    def get(self, path: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
        response = self.client.get(f"/api/t/{TEAM}/{path}", headers=headers)
        assert response.status_code == 200, response.text
        shown: dict[str, Any] = response.json()
        return shown

    def draft(self, type_: str, data: dict[str, Any], brief: str | None = None) -> Any:
        body: dict[str, Any] = {"type": type_, "data": data}
        if brief is not None:
            body["brief"] = brief
        return self.client.post(f"/api/t/{TEAM}/drafts", json=body, headers=self.web)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_the_task_view_shows_the_brief_decisions_questions_and_dependencies(
    world: World,
) -> None:
    decision = world.decision("Backoff", RULE)
    world.signed("decision.signed", {"proposal": decision, "choice": 0})
    data = {"initiative": world.initiative, "title": "Retries", "implements": [decision]}
    task = world.signed("task.created", data, BRIEF)
    question = world.emit(
        "decision.proposed",
        {
            "subject": "How many retries?",
            "alternatives": ["three", "five"],
            "recommended": 0,
            "scope": world.initiative,
            "anchors": [{"kind": "task", "task": task}],
        },
    )
    world.emit("dependency.proposed", {"from": task, "to": world.fleet.task,
                                       "origin": "declared", "anchors": []})  # fmt: skip

    shown = world.get(f"tasks/{task}", world.web)
    brief = shown["brief"]
    assert (brief["state"], brief["text"], brief["event"]) == ("available", BRIEF, task)
    assert brief["by"] == {"kind": "person", "person": "p_luis"}
    assert isinstance(brief["ms"], int)
    [implemented] = shown["implements"]
    assert implemented["id"] == decision and implemented["subject"] == "Backoff"
    assert (implemented["state"], implemented["chosen"]) == ("signed", "exponential")
    assert (implemented["rule"], implemented["in_force"]) == (RULE, True)
    assert implemented["implementation"] == "pending"
    assert implemented["rationale"] == {
        "state": "available",
        "text": RATIONALE,
        "by": {"kind": "agent", "person": "p_luis", "tool": "claude-code"},
    }
    assert [(q["id"], q["why"]) for q in shown["open_questions"]] == [
        (question, ["anchor", "initiative"])
    ]
    [depends] = shown["depends_on"]
    assert (depends["task"], depends["title"], depends["state"]) == (
        world.fleet.task, "Task", "proposed"
    )  # fmt: skip
    assert shown["blocks"] == []
    assert world.get(f"tasks/{world.fleet.task}")["blocks"][0]["task"] == task
    assert shown["actions"] == ["task.updated", "task.cancelled"]

    # A loopback read without a token gets who wrote them, not what they say.
    anonymous = world.get(f"tasks/{task}")
    assert {k: anonymous["brief"][k] for k in ("state", "reason")} == LOCKED
    assert anonymous["brief"]["by"] == brief["by"] and "text" not in anonymous["brief"]
    assert anonymous["implements"][0]["rationale"] == {
        **LOCKED,
        "by": implemented["rationale"]["by"],
    }
    assert BRIEF not in str(anonymous) and RATIONALE not in str(anonymous)
    wrong = world.get(f"tasks/{task}", {"Authorization": "Bearer nope"})
    assert "text" not in wrong["brief"]

    assert world.get(f"tasks/{world.fleet.task}", world.web)["brief"] == {"state": "none"}


def test_a_superseded_decision_names_the_end_of_its_chain(world: World) -> None:
    first = world.decision("Backoff")
    world.signed("decision.signed", {"proposal": first, "choice": 0})
    task = world.signed(
        "task.created", {"initiative": world.initiative, "title": "Retries", "implements": [first]}
    )
    second = world.decision("Backoff, with jitter")
    world.signed("decision.superseded", {"original": first, "by": second})
    world.signed("decision.signed", {"proposal": second, "choice": 1})
    [implemented] = world.get(f"tasks/{task}", world.web)["implements"]
    assert implemented["state"] == "superseded"
    assert implemented["chain_end"] == {
        "id": second,
        "state": "signed",
        "subject": "Backoff, with jitter",
    }


def test_the_decision_view_follows_its_implementation_as_the_task_moves(world: World) -> None:
    decision = world.decision("Backoff")
    world.signed("decision.signed", {"proposal": decision, "choice": 0})
    shown = world.get(f"decisions/{decision}", world.web)
    assert shown["rationale"]["text"] == RATIONALE
    assert shown["rationale"]["by"]["kind"] == "agent"
    assert shown["implemented_by"] == []
    assert "implementation" not in shown["decision"]
    anonymous = world.get(f"decisions/{decision}")["rationale"]
    assert {k: anonymous[k] for k in ("state", "reason")} == LOCKED

    data = {"initiative": world.initiative, "title": "Retries", "implements": [decision]}
    task = world.signed("task.created", data, BRIEF)

    def implementation() -> tuple[str, list[dict[str, Any]]]:
        shown = world.get(f"decisions/{decision}", world.web)
        return shown["decision"]["implementation"], shown["implemented_by"]

    assert implementation() == ("pending", [{"id": task, "title": "Retries", "state": "open"}])
    session = world.emit("session.started", {"task": task, "trace_level": 2})
    assert implementation() == (
        "in_progress", [{"id": task, "title": "Retries", "state": "in_progress"}]
    )  # fmt: skip
    world.emit(
        "delivery.observed",
        {"kind": "pr_merged", "repo": REPO, "ref": 7, "anchors": [PR], "session": session,
         "merge_commit": "m1"},
    )  # fmt: skip
    assert implementation() == ("done", [{"id": task, "title": "Retries", "state": "done"}])
    proposed = world.emit(
        "decision.proposed",
        {"subject": "Bare", "alternatives": ["a"], "recommended": 0, "scope": "team",
         "anchors": []},
    )  # fmt: skip
    assert world.get(f"decisions/{proposed}", world.web)["rationale"] == {"state": "none"}


def test_an_initiative_page_shows_its_brief_and_tasks(world: World) -> None:
    shown = world.get(f"initiatives/{world.initiative}", world.web)
    assert shown["initiative"] == {
        "title": "Initiative",
        "state": "open",
        "priority": 1,
        "repos": ["github.com/acme/api", "github.com/acme/web"],
    }
    assert shown["brief"] == {"state": "none"}
    assert shown["tasks"] == [{"id": world.fleet.task, "title": "Task", "state": "open"}]
    assert (shown["person"], shown["actions"], shown["drafts"]) == (
        "p_luis", ["initiative.updated", "task.created"], []
    )  # fmt: skip

    made = world.draft("initiative.updated", {"initiative": world.initiative, "changes": {}},
                       "Make payments reliable.")  # fmt: skip
    assert made.status_code == 201, made.text
    draft = made.json()["draft"]
    assert draft["content"] == {
        "kind": "initiative.brief",
        "state": "available",
        "text": "Make payments reliable.",
    }
    waiting = world.get(f"initiatives/{world.initiative}", world.web)["drafts"]
    assert waiting == [{"id": draft["id"], "short": draft["short"], "type": "initiative.updated"}]
    again = world.draft("initiative.updated", {"initiative": world.initiative, "changes": {}},
                        "Another")  # fmt: skip
    assert again.status_code == 409 and "already acts" in again.json()["detail"]
    world.sign(draft["id"])

    shown = world.get(f"initiatives/{world.initiative}", world.web)
    assert shown["brief"]["text"] == "Make payments reliable."
    assert shown["brief"]["event"] == draft["id"] and shown["drafts"] == []
    locked = world.get(f"initiatives/{world.initiative}")["brief"]
    assert "text" not in locked and locked["reason"] == "no_access"
    response = world.client.get(f"/api/t/{TEAM}/initiatives/sha256:{'0' * 64}")
    assert response.status_code == 404


def test_updating_a_task_from_its_view(world: World) -> None:
    decision = world.decision("Backoff")
    task = world.fleet.task
    changes = {"title": "Retry policy", "implements": [decision]}
    made = world.draft("task.updated", {"task": task, "changes": changes}, BRIEF)
    assert made.status_code == 201, made.text
    draft = made.json()["draft"]
    assert draft["content"] == {"kind": "task.brief", "state": "available", "text": BRIEF}
    assert draft["context"]["task_title"] == "Task"
    assert draft["context"]["decision_subjects"] == {decision: "Backoff"}
    # The draft acts on the task: the view offers to sign it instead of acting again.
    shown = world.get(f"tasks/{task}", world.web)
    assert shown["drafts"] == [{"id": draft["id"], "short": draft["short"], "type": "task.updated"}]
    blocked = world.draft("task.cancelled", {"task": task})
    assert blocked.status_code == 409 and "already acts" in blocked.json()["detail"]
    world.sign(draft["id"])

    shown = world.get(f"tasks/{task}", world.web)
    assert shown["task"]["title"] == "Retry policy"
    assert [d["id"] for d in shown["implements"]] == [decision]
    assert shown["brief"]["text"] == BRIEF and shown["brief"]["event"] == draft["id"]
    assert shown["timeline"][-1]["type"] == "task.updated"

    # A brief alone, then a title alone: the latest brief holds.
    made = world.draft("task.updated", {"task": task, "changes": {}}, "Second version")
    assert made.status_code == 201, made.text
    world.sign(made.json()["draft"]["id"])
    made = world.draft("task.updated", {"task": task, "changes": {"title": "Retries"}})
    assert made.status_code == 201, made.text
    assert "content" not in made.json()["draft"]
    world.sign(made.json()["draft"]["id"])
    shown = world.get(f"tasks/{task}", world.web)
    assert (shown["task"]["title"], shown["brief"]["text"]) == ("Retries", "Second version")


def test_what_the_page_cannot_draft(world: World) -> None:
    task = world.fleet.task
    nothing = world.draft("task.updated", {"task": task, "changes": {}})
    assert nothing.status_code == 422 and "nothing to change" in nothing.json()["detail"]
    empty = world.draft("task.updated", {"task": task, "changes": {}}, "  \n")
    assert empty.status_code == 422 and "empty" in empty.json()["detail"]
    unknown = world.draft(
        "task.updated", {"task": task, "changes": {"implements": [f"sha256:{'1' * 64}"]}}
    )
    assert unknown.status_code == 409 and "no decision" in unknown.json()["detail"]
    unsorted = world.draft(
        "task.updated",
        {"task": task, "changes": {"implements": [f"sha256:{'2' * 64}", f"sha256:{'1' * 64}"]}},
    )
    assert unsorted.status_code == 422
    missing = world.draft("task.updated", {"task": f"sha256:{'3' * 64}", "changes": {}}, "x")
    assert missing.status_code == 409 and "no task" in missing.json()["detail"]
    title = world.draft(
        "initiative.updated", {"initiative": world.initiative, "changes": {"title": "x"}}, "y"
    )
    assert title.status_code == 422 and "brief only" in title.json()["detail"]
    bare = world.draft("initiative.updated", {"initiative": world.initiative, "changes": {}})
    assert bare.status_code == 422
    signed = world.draft("decision.signed", {"proposal": world.decision("x"), "choice": 0}, "z")
    assert signed.status_code == 422 and "carries no brief" in signed.json()["detail"]
    # Without a web session or the API token, no draft (and so no plaintext) at all.
    response = world.client.post(
        f"/api/t/{TEAM}/drafts",
        json={"type": "task.updated", "data": {"task": task, "changes": {}}, "brief": "x"},
    )
    assert response.status_code == 401
    # The founder holds every role; core says who may update (core/tests/test_task_view.py).
    world.signed("initiative.cancelled", {"initiative": world.initiative})
    shown = world.get(f"initiatives/{world.initiative}", world.web)
    assert shown["initiative"]["state"] == "cancelled" and shown["actions"] == []
    cancelled = world.draft(
        "initiative.updated", {"initiative": world.initiative, "changes": {}}, "late"
    )
    assert cancelled.status_code == 409 and "cancelled" in cancelled.json()["detail"]


def test_the_node_serves_the_initiative_page(world: World, tmp_path: Path) -> None:
    web = tmp_path / "dist"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>Agatha</title>")
    client = TestClient(create_app(world.home, web_dir=web))
    response = client.get(f"/t/{TEAM}/initiatives/{world.initiative}")
    assert response.status_code == 200 and "Agatha" in response.text
