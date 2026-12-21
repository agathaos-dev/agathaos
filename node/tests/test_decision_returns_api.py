"""Returning to a decision, as the node serves it (decision record 0196).

`GET /api/t/{team}/decisions/{id}/return-plan` lists the merges after a decision's
point, newest first, with the decisions and tasks they belong to, and the revert plan
as Markdown. `POST /api/t/{team}/decisions/{id}/return` drafts what a person signs
with one passkey prompt: a `decision.proposed` with `returns_to` and the merges as
anchors, its `decision.signed`, and a `task.created` implementing it whose brief is
the plan (decisions 2b48a131, 1b7ac920 and fc58f2d8). Only a person holding `decider`
and `dev` drafts a return; agents never propose one (CLAUDE.md, invariant 5).
"""

from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_encode
from agatha_node.emit import EmitRefused
from nodekit import credential_id
from test_web_briefs import REPO, TEAM
from test_web_briefs import World as BriefWorld

UNKNOWN = "sha256:" + "0" * 64
SHA = {n: f"{n}" * 40 for n in range(1, 6)}


class World(BriefWorld):
    """The briefs world (p_luis: admin, decider and dev), with work merged."""

    def merged(self, number: int, task: str | None = None, merge_commit: bool = True) -> str:
        data: dict[str, Any] = {
            "kind": "pr_merged",
            "repo": REPO,
            "ref": number,
            "anchors": [{"kind": "pr", "repo": REPO, "number": number}],
        }
        if task is not None:
            data["task"] = task
        if merge_commit:
            data["merge_commit"] = SHA[number]
        return self.emit("delivery.observed", data)

    def work(self, subject: str, number: int) -> tuple[str, str]:
        """A decision signed, a task implementing it, and the task's PR merged."""
        decision = self.decision(subject)
        self.signed("decision.signed", {"proposal": decision, "choice": 0})
        data = {"initiative": self.initiative, "title": f"Do {subject}", "implements": [decision]}
        task = self.signed("task.created", data)
        self.merged(number, task)
        return decision, task

    def plan(self, decision: str) -> Any:
        return self.client.get(f"/api/t/{TEAM}/decisions/{decision}/return-plan")

    def back(self, decision: str, **body: Any) -> Any:
        return self.client.post(
            f"/api/t/{TEAM}/decisions/{decision}/return", json=body, headers=self.web
        )

    def sign_batch(self, ids: list[str]) -> Any:
        """One assertion of the founder's software passkey over the drafts, as the page
        signs a batch."""
        options = self.client.post(
            f"/api/t/{TEAM}/webauthn/sign/batch/options", json={"drafts": ids}, headers=self.web
        )
        assert options.status_code == 200, options.text
        luis = self.fleet.team.people["p_luis"]
        signature = luis.authenticator.batch_signature_for(sorted(ids), luis.key)
        body = {
            "drafts": ids,
            "credential_id": b64url_encode(credential_id(luis)),
            "authenticator": signature["authenticator"],
            "client": signature["client"],
            "signature": signature["value"],
        }
        return self.client.post(
            f"/api/t/{TEAM}/drafts/batch/signature", json=body, headers=self.web
        )


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


@pytest.fixture
def abc(world: World) -> tuple[tuple[str, str], ...]:
    """Work A, B and C merged in PRs 1, 2 and 3, then PR 4 without a merge commit."""
    done = (world.work("A", 1), world.work("B", 2), world.work("C", 3))
    world.merged(4, merge_commit=False)
    return done


def test_the_plan_lists_the_later_merges_newest_first_and_the_commands(
    world: World, abc: tuple[tuple[str, str], ...]
) -> None:
    (a, _), (b, task_b), (c, task_c) = abc
    response = world.plan(a)
    assert response.status_code == 200, response.text
    shown = response.json()
    assert shown["decision"] == a and shown["subject"] == "A"
    assert (shown["point"]["number"], shown["point"]["merge_commit"]) == (1, SHA[1])
    assert [(m["number"], m["merge_commit"]) for m in shown["merges"]] == [(3, SHA[3]), (2, SHA[2])]
    assert [m["decisions"] for m in shown["merges"]] == [[c], [b]]
    assert [m["tasks"] for m in shown["merges"]] == [[task_c], [task_b]]
    assert [(m["number"], m["reason"]) for m in shown["unrevertable"]] == [(4, "no_merge_commit")]
    assert shown["decisions"] == {
        c: {"subject": "C", "state": "signed"},
        b: {"subject": "B", "state": "signed"},
    }
    assert shown["tasks"][task_c]["title"] == "Do C"
    assert shown["initiative"] == world.initiative
    assert shown["title"] == f"Return to decision {a[7:15]}: A"
    text = shown["plan"]
    # The exact commands, newest first, on a branch pushed for a pull request
    reverts = [line for line in text.splitlines() if line.startswith("revert ")]
    assert reverts == [f"revert {SHA[3]}  # {REPO}#3", f"revert {SHA[2]}  # {REPO}#2"]
    assert f"git switch -c agatha/return-{a[7:15]}" in text
    assert f"git push -u origin agatha/return-{a[7:15]}" in text
    assert "git revert --no-edit -m 1" in text and 'git revert --no-edit "$1"' in text
    assert "on a conflict, stop and raise a signal" in text.lower()
    assert "do not resolve it by dropping later work" in text
    assert f"{REPO}#4" in text  # listed apart: no merge commit to revert
    assert "force-push" in text and "agatha_start_session" in text


def test_a_return_drafts_three_events_that_one_passkey_prompt_signs(
    world: World, abc: tuple[tuple[str, str], ...]
) -> None:
    (a, _), _, _ = abc
    plan = world.plan(a).json()
    response = world.back(a)
    assert response.status_code == 201, response.text
    shown = response.json()
    proposed, signed, task = shown["drafts"]
    assert shown["batch"] == [proposed["id"], signed["id"], task["id"]]
    assert shown["decision"] == a and shown["initiative"] == world.initiative
    assert proposed["type"] == "decision.proposed" and proposed["person"] == "p_luis"
    assert proposed["data"] == {
        "subject": plan["title"],
        "alternatives": [f"Revert the 2 merges after the point of decision {a[7:15]}"],
        "recommended": 0,
        "scope": "team",
        "returns_to": a,
        "anchors": [
            {"kind": "commit", "repo": REPO, "sha": SHA[3]},
            {"kind": "pr", "repo": REPO, "number": 3},
            {"kind": "commit", "repo": REPO, "sha": SHA[2]},
            {"kind": "pr", "repo": REPO, "number": 2},
        ],
    }
    assert signed["type"] == "decision.signed"
    assert signed["data"] == {"proposal": proposed["id"], "choice": 0}
    assert signed["blocked_by"] == [proposed["short"]]
    assert task["type"] == "task.created"
    assert task["data"] == {
        "initiative": world.initiative,
        "title": plan["title"],
        "implements": [proposed["id"]],
    }
    assert task["content"]["text"] == plan["plan"]

    signing = world.sign_batch(shown["batch"])
    assert signing.status_code == 201, signing.text
    assert [r["status"] for r in signing.json()["results"]] == ["valid"] * 3
    with world.node() as node:
        doc = node.refresh().doc
    back = doc["decisions"][proposed["id"]]
    assert (back["state"], back["returns_to"], back["choice"]) == ("signed", a, 0)
    assert doc["tasks"][task["id"]]["implements"] == [proposed["id"]]
    assert "brief" in doc["tasks"][task["id"]]
    graph = world.get("decision-graph")
    assert {"from": proposed["id"], "to": a, "kind": "returns_to"} in graph["edges"]


def test_nothing_after_the_point_unknown_or_unsigned(
    world: World, abc: tuple[tuple[str, str], ...]
) -> None:
    _, _, (c, _) = abc
    for response in (world.plan(c), world.back(c)):
        assert response.status_code == 409, response.text
        assert response.json()["reason"] == "nothing_after"
        assert "PR 4" in response.json()["detail"]  # after C, but with no merge commit
    unsigned = world.decision("Not yet")
    for response in (world.plan(unsigned), world.back(unsigned)):
        assert response.status_code == 409
        assert response.json()["reason"] == "not_signed"
    for missing in (UNKNOWN, world.initiative):
        assert world.plan(missing).status_code == 404
        assert world.back(missing).status_code == 404
    assert world.client.get("/api/drafts", headers=world.web).json()["drafts"] == []


def test_a_return_needs_decider_and_dev(world: World, abc: tuple[tuple[str, str], ...]) -> None:
    (a, _), _, _ = abc
    world.signed("role.revoked", {"person": "p_luis", "role": "decider", "scope": "team"})
    response = world.back(a)
    assert response.status_code == 403, response.text
    assert "decider" in response.json()["detail"]
    world.signed("role.granted", {"person": "p_luis", "role": "decider", "scope": "team"})
    world.signed("role.revoked", {"person": "p_luis", "role": "dev", "scope": "team"})
    response = world.back(a)
    assert response.status_code == 403, response.text
    assert "dev" in response.json()["detail"]
    assert world.client.get("/api/drafts", headers=world.web).json()["drafts"] == []
    assert world.plan(a).status_code == 200  # the plan is read like the graph
    anonymous = world.client.post(f"/api/t/{TEAM}/decisions/{a}/return", json={})
    assert anonymous.status_code == 401


def test_a_decision_without_tasks_needs_an_initiative(world: World) -> None:
    world.merged(1)
    pick = world.decision("Pick")  # no task: its point is the last merge before it
    world.signed("decision.signed", {"proposal": pick, "choice": 0})
    world.merged(2)
    assert world.plan(pick).json()["initiative"] is None
    response = world.back(pick)
    assert response.status_code == 422, response.text
    assert "initiative" in response.json()["detail"]
    assert world.back(pick, initiative=UNKNOWN).status_code == 404
    response = world.back(pick, initiative=world.initiative)
    assert response.status_code == 201, response.text
    assert response.json()["drafts"][2]["data"]["initiative"] == world.initiative
    # Cancelling the return: discarding its proposal discards the two drafts naming it
    proposed, signed, task = response.json()["batch"]
    discarded = world.client.delete(f"/api/drafts/{proposed}", headers=world.web)
    assert discarded.status_code == 200, discarded.text
    assert sorted(discarded.json()["discarded"]) == sorted([proposed, signed, task])
    assert world.client.get("/api/drafts", headers=world.web).json()["drafts"] == []


def test_returns_are_drafted_only_by_the_return_route(
    world: World, abc: tuple[tuple[str, str], ...]
) -> None:
    (a, _), _, _ = abc
    data = {
        "subject": "Return by hand",
        "alternatives": ["Revert"],
        "recommended": 0,
        "scope": "team",
        "anchors": [],
        "returns_to": a,
    }
    response = world.draft("decision.proposed", data)
    assert response.status_code == 422, response.text
    assert "/return" in response.json()["detail"]
    with world.node() as node, pytest.raises(EmitRefused, match="person"):
        node.emitter.emit("decision.proposed", node.emitter.agent_actor("claude-code"), data)
    agent = world.client.post(
        f"/api/t/{TEAM}/agent/events",
        json={
            "type": "decision.proposed",
            "actor": {"kind": "agent", "tool": "claude-code"},
            "data": data,
        },
        headers={"Authorization": f"Bearer {world.home.load().api_token}"},
    )
    assert agent.status_code == 403, agent.text
