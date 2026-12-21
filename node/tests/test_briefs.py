"""Briefs and rationale in person drafts (decision 0108; SPEC section 3).

A person's draft of `task.created`, `task.updated`, `initiative.updated` or
`decision.proposed` may carry separable content, sealed with a key of its scope
before the draft is made: the passkey then signs its hash. The page shows it
decrypted, only behind the API token or a web session.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_encode
from agatha_core.ids import compute_id
from agatha_core.validate import Status
from agatha_node import drafts
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Credential
from agatha_node.content import Content
from agatha_node.team import TeamNode
from fastapi.testclient import TestClient
from nodekit import Fleet, Page, credential_id, found_team

BRIEF = "## Scope\nRetry with backoff.\n\n## Acceptance\n- three retries at most"


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"}, encryption=True)
    home = fleet.homes["n_luis_mac"]
    config = home.load()  # the founder's passkey, as if registered on this node's page
    luis = fleet.team.people["p_luis"]
    config.credentials[b64url_encode(credential_id(luis))] = Credential(
        luis.key, "p_luis", luis.public_key()
    )
    home.save(config)
    return fleet


def sign(fleet: Fleet, node: TeamNode, draft: drafts.Draft) -> Status:
    """Sign a draft as the page does, with the founder's software passkey (test-only)."""
    person = fleet.team.people["p_luis"]
    assert draft.id is not None
    event = drafts.signed_event(draft, person.authenticator.signature_for(draft.id, person.key))
    result = node.submit(event)
    if result.status is not Status.INVALID:
        drafts.remove(node.home, draft)
    return result.status


def read(node: TeamNode, event_id: str, kind: str) -> dict[str, Any]:
    doc = node.refresh().doc
    stored = node.store.get(event_id)
    assert stored is not None and stored.event is not None
    return Content(node, doc).text(stored.event["content"], kind)


def scope_of(node: TeamNode, draft: drafts.Draft) -> str | None:
    return Content(node, node.state().doc).scope_of(draft.body["content"]["key_scope"])


def test_a_task_brief_is_sealed_into_the_draft_and_signed_with_it(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        data = {"initiative": fleet.initiative, "title": "Retries"}
        draft = node.draft("task.created", data, brief=BRIEF)
        content = draft.body["content"]
        assert set(content) == {"hash", "cipher", "key_scope"}
        assert scope_of(node, draft) == fleet.initiative
        # The id covers the content: the passkey signs the brief's hash.
        assert draft.id == compute_id(draft.body)
        assert compute_id({k: v for k, v in draft.body.items() if k != "content"}) != draft.id
        stored = node.home.content_dir(node.team) / "scopes" / content["key_scope"] / "blobs"
        assert (stored / content["hash"].removeprefix("sha256:")).exists()
        assert BRIEF.encode() not in Path(drafts._path(node.home, draft)).read_bytes()

        shown = drafts.summary(node.home, draft, node.state().doc, Content(node, node.state().doc))
        assert shown["content"] == {"kind": "task.brief", "state": "available", "text": BRIEF}
        assert "content" not in drafts.summary(node.home, draft, node.state().doc)

        assert sign(fleet, node, draft) is Status.VALID
        doc = node.refresh().doc
        assert doc["invalid_by_authority"] == []
        assert doc["tasks"][draft.id]["brief"]["event"] == draft.id
        assert read(node, draft.id, "task.brief")["text"] == BRIEF


def test_updates_of_a_task_and_an_initiative_and_a_rationale_use_their_scopes(
    fleet: Fleet,
) -> None:
    with fleet.node("n_luis_mac") as node:
        update = node.draft(
            "task.updated",
            {"task": fleet.task, "changes": {"title": "Renamed"}},
            brief="New scope",
        )
        assert scope_of(node, update) == fleet.initiative  # read from the projection
        initiative = node.draft(
            "initiative.updated", {"initiative": fleet.initiative, "changes": {}}, brief="Goal"
        )
        assert scope_of(node, initiative) == fleet.initiative
        decision = node.draft(
            "decision.proposed",
            {
                "subject": "Backoff",
                "alternatives": ["exponential", "fixed"],
                "recommended": 0,
                "scope": "team",
                "anchors": [],
            },
            brief="Fixed backoff synchronizes clients.",
        )
        assert scope_of(node, decision) == "team"
        # A task drafted and not signed yet: its update reads the draft's initiative.
        created = node.draft("task.created", {"initiative": fleet.initiative, "title": "New"})
        assert created.id is not None
        later = node.draft(
            "task.updated", {"task": created.id, "changes": {}}, brief="Brief of a draft task"
        )
        assert scope_of(node, later) == fleet.initiative

        for draft in (update, initiative, decision, created, later):
            assert sign(fleet, node, draft) is Status.VALID
        doc = node.refresh().doc
        assert doc["invalid_by_authority"] == []
        assert doc["tasks"][fleet.task]["title"] == "Renamed"
        assert doc["tasks"][fleet.task]["brief"]["event"] == update.id
        assert doc["initiatives"][fleet.initiative]["brief"]["event"] == initiative.id
        assert doc["tasks"][created.id]["brief"]["event"] == later.id
        assert read(node, str(initiative.id), "initiative.brief")["text"] == "Goal"
        assert read(node, str(decision.id), "decision.rationale")["text"].startswith("Fixed")
        # A plaintext of another kind is ignored (SPEC section 3).
        assert read(node, str(decision.id), "task.brief") == {
            "kind": "task.brief",
            "state": "unavailable",
            "reason": "kind",
        }


def test_drafting_content_needs_a_registered_encryption_key(tmp_path: Path) -> None:
    fleet = found_team(tmp_path, nodes={"n_luis_mac": "p_luis"})  # no encryption key
    with fleet.node("n_luis_mac") as node:
        data = {"initiative": fleet.initiative, "title": "Retries"}
        with pytest.raises(drafts.DraftError, match="agatha key register --encryption"):
            node.draft("task.created", data, brief=BRIEF)
        with pytest.raises(drafts.DraftError, match="carries no brief"):
            node.draft("initiative.created", {"title": "B", "repos": [], "priority": 1}, "x")
        with pytest.raises(drafts.DraftError, match="empty"):
            node.draft("task.created", data, brief="  \n")
        assert drafts.team_drafts(node.home, node.team) == []


def test_a_rebuild_that_renames_the_scope_seals_the_brief_again(fleet: Fleet) -> None:
    with fleet.node("n_luis_mac") as node:
        grant = node.draft(
            "role.granted", {"person": "p_luis", "role": "observer", "scope": "team"}
        )
        initiative = node.draft("initiative.created", {"title": "B", "repos": [], "priority": 1})
        assert initiative.id is not None
        task = node.draft("task.created", {"initiative": initiative.id, "title": "T"}, BRIEF)
        assert scope_of(node, task) == initiative.id
        old_blob = node.home.content_dir(node.team) / drafts_blob(task)

        result = node.discard(grant)
        renamed = dict(result.rebuilt)
        new_initiative, new_task = renamed[initiative.id], renamed[str(task.id)]
        assert new_task.body["data"]["initiative"] == new_initiative.id
        assert new_task.body["content"] != task.body["content"]
        assert scope_of(node, new_task) == new_initiative.id
        assert not old_blob.exists()
        shown = drafts.summary(
            node.home, new_task, node.state().doc, Content(node, node.state().doc)
        )
        assert shown["content"]["text"] == BRIEF

        for draft in (new_initiative, new_task):
            assert sign(fleet, node, draft) is Status.VALID
        assert read(node, str(new_task.id), "task.brief")["text"] == BRIEF

        # Discarding a draft with content deletes its local ciphertext.
        update = node.draft("task.updated", {"task": new_task.id, "changes": {}}, brief="Later")
        blob = node.home.content_dir(node.team) / drafts_blob(update)
        assert blob.exists()
        node.discard(update)
        assert not blob.exists()


def drafts_blob(draft: drafts.Draft) -> str:
    content = draft.body["content"]
    return f"scopes/{content['key_scope']}/blobs/{content['hash'].removeprefix('sha256:')}"


# -- the CLI and the page ----------------------------------------------------------------

PORT = "1"  # nothing listens there: the CLI warns that serve is not running


def cli_draft(fleet: Fleet, capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[str, str]:
    """Run a draft command; the short id and the one-use code it printed."""
    home = fleet.homes["n_luis_mac"]
    code = main(["--home", str(home.root), *argv, "--port", PORT, "--no-open"])
    out = capsys.readouterr()
    assert code == 0, out.err
    short = re.search(r"^draft ([0-9a-f]{8})", out.out, re.M)
    url = re.search(r"/sign#s=([A-Za-z0-9_-]+)", out.out)
    assert short is not None and url is not None, out.out
    return short.group(1), url.group(1)


def test_cli_drafts_briefs_and_links_and_the_page_shows_them(
    fleet: Fleet, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = fleet.homes["n_luis_mac"]
    with fleet.node("n_luis_mac") as node:
        decision = fleet.team.submit(
            node.store,
            "decision.proposed",
            {
                "subject": "Backoff",
                "alternatives": ["exponential", "fixed"],
                "recommended": 0,
                "scope": "team",
                "anchors": [],
            },
        )["id"]
    brief = tmp_path / "brief.md"
    brief.write_text(BRIEF)
    short, code = cli_draft(
        fleet, capsys, "task", "create", "--initiative", fleet.initiative[7:15],
        "--title", "Retries", "--brief-file", str(brief), "--implements", decision[7:15],
    )  # fmt: skip
    client = TestClient(create_app(home))
    assert client.get("/api/drafts").status_code == 401  # decrypted only behind a session
    page = Page(client, code)
    [created] = [d for d in page.drafts() if d["short"] == short]
    assert created["data"]["implements"] == [decision]
    assert created["content"] == {"kind": "task.brief", "state": "available", "text": BRIEF}
    assert created["context"]["decision_subjects"] == {decision: "Backoff"}
    assert page.sign(fleet.team.people["p_luis"], created["id"]).status_code == 201
    with fleet.node("n_luis_mac") as node:
        assert node.refresh().doc["decisions"][decision]["implemented_by"] == [created["id"]]

    brief.write_text("Second version")
    short, code = cli_draft(
        fleet, capsys, "task", "update", created["id"][7:15], "--title", "Retry policy",
        "--clear-implements", "--brief-file", str(brief),
    )  # fmt: skip
    goal = tmp_path / "goal.md"
    goal.write_text("Make payments reliable.")
    cli_draft(
        fleet, capsys, "initiative", "update", fleet.initiative[7:15], "--brief-file", str(goal)
    )
    page = Page(client, code)
    shown = {d["type"]: d for d in page.drafts()}
    assert shown["task.updated"]["data"]["changes"] == {"title": "Retry policy", "implements": []}
    assert shown["task.updated"]["content"]["text"] == "Second version"
    assert shown["initiative.updated"]["data"]["changes"] == {}
    assert shown["initiative.updated"]["content"] == {
        "kind": "initiative.brief",
        "state": "available",
        "text": "Make payments reliable.",
    }
    for draft in (shown["task.updated"], shown["initiative.updated"]):
        assert page.sign(fleet.team.people["p_luis"], draft["id"]).status_code == 201
    with fleet.node("n_luis_mac") as node:
        doc = node.refresh().doc
    task = doc["tasks"][created["id"]]
    assert (task["title"], task["implements"]) == ("Retry policy", [])
    assert task["brief"]["event"] == shown["task.updated"]["id"]
    assert (
        doc["initiatives"][fleet.initiative]["brief"]["event"] == shown["initiative.updated"]["id"]
    )
    assert doc["decisions"][decision]["implemented_by"] == []  # cleared by the update


def test_implements_is_repeated_or_comma_separated_before_or_after_the_task(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    with fleet.node("n_luis_mac") as node:
        a, b, c = (
            fleet.team.submit(
                node.store,
                "decision.proposed",
                {
                    "subject": subject,
                    "alternatives": ["yes", "no"],
                    "recommended": 0,
                    "scope": "team",
                    "anchors": [],
                },
            )["id"]
            for subject in ("A", "B", "C")
        )
    # `--implements` first used to swallow the task argument (nargs="+").
    task = fleet.task[7:15]
    cli_draft(fleet, capsys, "task", "update", "--implements", a[7:15], task)
    cli_draft(fleet, capsys, "task", "update", task, "--implements", f"{b[7:15]},{a[7:15]}")
    cli_draft(
        fleet, capsys, "task", "update", "--implements", c[7:15], "--implements", a[7:15], task
    )
    with fleet.node("n_luis_mac") as node:
        made = [d.body["data"] for d in drafts.team_drafts(node.home, node.team)]
    assert [d["task"] for d in made] == [fleet.task] * 3
    assert [d["changes"]["implements"] for d in made] == [[a], sorted([a, b]), sorted([a, c])]


def test_cli_update_needs_a_change_and_one_way_to_set_implements(
    fleet: Fleet, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = ["--home", str(fleet.homes["n_luis_mac"].root)]
    assert main([*home, "task", "update", fleet.task[7:15], "--port", PORT]) == 2
    assert "pass --title" in capsys.readouterr().err
    argv = ["task", "update", fleet.task[7:15], "--implements", "abcd", "--clear-implements"]
    assert main([*home, *argv, "--port", PORT]) == 2
    assert "not both" in capsys.readouterr().err
    empty = tmp_path / "empty.md"
    empty.write_text("\n")
    argv = ["initiative", "update", fleet.initiative[7:15], "--brief-file", str(empty)]
    assert main([*home, *argv, "--port", PORT]) == 2
    assert "is empty" in capsys.readouterr().err


def test_accepting_a_proposal_shows_its_brief(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
        sealed = Content(node, doc).seal(fleet.initiative, {"kind": "task.brief", "text": BRIEF})
        proposal, result = node.emitter.emit(
            "task.proposed",
            node.emitter.agent_actor("claude-code"),
            {"initiative": fleet.initiative, "title": "Proposed"},
            sealed,
        )
        assert result.status is Status.VALID
    short, code = cli_draft(
        fleet, capsys, "task", "create", "--from-proposal", proposal["id"][7:15]
    )
    page = Page(TestClient(create_app(fleet.homes["n_luis_mac"])), code)
    [draft] = [d for d in page.drafts() if d["short"] == short]
    assert "content" not in draft
    assert draft["proposal_content"] == {"kind": "task.brief", "state": "available", "text": BRIEF}


def test_cli_drafts_the_brief_of_an_unsigned_initiative(
    fleet: Fleet, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`agatha initiative update` names an `initiative.created` draft too; both are then
    signed in order, as one batch stores them (decision 0133)."""
    cli_draft(
        fleet,
        capsys,
        "initiative",
        "create",
        "--title",
        "Payments",
        "--repo",
        "github.com/acme/pay",
    )
    with fleet.node("n_luis_mac") as node:
        [created] = drafts.team_drafts(node.home, node.team)
    assert created.id is not None
    goal = tmp_path / "goal.md"
    goal.write_text("Take payments.")
    cli_draft(fleet, capsys, "initiative", "update", created.id[7:15], "--brief-file", str(goal))
    with fleet.node("n_luis_mac") as node:
        made = drafts.team_drafts(node.home, node.team)
        assert [d.body["type"] for d in made] == ["initiative.created", "initiative.updated"]
        assert made[1].body["data"]["initiative"] == created.id
        for draft in made:
            assert sign(fleet, node, draft) is Status.VALID
        doc = node.refresh().doc
    assert doc["initiatives"][created.id]["brief"]["event"] == made[1].id
