"""What a node proposes: its person's queue, and dependencies through shared files
(agatha_node.planning; decisions 0116 and 0117)."""

from pathlib import Path
from typing import Any

import pytest
from agatha_core.queues import reproduces
from agatha_node import serve
from agatha_node.cli import main
from agatha_node.planning import (
    Touched,
    changed_files,
    linked_repos,
    overlaps,
    propose_overlaps,
    propose_queue,
    touched_files,
)
from agatha_node.team import TeamNode
from nodekit import Fleet, found_team, git

API = "github.com/acme/api"


def queue(fleet: Fleet, node: TeamNode, person: str, tasks: list[str]) -> str:
    """A confirmed queue of `person` (the node proposes it; the person confirms)."""
    data = {
        "person": person,
        "tasks": tasks,
        "basis": {"algorithm": "queue/1", "events": node.store.heads()},
    }
    proposal, _ = node.emitter.emit("queue.proposed", node.emitter.system_actor("agatha"), data)
    confirm = {"proposal": proposal["id"], "tasks": tasks}
    fleet.team.submit(node.store, "queue.confirmed", confirm, by=person)
    return str(proposal["id"])


def touch(node: TeamNode, task: str, *paths: str) -> None:
    """A session of the node's person's agent on `task` whose attempt touched `paths`."""
    emitter = node.emitter
    actor = emitter.agent_actor("claude-code")
    session, _ = emitter.emit("session.started", actor, {"task": task, "trace_level": 2})
    anchors = [{"kind": "file", "repo": API, "path": p, "commit": "c" * 40} for p in paths]
    data = {"session": session["id"], "result": "accepted", "anchors": anchors}
    emitter.emit("attempt.recorded", actor, data)


def sync(fleet: Fleet, *names: str) -> None:
    for name in names:
        with fleet.node(name) as node:
            node.sync()


def test_a_node_proposes_its_persons_queue_once_per_order(tmp_path: Path) -> None:
    fleet = found_team(tmp_path)
    with fleet.node("n_ana_mac") as node:
        first = propose_queue(node)
        assert first is not None
        stored = node.store.get(first)
        assert stored is not None and stored.event is not None
        # The basis is the log the order was computed on: the proposal's parents.
        data = stored.event["data"]
        assert data["basis"] == {"algorithm": "queue/1", "events": stored.event["parents"]}
        assert (data["person"], data["tasks"]) == ("p_ana", [fleet.task])
        assert stored.event["actor"] == {"kind": "system", "node": "n_ana_mac", "source": "agatha"}
        assert reproduces(node.store.valid_events(), first) is True
        assert propose_queue(node) is None  # the same order is never proposed again
        node.sync()
        assert propose_queue(node) is None
        second_task = fleet.team.task(node.store, fleet.initiative, "Second")
        second = propose_queue(node)
        assert second is not None
        proposals = node.state().doc["queue_proposals"]
        assert proposals[second]["tasks"] == [fleet.task, second_task]
        assert proposals[first]["replaced_by"] == second
        assert {p["person"] for p in proposals.values()} == {"p_ana"}  # its own person only
        assert reproduces(node.store.valid_events(), second) is True


def test_a_node_whose_key_is_not_registered_proposes_nothing(tmp_path: Path) -> None:
    fleet = found_team(tmp_path)
    home = fleet.homes["n_ana_mac"]
    config = home.load()
    config.key = "k_other"
    home.save(config)
    with fleet.node("n_ana_mac") as node:
        assert propose_queue(node) is None
        assert propose_overlaps(node) == []


def test_the_waiting_persons_node_proposes_a_dependency_once_per_pair(tmp_path: Path) -> None:
    fleet = found_team(tmp_path)
    with fleet.node("n_luis_mac") as node:
        older = fleet.team.task(node.store, fleet.initiative, "Retry charges")
        newer = fleet.team.task(node.store, fleet.initiative, "Refund charges")
        apart = fleet.team.task(node.store, fleet.initiative, "Docs")
        queue(fleet, node, "p_luis", [older])
        queue(fleet, node, "p_ana", [newer, apart])
        touch(node, older, "app/charges.py", "app/retry.py")
    sync(fleet, "n_luis_mac", "n_ana_mac")
    with fleet.node("n_ana_mac") as node:
        touch(node, newer, "app/charges.py", "app/refunds.py")
        touch(node, apart, "docs/charges.md")
    sync(fleet, "n_ana_mac", "n_luis_mac")

    with fleet.node("n_luis_mac") as node:  # its task does not wait
        assert propose_overlaps(node) == []
    with fleet.node("n_ana_mac") as node:
        (proposed,) = propose_overlaps(node)
        dependency = node.state().doc["dependencies"][proposed]
        assert dependency == {"from": newer, "to": older, "origin": "code", "state": "proposed"}
        stored = node.store.get(proposed)
        assert stored is not None and stored.event is not None
        assert stored.event["data"]["anchors"] == [
            {"kind": "file", "repo": API, "path": "app/charges.py", "commit": "c" * 40}
        ]
        assert propose_overlaps(node) == []
        fleet.team.submit(node.store, "proposal.dismissed", {"proposal": proposed})  # p_luis
        assert propose_overlaps(node) == []  # never again for this pair


def test_further_along_goes_first_and_tasks_of_one_person_never_wait(tmp_path: Path) -> None:
    fleet = found_team(tmp_path)
    with fleet.node("n_luis_mac") as node:
        doc_tasks = {}
        for title in ("a", "b", "c"):
            doc_tasks[title] = fleet.team.task(node.store, fleet.initiative, title)
        queue(fleet, node, "p_luis", [doc_tasks["a"], doc_tasks["c"]])
        queue(fleet, node, "p_ana", [doc_tasks["b"]])
        doc = node.state().doc
    doc["tasks"][doc_tasks["b"]]["state"] = "in_review"  # b is further along than a
    shared = {("api", "x.py"): touched("x.py", "1"), ("api", "y.py"): touched("y.py", "2")}
    files = {t: dict(shared) for t in doc_tasks.values()}
    created = list(doc_tasks.values())
    assert overlaps(doc, files, created, "p_ana") == []
    found = overlaps(doc, files, created, "p_luis")
    assert [(d["from"], d["to"]) for d in found] == [
        (doc_tasks["a"], doc_tasks["b"]),
        (doc_tasks["c"], doc_tasks["b"]),
    ]
    assert [a["path"] for a in found[0]["anchors"]] == ["x.py", "y.py"]


def touched(path: str, commit: str) -> Touched:
    return Touched("api", path, commit * 40)


def test_files_come_from_the_commits_of_a_tasks_pull_requests(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet = found_team(tmp_path)
    clone = tmp_path / "src" / "api"
    clone.mkdir(parents=True)
    git(clone, "init", "-q", "--initial-branch=main")
    git(clone, "remote", "add", "origin", "git@github.com:acme/api.git")
    (clone / "app").mkdir()
    (clone / "app" / "charges.py").write_text("x = 1\n")
    git(clone, "add", ".")
    git(clone, "commit", "-q", "-m", "Charges")
    first = git(clone, "rev-parse", "HEAD")
    (clone / "README.md").write_text("api\n")
    git(clone, "add", ".")
    git(clone, "commit", "-q", "-m", "Readme")
    second = git(clone, "rev-parse", "HEAD")
    assert changed_files(clone, first) == ["app/charges.py"]
    assert changed_files(clone, "f" * 40) == []
    home = fleet.homes["n_luis_mac"]
    assert main(["--home", str(home.root), "repo", "link", "--path", str(clone)]) == 0
    capsys.readouterr()
    with fleet.node("n_luis_mac") as node:
        assert linked_repos(node) == {API: clone}
        queue(fleet, node, "p_luis", [fleet.task])
        anchors = [{"kind": "commit", "repo": API, "sha": s} for s in (first, second, "f" * 40)]
        pr = {"kind": "pr_opened", "repo": API, "ref": 7, "anchors": anchors, "task": fleet.task}
        node.emitter.emit("delivery.observed", node.emitter.system_actor("github"), pr)
        doc = node.state().doc
        found = touched_files(doc, node.store.valid_events(), linked_repos(node))
    assert sorted(found[fleet.task]) == [(API, "README.md"), (API, "app/charges.py")]
    assert found[fleet.task][(API, "app/charges.py")].commit == first


def test_serve_plans_after_each_sync(tmp_path: Path) -> None:
    fleet = found_team(tmp_path)
    assert serve.plan_all(fleet.homes["n_ana_mac"]) == {}
    assert serve.plan_all(fleet.homes["n_ana_mac"]) == {}
    with fleet.node("n_ana_mac") as node:
        proposals = node.state().doc["queue_proposals"]
    assert [p["tasks"] for p in proposals.values()] == [[fleet.task]]


def test_my_queue_shows_the_proposal_waiting_for_confirmation(tmp_path: Path) -> None:
    import anyio
    from agatha_node.api import create_app
    from agatha_node.gateway import Gateway, find_repo
    from agatha_node.mcp_server import build_server
    from fastapi.testclient import TestClient
    from mcp import Client

    fleet = found_team(tmp_path)
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "--initial-branch=main")
    git(repo, "remote", "add", "origin", "git@github.com:acme/api.git")
    home = fleet.homes["n_ana_mac"]
    assert main(["--home", str(home.root), "repo", "link", "--path", str(repo)]) == 0
    with fleet.node("n_ana_mac") as node:
        proposal = propose_queue(node)

    app = create_app(home)

    def gateway() -> Gateway:
        return Gateway(home, repo=find_repo(repo), http=TestClient(app))

    async def run() -> Any:
        async with Client(build_server(gateway, "claude-code")) as client:
            result = await client.call_tool("agatha_my_queue", {})
            return result.structured_content

    shown = anyio.run(run)
    assert shown["tasks"] == []
    assert shown["proposal"] == {
        "id": proposal,
        "tasks": [{"id": fleet.task, "title": "Task", "state": "open"}],
    }


def test_attempts_invalid_by_authority_touch_nothing(tmp_path: Path) -> None:
    fleet = found_team(tmp_path)
    with fleet.node("n_luis_mac") as node:
        queue(fleet, node, "p_luis", [fleet.task])
        emitter = node.emitter
        actor = emitter.agent_actor("claude-code")
        session, _ = emitter.emit("session.started", actor, {"task": fleet.task, "trace_level": 2})
    sync(fleet, "n_luis_mac", "n_ana_mac")
    with fleet.node("n_ana_mac") as node:  # p_ana's agent records on p_luis's session
        anchor = {"kind": "file", "repo": API, "path": "app/x.py", "commit": "c" * 40}
        data = {"session": session["id"], "result": "accepted", "anchors": [anchor]}
        foreign, _ = node.emitter.emit("attempt.recorded", node.emitter.agent_actor("codex"), data)
        doc = node.state().doc
        assert {"event": foreign["id"], "reason": "not_session_owner"} in doc[
            "invalid_by_authority"
        ]
        assert touched_files(doc, node.store.valid_events(), {}) == {fleet.task: {}}


def test_files_a_session_only_read_are_not_touched(tmp_path: Path) -> None:
    # Level-3 traces record reads with file anchors (decision 0131): reading a file is
    # no code overlap, so only edits and attempts count.
    fleet = found_team(tmp_path)
    with fleet.node("n_luis_mac") as node:
        queue(fleet, node, "p_luis", [fleet.task])
        emitter = node.emitter
        actor = emitter.agent_actor("claude-code")
        session, _ = emitter.emit("session.started", actor, {"task": fleet.task, "trace_level": 3})

        def step(file: str, **data: Any) -> None:
            anchor = {"kind": "file", "repo": API, "path": file, "commit": "c" * 40}
            emitter.emit(
                "step.recorded", actor, {"session": session["id"], "anchors": [anchor], **data}
            )

        step("CLAUDE.md", tool="Read", access="read", path="CLAUDE.md")
        step("app", tool="Grep", access="read", path="app", pattern="TODO")
        step("app/x.py", tool="Edit")
        touched = touched_files(node.state().doc, node.store.valid_events(), {})
    assert touched == {fleet.task: {(API, "app/x.py"): Touched(API, "app/x.py", "c" * 40)}}
