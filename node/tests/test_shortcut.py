"""The Shortcut connector on a node (spec 06, "Shortcut connector"; decision 0123).

Phase 6, acceptance criterion 2: from fixtures, an epic's stories import as
system task proposals with their brief, and the computed state is written back
as a label. The Shortcut API is never called: `shortcutkit.Workspace` answers
from `integrations/shortcut/tests/fixtures` (its README).
"""

import io
import json
import stat
from pathlib import Path
from typing import Any

import pytest
from agatha_core.validate import Status
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.content import Content
from agatha_node.serve import sync_loop
from agatha_node.shortcut import PollReport, poll_all, poll_team, read_token, set_token
from agatha_node.team import TeamNode
from nodekit import Fleet, found_team
from shortcutkit import TOKEN, Workspace

LUIS = "n_luis_mac"
EPIC = "500"


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    fleet = found_team(tmp_path, nodes={LUIS: "p_luis"}, encryption=True)
    home = fleet.homes[LUIS]
    config = home.load()
    config.teams["tm_test"].shortcut_epics = {EPIC: fleet.initiative}
    home.save(config)
    set_token(home, "tm_test", TOKEN)
    return fleet


def poll(fleet: Fleet, workspace: Workspace, budget: int = 100) -> PollReport:
    report = poll_team(fleet.homes[LUIS], "tm_test", lambda token: workspace.client(budget))
    assert report is not None
    return report


def proposals(fleet: Fleet) -> dict[int, tuple[str, dict[str, Any]]]:
    """Story id -> (proposal id, its document)."""
    with fleet.node(LUIS) as node:
        doc = node.refresh().doc
    found = {}
    for proposal_id, proposal in doc["task_proposals"].items():
        for anchor in proposal["tracker"]:
            found[anchor["id"]] = (proposal_id, proposal)
    return found


def event(fleet: Fleet, event_id: str) -> dict[str, Any]:
    with fleet.node(LUIS) as node:
        stored = node.store.get(event_id)
    assert stored is not None and stored.event is not None
    return stored.event


def brief(fleet: Fleet, content: dict[str, Any]) -> str:
    with fleet.node(LUIS) as node:
        opened = Content(node, node.refresh().doc).text(content, "task.brief")
    assert opened["state"] == "available", opened
    return str(opened["text"])


def accept(fleet: Fleet, story: int) -> str:
    """A person accepts the story's proposal (`task.created {proposal}`)."""
    proposal_id, proposal = proposals(fleet)[story]
    with fleet.node(LUIS) as node:
        created = fleet.team.submit(
            node.store,
            "task.created",
            {"initiative": fleet.initiative, "title": proposal["title"], "proposal": proposal_id},
        )
    return str(created["id"])


def task_doc(fleet: Fleet, task: str) -> dict[str, Any]:
    with fleet.node(LUIS) as node:
        return dict(node.refresh().doc["tasks"][task])


def test_an_epics_stories_become_system_proposals_with_their_brief(fleet: Fleet) -> None:
    workspace = Workspace()
    report = poll(fleet, workspace)
    assert report.proposed == 3
    found = proposals(fleet)
    assert sorted(found) == [101, 102, 103]  # 104 is archived, 201 in an epic not mapped
    for story, (proposal_id, proposal) in found.items():
        assert proposal["proposed_by"] == {"node": LUIS, "source": "shortcut"}
        assert proposal["initiative"] == fleet.initiative
        assert proposal["state"] == "proposed"
        assert proposal["tracker"] == [
            {
                "kind": "tracker",
                "system": "shortcut",
                "type": "story",
                "id": story,
                "url": f"https://app.shortcut.com/agatha-test/story/{story}",
            }
        ]
        assert proposal["title"] == workspace.stories[story]["name"]
        proposed = event(fleet, proposal_id)
        assert proposed["actor"] == {"kind": "system", "node": LUIS, "source": "shortcut"}
        if workspace.stories[story]["description"]:
            assert brief(fleet, proposed["content"]) == workspace.stories[story]["description"]
        else:
            assert "content" not in proposed  # an empty description gives no brief
    assert "content" not in event(fleet, found[103][0])


def test_a_story_is_proposed_once(fleet: Fleet) -> None:
    workspace = Workspace()
    poll(fleet, workspace)
    workspace.edit(102, name="Show retries left on the receipt")  # edited while it waits
    again = poll(fleet, workspace)
    assert (again.proposed, again.updated) == (0, 0)
    assert len(proposals(fleet)) == 3
    # The proposal is not refreshed before acceptance (spec 06).
    assert proposals(fleet)[102][1]["title"] == "Show retry status to the customer"


def test_labels_carry_the_computed_state_and_keep_the_teams(fleet: Fleet) -> None:
    workspace = Workspace()
    first = poll(fleet, workspace)
    assert first.labeled == 3
    assert workspace.labels_of(101) == ["backend", "agatha:proposed"]
    assert workspace.labels_of(102) == ["agatha:proposed"]
    assert workspace.labels_of(103) == ["spike", "agatha:proposed"]  # agatha:open replaced
    assert workspace.labels_of(104) == [] and workspace.labels_of(201) == []

    # Nothing changed: no label is written again.
    workspace.requests.clear()
    again = poll(fleet, workspace)
    assert again.labeled == 0
    assert [r.method for r in workspace.requests] == ["POST"]

    task = accept(fleet, 101)
    poll(fleet, workspace)
    assert task_doc(fleet, task)["state"] == "open"
    assert workspace.labels_of(101) == ["backend", "agatha:open"]

    with fleet.node(LUIS) as node:
        actor = node.emitter.agent_actor("claude-code")
        _, started = node.emitter.emit("session.started", actor, {"task": task, "trace_level": 1})
        assert started.status is Status.VALID
    workspace.edit(101, labels=[*workspace.stories[101]["labels"], {"id": 9200, "name": "p1"}])
    poll(fleet, workspace)
    assert workspace.labels_of(101) == ["backend", "p1", "agatha:in_progress"]


def test_a_put_that_does_not_replace_labels_is_reported_once(fleet: Fleet) -> None:
    """The API documentation does not say whether `labels` replaces or adds; if it
    added, the old label would stay. The connector says so and does not retry
    until the state changes."""
    workspace = Workspace(labels_semantics="merge")
    report = poll(fleet, workspace)
    assert any("story 103: Shortcut did not take the labels sent" in n for n in report.notes)
    assert workspace.labels_of(103) == ["spike", "agatha:open", "agatha:proposed"]
    workspace.requests.clear()
    poll(fleet, workspace)
    assert [r.method for r in workspace.requests] == ["POST"]


def test_after_acceptance_a_changed_story_gives_a_system_update(fleet: Fleet) -> None:
    workspace = Workspace()
    poll(fleet, workspace)
    task = accept(fleet, 101)
    unchanged = poll(fleet, workspace)
    assert unchanged.updated == 0  # read again after acceptance, nothing to update

    workspace.edit(101, name="Retry failed charges twice", description="Two retries, no more.")
    report = poll(fleet, workspace)
    assert report.updated == 1
    with fleet.node(LUIS) as node:
        updates = [e for e in node.store.valid_events() if e["type"] == "task.updated"]
    assert len(updates) == 1
    update = updates[0]
    assert update["actor"] == {"kind": "system", "node": LUIS, "source": "shortcut"}
    assert update["data"]["task"] == task
    assert update["data"]["changes"] == {"title": "Retry failed charges twice"}
    assert brief(fleet, update["content"]) == "Two retries, no more."
    doc = task_doc(fleet, task)
    assert doc["title"] == "Retry failed charges twice"
    assert doc["brief"]["event"] == update["id"]

    # Only the description changes: a brief alone, `changes: {}`.
    workspace.edit(101, description="Two retries, then a notice.")
    poll(fleet, workspace)
    with fleet.node(LUIS) as node:
        updates = [e for e in node.store.valid_events() if e["type"] == "task.updated"]
    assert [u["data"]["changes"] for u in updates] == [{"title": "Retry failed charges twice"}, {}]
    assert brief(fleet, updates[1]["content"]) == "Two retries, then a notice."
    assert poll(fleet, workspace).updated == 0


def test_an_edit_made_while_the_proposal_waited_is_applied_after_acceptance(
    fleet: Fleet,
) -> None:
    workspace = Workspace()
    poll(fleet, workspace)
    workspace.edit(102, description="The receipt page shows the retries left and the next date.")
    poll(fleet, workspace)  # the cursor moves past the edit; the proposal still waits
    task = accept(fleet, 102)
    report = poll(fleet, workspace)
    assert report.updated == 1
    doc = task_doc(fleet, task)
    assert brief(fleet, event(fleet, doc["brief"]["event"])["content"]).endswith("next date.")


def test_rate_limit_and_budget_stop_a_poll_and_the_next_goes_on(fleet: Fleet) -> None:
    workspace = Workspace()
    workspace.answers = [429]
    stopped = poll(fleet, workspace)
    assert stopped.proposed == 0
    assert any("429" in note for note in stopped.notes)

    # Three requests per poll: the search, then one label (a GET and a PUT).
    seen: list[PollReport] = []
    for _ in range(4):
        seen.append(poll(fleet, workspace, budget=3))
        assert seen[-1].requests <= 3
    assert sum(r.proposed for r in seen) == 3
    assert len(proposals(fleet)) == 3
    assert all(workspace.labels_of(s)[-1] == "agatha:proposed" for s in (101, 102, 103))


def test_the_token_is_a_local_secret_only(fleet: Fleet, tmp_path: Path) -> None:
    home = fleet.homes[LUIS]
    path = home.shortcut_token_path("tm_test")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert read_token(home, "tm_test") == TOKEN
    assert TOKEN not in home.config_path.read_text(encoding="utf-8")

    workspace = Workspace()
    workspace.stories[102]["description"] = f"Call it with Shortcut-Token {TOKEN} from CI."
    poll(fleet, workspace)
    with fleet.node(LUIS) as node:
        assert all(TOKEN not in json.dumps(e) for e in node.store.valid_events())
        log_files = [p for p in node.home.log_dir("tm_test").rglob("*") if p.is_file()]
    assert all(TOKEN.encode() not in p.read_bytes() for p in log_files)
    text = brief(fleet, event(fleet, proposals(fleet)[102][0])["content"])
    assert TOKEN not in text and "[REDACTED]" in text


def test_cli_maps_epics_and_stores_the_token(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = fleet.homes[LUIS]
    base = ["--home", str(home.root)]
    prefix = fleet.initiative.removeprefix("sha256:")[:8]
    assert main([*base, "shortcut", "map", "--epic", "600", "--initiative", prefix]) == 0
    assert home.load().teams["tm_test"].shortcut_epics == {
        EPIC: fleet.initiative,
        "600": fleet.initiative,
    }
    assert main([*base, "shortcut", "unmap", "--epic", "600"]) == 0
    assert main([*base, "shortcut", "unmap", "--epic", "600"]) == 2
    assert main([*base, "shortcut", "map", "--epic", "x1", "--initiative", prefix]) == 2

    monkeypatch.setattr("sys.stdin", io.StringIO("new-token-value\n"))
    assert main([*base, "shortcut", "token"]) == 0
    out = capsys.readouterr().out
    assert "new-token-value" not in out
    assert read_token(home, "tm_test") == "new-token-value"
    assert "new-token-value" not in home.config_path.read_text(encoding="utf-8")


def test_cli_poll_needs_a_mapping_and_a_token(tmp_path: Path) -> None:
    fleet = found_team(tmp_path, nodes={LUIS: "p_luis"}, encryption=True)
    base = ["--home", str(fleet.homes[LUIS].root)]
    assert main([*base, "shortcut", "poll"]) == 2  # no epic mapped
    prefix = fleet.initiative.removeprefix("sha256:")[:8]
    assert main([*base, "shortcut", "map", "--epic", EPIC, "--initiative", prefix]) == 0
    assert main([*base, "shortcut", "poll"]) == 2  # no token


def test_serve_polls_teams_with_a_mapping(fleet: Fleet, tmp_path: Path) -> None:
    workspace = Workspace()
    assert poll_all(fleet.homes[LUIS], lambda token: workspace.client()) == {}
    assert len(proposals(fleet)) == 3
    other = found_team(tmp_path / "other", nodes={LUIS: "p_luis"})  # no mapping: no request
    workspace.requests.clear()
    assert poll_all(other.homes[LUIS], lambda token: workspace.client()) == {}
    assert workspace.requests == []


def test_sync_loop_polls_shortcut_when_ingestion_is_due(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    polled: list[Home] = []
    monkeypatch.setattr("agatha_node.serve.ingest_all", lambda home: {})

    def poll_all(home: Home) -> dict[str, str]:
        polled.append(home)
        return {}

    monkeypatch.setattr("agatha_node.serve.poll_all", poll_all)
    stop = threading.Event()
    thread = threading.Thread(
        target=sync_loop, args=(fleet.homes[LUIS], stop, 0.05, 3600.0), daemon=True
    )
    thread.start()
    stop.wait(0.3)
    stop.set()
    thread.join(timeout=10)
    assert polled == [fleet.homes[LUIS]]


def test_config_keeps_the_mapping(fleet: Fleet) -> None:
    home = fleet.homes[LUIS]
    text = home.config_path.read_text(encoding="utf-8")
    assert "[teams.tm_test.shortcut_epics]" in text
    with TeamNode(home, "tm_test") as node:
        assert node.team_config.shortcut_epics == {EPIC: fleet.initiative}


def test_a_long_description_is_cut_to_fit_a_brief() -> None:
    from agatha_core.canonical import canonical_bytes
    from agatha_core.content import MAX_PLAINTEXT
    from agatha_node.shortcut import TRUNCATED, brief_text

    story = {"id": 1, "description": "Café " * 10_000}
    text = brief_text(story, [])
    assert text.endswith(TRUNCATED) and text.startswith("Café ")  # NFC
    assert len(canonical_bytes({"kind": "task.brief", "text": text})) <= MAX_PLAINTEXT
    assert brief_text({"id": 2, "description": "  short  "}, []) == "short"
    assert brief_text({"id": 3}, []) == ""


def test_cli_records_an_epic_without_the_token(
    fleet: Fleet,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace = Workspace(labels_semantics="merge")
    monkeypatch.setattr("agatha_shortcut.ShortcutClient", lambda token: workspace.client())
    base = ["--home", str(fleet.homes[LUIS].root)]
    output = tmp_path / "recorded.json"
    args = ["shortcut", "record", "--epic", EPIC, "--output", str(output)]
    assert main([*base, *args, "--probe-labels", "103"]) == 0
    printed = capsys.readouterr().out
    assert "labels_semantics: merge" in printed and "agatha:probe" in printed
    text = output.read_text(encoding="utf-8")
    assert TOKEN not in text
    doc = json.loads(text)
    assert doc["synthetic"] is False and doc["labels_semantics"] == "merge"
    assert main([*base, "shortcut", "record", "--epic", "x", "--output", str(output)]) == 2
