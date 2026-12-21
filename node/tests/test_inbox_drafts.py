"""Inbox actions from the web page: person drafts made by the node (decision 0054).

The page asks the node for a draft that acts on an open item of the person's
inbox (`POST /api/t/{team}/drafts`), then signs it on the Sign page with a
passkey like any CLI draft. The node checks only what it reads from the State
computed by core: the item is in the person's inbox, and no other unsigned
draft acts on it.
"""

import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from agatha_core.validate import Status
from agatha_node.access import issue_code
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.emit import wall_ms
from agatha_node.team import TeamNode
from fastapi.testclient import TestClient
from nodekit import Page, Person, bare_remote

TEAM = "tm_acme"
PORT = "1"  # nothing listens there: the CLI warns that serve is not running
FILE = {"kind": "file", "repo": "github.com/acme/api", "path": "src/pay.py", "commit": "c0"}


class World:
    """A team founded through the CLI and the page; agents proposed and raised."""

    def __init__(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.home = Home(tmp_path / "h")
        self.capsys = capsys
        self.cli("init", "--node", "n_luis_mac")
        remote = bare_remote(tmp_path / "log.git")
        out = self.cli(
            "team", "create", "--name", "Acme", "--log-remote", remote, "--person", "p_luis",
            "--port", PORT, "--origin", "http://localhost:7340",
        )  # fmt: skip
        url = re.search(r"/register#s=([A-Za-z0-9_-]+)", out)
        assert url is not None
        self.client = TestClient(create_app(self.home))
        self.page = Page(self.client, url.group(1))
        self.luis = Person("p_luis")
        assert self.page.register(self.luis, TEAM).status_code == 200
        [creation] = self.page.drafts()
        assert self.page.sign(self.luis, creation["id"]).status_code == 201
        for draft in self.page.drafts():
            assert self.page.sign(self.luis, draft["id"]).status_code == 201
        self.cli("initiative", "create", "--title", "Phase 4", "--port", PORT, "--no-open")
        [initiative] = self.page.drafts()
        assert self.page.sign(self.luis, initiative["id"]).status_code == 201
        self.initiative = str(initiative["id"])
        self.decision = self.agent(
            "decision.proposed",
            {
                "subject": "Where drafts live",
                "alternatives": [{"id": "a", "title": "Files"}, {"id": "b", "title": "SQLite"}],
                "recommended": "a",
                "scope": "team",
                "anchors": [FILE],
            },
        )
        self.signal = self.agent(
            "signal.raised", {"severity": 2, "reason": "secret in a log", "anchors": []}
        )
        self.proposal = self.agent(
            "task.proposed", {"initiative": self.initiative, "title": "Write the runbook"}
        )

    def cli(self, *argv: str) -> str:
        code = main(["--home", str(self.home.root), *argv])
        captured = self.capsys.readouterr()
        assert code == 0, captured.err
        return captured.out

    def agent(self, type_: str, data: dict[str, Any]) -> str:
        with TeamNode(self.home, TEAM) as node:
            event, result = node.emitter.emit(type_, node.emitter.agent_actor("claude-code"), data)
        assert result.status is Status.VALID, result
        return str(event["id"])

    def inbox(self) -> list[dict[str, Any]]:
        response = self.client.get(f"/api/t/{TEAM}/inbox/p_luis")
        assert response.status_code == 200, response.text
        items: list[dict[str, Any]] = response.json()["items"]
        return items

    def item(self, subject: str) -> dict[str, Any]:
        [found] = [i for i in self.inbox() if i["subject"] == subject]
        return found

    def act(self, type_: str, data: dict[str, Any], page: Page | None = None) -> Any:
        page = page or self.page
        return self.client.post(f"/api/t/{TEAM}/drafts", json={"type": type_, "data": data},
                                headers=page.headers)  # fmt: skip

    def made(self, type_: str, data: dict[str, Any]) -> dict[str, Any]:
        response = self.act(type_, data)
        assert response.status_code == 201, response.text
        draft: dict[str, Any] = response.json()["draft"]
        return draft

    def state(self) -> dict[str, Any]:
        with TeamNode(self.home, TEAM) as node:
            return node.refresh().doc


@pytest.fixture
def world(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> World:
    return World(tmp_path, capsys)


def test_node_info_names_the_person_of_each_team(world: World) -> None:
    info = world.client.get("/api").json()
    assert info["teams"] == [TEAM]
    assert info["persons"] == {TEAM: "p_luis"}


def test_inbox_items_name_their_initiative(world: World) -> None:
    assert [i["subject"] for i in world.inbox()] == [world.signal, world.decision, world.proposal]
    assert world.item(world.proposal)["scope_title"] == "Phase 4"
    assert "scope_title" not in world.item(world.decision)  # the team scope
    assert all(i["drafts"] == [] for i in world.inbox())


def test_sign_a_proposed_decision_from_the_inbox(world: World) -> None:
    draft = world.made("decision.signed", {"proposal": world.decision, "choice": "a"})
    assert draft["type"] == "decision.signed" and draft["person"] == "p_luis"
    assert draft["data"] == {"proposal": world.decision, "choice": "a"}
    assert draft["context"]["subject"] == "Where drafts live"
    assert draft["blocked_by"] == [] and draft["ready"]
    # The draft is listed with the drafts the CLI makes, and on its item.
    assert [d["id"] for d in world.page.drafts()] == [draft["id"]]
    assert world.item(world.decision)["drafts"] == [
        {"id": draft["id"], "short": draft["short"], "type": "decision.signed"}
    ]
    # One unsigned draft per item: rejecting it too waits for this one.
    refused = world.act("decision.rejected", {"proposal": world.decision})
    assert refused.status_code == 409
    assert draft["short"] in refused.json()["detail"]

    assert world.page.sign(world.luis, draft["id"]).status_code == 201
    assert world.decision not in [i["subject"] for i in world.inbox()]
    decision = world.state()["decisions"][world.decision]
    assert decision["state"] == "signed" and decision["choice"] == "a"
    # Signed: the item left the inbox, so nothing more acts on it.
    assert world.act("decision.rejected", {"proposal": world.decision}).status_code == 409


def test_reject_a_decision_handle_a_signal_and_create_a_task(world: World) -> None:
    rejected = world.made("decision.rejected", {"proposal": world.decision})
    handled = world.made("signal.handled", {"signal": world.signal, "action": "Rotated the key"})
    task = world.made(
        "task.created",
        {
            "initiative": world.initiative,
            "title": "Write the ops runbook",
            "proposal": world.proposal,
        },
    )
    # None needs another (docs/decisions/0190): they are signed in any order.
    assert [d["blocked_by"] for d in (rejected, handled, task)] == [[], [], []]
    for draft in (task, handled, rejected):
        assert world.page.sign(world.luis, draft["id"]).status_code == 201
    assert world.inbox() == []
    doc = world.state()
    assert doc["decisions"][world.decision]["state"] == "rejected"
    assert doc["signals"][world.signal]["state"] == "handled"
    assert doc["task_proposals"][world.proposal]["state"] == "accepted"
    assert doc["tasks"][task["id"]]["title"] == "Write the ops runbook"
    assert doc["invalid_by_authority"] == []


def test_a_discarded_draft_frees_its_item(world: World) -> None:
    draft = world.made("decision.signed", {"proposal": world.decision, "choice": 1})
    discarded = world.client.delete(f"/api/drafts/{draft['id']}", headers=world.page.headers)
    assert discarded.status_code == 200
    assert world.item(world.decision)["drafts"] == []
    assert (
        world.act("decision.signed", {"proposal": world.decision, "choice": "b"}).status_code == 201
    )


def test_what_the_inbox_cannot_draft(world: World, tmp_path: Path) -> None:
    # Only the actions of inbox items, of the views and of Settings (test_members_api.py),
    # never other person events. A new initiative or task with no proposal is drafted
    # from the Board (test_web_new_forms.py, decision 0133).
    passkey = {"key": "k_x", "key_class": "presence", "person": "p_luis", "public_key": "AA"}
    assert world.act("key.registered", passkey).status_code == 403
    # The item must be open in the person's inbox.
    unknown = "sha256:" + "0" * 64
    assert world.act("decision.signed", {"proposal": unknown, "choice": "a"}).status_code == 409
    assert world.act("signal.handled", {"signal": world.decision, "action": "x"}).status_code == 409
    # A task accepting a proposal names one of this team.
    unknown_proposal = {"initiative": world.initiative, "title": "Loose task", "proposal": unknown}
    assert world.act("task.created", unknown_proposal).status_code == 409
    # Data is checked with core's model.
    response = world.act("decision.signed", {"proposal": world.decision})
    assert response.status_code == 422 and "choice" in response.json()["detail"]
    assert world.act("signal.handled", {"signal": world.signal, "action": ""}).status_code == 422
    # A web session or the API token, and a team on this node.
    anonymous = world.client.post(
        f"/api/t/{TEAM}/drafts",
        json={"type": "decision.rejected", "data": {"proposal": world.decision}},
    )
    assert anonymous.status_code == 401
    other = world.client.post(
        "/api/t/tm_other/drafts",
        json={"type": "decision.rejected", "data": {"proposal": world.decision}},
        headers=world.page.headers,
    )
    assert other.status_code == 404
    assert world.page.drafts() == []


def test_inbox_command_prints_the_count_and_a_one_use_link(world: World) -> None:
    out = world.cli("inbox", "--port", PORT, "--no-open")
    assert f"{TEAM}: 3 open items for p_luis" in out
    url = re.search(r"open your inbox at http://localhost:1/#s=([A-Za-z0-9_-]+)", out)
    assert url is not None, out
    page = Page(world.client, url.group(1))  # the code gives a web session once
    assert page.drafts() == []
    assert world.client.post("/api/web/session", json={"code": url.group(1)}).status_code == 401
    assert world.act("decision.rejected", {"proposal": world.decision}, page).status_code == 201


def test_open_prints_a_one_use_link_to_a_page_or_an_entity(world: World) -> None:
    # A web session lives in one tab (decision 0036): a new tab gets its own link.
    base = "http://localhost:1"
    expected = {
        "board": f"open the board at {base}/board#s=",
        "inbox": f"open the inbox at {base}/#s=",
        "history": f"open the history at {base}/history#s=",
        world.decision[7:15]: (
            f"open decision {world.decision[7:15]} at "
            f"{base}/t/{TEAM}/decisions/{quote(world.decision, safe='')}#s="
        ),
        world.initiative[7:13]: (
            f"open initiative {world.initiative[7:15]} at "
            f"{base}/t/{TEAM}/initiatives/{quote(world.initiative, safe='')}#s="
        ),
    }
    for page, line in expected.items():
        out = world.cli("open", page, "--port", PORT, "--no-open")
        assert line in out, out
        code = re.search(r"#s=([A-Za-z0-9_-]+)", out)
        assert code is not None
        assert Page(world.client, code.group(1)).drafts() == []  # the code gives a web session
    out = world.cli("open", "--port", PORT, "--no-open")
    assert f"open the inbox at {base}/#s=" in out

    world.cli("task", "create", "--initiative", world.initiative[7:15], "--title", "Runbook",
              "--port", PORT, "--no-open")  # fmt: skip
    [task] = world.page.drafts()
    assert world.page.sign(world.luis, task["id"]).status_code == 201
    out = world.cli("open", str(task["id"])[7:15], "--port", PORT, "--no-open")
    assert f"/t/{TEAM}/tasks/{quote(str(task['id']), safe='')}#s=" in out

    for page, error in (
        ("boards", "unknown page 'boards'"),
        ("0000", "no task, decision or initiative 0000 in this team"),
    ):
        assert main(["--home", str(world.home.root), "open", page, "--port", PORT]) == 2
        assert error in world.capsys.readouterr().err


def test_api_token_can_draft_too(world: World) -> None:
    token = {"Authorization": f"Bearer {world.home.load().api_token}"}
    response = world.client.post(
        f"/api/t/{TEAM}/drafts",
        json={"type": "decision.rejected", "data": {"proposal": world.decision}},
        headers=token,
    )
    assert response.status_code == 201, response.text
    # A fresh one-use code still works alongside.
    assert Page(world.client, issue_code(world.home, wall_ms())).drafts() != []
