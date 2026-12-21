"""Close gates evaluated by the node itself (phase 6 acceptance criterion 8; decision 0119).

`agatha serve` ingests, syncs, plans and then evaluates the close gates whose
results its key sets, on each task whose PRs are all merged and whose CI runs are
no longer open (`agatha_node.gates.evaluate_close_gates`, core's
`close_evaluations_due`), and each ingest cycle lists again the runs of the commits
at fault in its failed results, so re-runs are ingested (decision 0120). Recorded
GitHub fixtures: `close_gate_*.json` (fixtures/github/README.md).
"""

from pathlib import Path
from typing import Any

import httpx2
import pytest
from agatha_node import github, serve
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.ingest import ci_running, rotate
from agatha_node.team import TeamNode
from nodekit import Cassette, Fleet, found_team, git

API = "github.com/acme/api"
HEAD = "4b6a7c1d2e3f405162738495a6b7c8d9e0f1a2b3"  # PR #21's commit, with the trailer
MERGE = "9e8d7c6b5a4f30211f0e1d2c3b4a59687766554f"  # PR #21's merge commit
GREEN_CI = {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}


@pytest.fixture
def fleet(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> Fleet:
    """The team, with acme/api cloned and linked on Luis's node."""
    fleet = found_team(tmp_path)
    clone = tmp_path / "src" / "api"
    clone.mkdir(parents=True)
    git(clone, "init", "-q", "--initial-branch=main")
    git(clone, "remote", "add", "origin", "git@github.com:acme/api.git")
    git(clone, "commit", "-q", "--allow-empty", "-m", "Initial commit")
    home = fleet.homes["n_luis_mac"].root
    assert main(["--home", str(home), "repo", "link", "--path", str(clone)]) == 0
    capsys.readouterr()
    return fleet


def session(fleet: Fleet) -> str:
    with fleet.node("n_luis_mac") as node:
        actor = node.emitter.agent_actor("claude-code")
        event, _ = node.emitter.emit(
            "session.started", actor, {"task": fleet.task, "trace_level": 2}
        )
    return str(event["id"])


def key_of(fleet: Fleet, name: str) -> str:
    return str(fleet.homes[name].load().key)


def close_gate(fleet: Fleet, evaluators: list[str]) -> str:
    """Luis defines the CI rule and configures a close gate with it; both nodes sync."""
    with fleet.node("n_luis_mac") as node:
        rule = fleet.team.submit(node.store, "rule.defined", {"rule": GREEN_CI, "scope": "team"})
        data = {"point": "close", "rules": [rule["id"]], "strict": False, "evaluators": evaluators}
        gate = fleet.team.submit(node.store, "gate.configured", data)
        node.sync()
    with fleet.node("n_ana_mac") as node:
        node.sync()
    return str(gate["id"])


def cycle(home: Home, cassette: Cassette) -> None:
    """One iteration of the serve loop, ingestion due: ingest, sync, plan, close gates."""
    assert serve.ingest_all(home, cassette.client) == {}
    assert serve.sync_all(home) == {}
    assert serve.plan_all(home) == {}
    assert serve.close_all(home) == {}


def evaluations(node: TeamNode) -> list[dict[str, Any]]:
    return [e for e in node.store.valid_events() if e["type"] == "gate.evaluated"]


def ci_evidence(node: TeamNode) -> dict[str, str]:
    """Ingested CI evidence by `ref`: its id."""
    return {
        e["data"]["ref"]: e["id"]
        for e in node.store.valid_events()
        if e["type"] == "evidence.recorded" and e["data"]["kind"] == "ci"
    }


def test_merging_the_last_pr_then_ingesting_its_ci_evaluates_the_close_gate(
    fleet: Fleet,
) -> None:
    home = fleet.homes["n_luis_mac"]
    values = {"session": session(fleet), "merge_conclusion": "success"}
    luis = key_of(fleet, "n_luis_mac")
    gate = close_gate(fleet, [luis])

    # PR #21 merged while CI runs on its merge commit: its evidence is not in yet.
    cycle(home, Cassette("close_gate_merged.json", values))
    with fleet.node("n_luis_mac") as node:
        assert ci_running(node) == {(API, MERGE)}
        assert evaluations(node) == []
        task = node.state().doc["tasks"][fleet.task]
    assert [(pr["number"], pr["state"]) for pr in task["prs"]] == [(21, "merged")]
    assert task["state"] == "in_review"

    # The next ingest cycle reads the completed run and evaluates the gate.
    cycle(home, Cassette("close_gate_ci_done.json", values))
    with fleet.node("n_luis_mac") as node:
        assert ci_running(node) == set()
        [evaluation] = evaluations(node)
        doc = node.state().doc
        refs = ci_evidence(node)
    assert evaluation["actor"] == {"kind": "system", "node": "n_luis_mac", "source": "gate"}
    assert evaluation["signature"]["key"] == luis
    data = evaluation["data"]
    assert (data["gate"], data["target"], data["commit"]) == (gate, fleet.task, MERGE)
    assert (data["scanner_version"], data["index_hash"], "base" in data) == ("none", "none", False)
    # The latest run of each workflow on the PR's commits: CI on the merge commit, CLA.
    assert data["evidence"] == sorted([refs["41000003/1"], refs["41000002/1"]])
    assert (data["result"], data["violations"]) == ("passed", [])
    assert doc["gate_results"][gate][fleet.task]["result"] == "passed"
    assert doc["tasks"][fleet.task]["state"] == "done"

    # Nothing changed: no repeated identical evaluation, on any later cycle.
    cycle(home, Cassette("close_gate_ci_done.json", values))
    assert serve.close_all(home) == {}
    with fleet.node("n_luis_mac") as node:
        assert len(evaluations(node)) == 1

    # Ana's node does not set this gate's results: it syncs the result, evaluates nothing.
    ana = fleet.homes["n_ana_mac"]
    assert serve.sync_all(ana) == {}
    assert serve.close_all(ana) == {}
    with fleet.node("n_ana_mac") as node:
        assert len(evaluations(node)) == 1
        assert node.state().doc["tasks"][fleet.task]["state"] == "done"


def test_a_close_gate_configured_later_keeps_the_done_tasks_that_pass_done(
    fleet: Fleet,
) -> None:
    home = fleet.homes["n_luis_mac"]
    values = {"session": session(fleet), "merge_conclusion": "success"}
    cycle(home, Cassette("close_gate_merged.json", values))
    cycle(home, Cassette("close_gate_ci_done.json", values))
    with fleet.node("n_luis_mac") as node:
        assert node.state().doc["tasks"][fleet.task]["state"] == "done"  # no close gate yet
        assert evaluations(node) == []

    # A gate without evaluators: any node's evaluation sets its results.
    gate = close_gate(fleet, [])
    with fleet.node("n_luis_mac") as node:
        assert node.state().doc["tasks"][fleet.task]["state"] == "in_review"
    assert serve.close_all(home) == {}
    with fleet.node("n_luis_mac") as node:
        [evaluation] = evaluations(node)
        assert node.state().doc["tasks"][fleet.task]["state"] == "done"
        node.sync()
    assert (evaluation["data"]["gate"], evaluation["data"]["result"]) == (gate, "passed")
    # Ana's node, synced, finds the same evaluation already made: nothing to add.
    ana = fleet.homes["n_ana_mac"]
    assert serve.sync_all(ana) == {}
    assert serve.close_all(ana) == {}
    with fleet.node("n_ana_mac") as node:
        assert len(evaluations(node)) == 1


def by_commit(cassette: Cassette) -> list[httpx2.Request]:
    """The runs listings by commit (`head_sha`) the cassette answered."""
    return [r for r in cassette.requests if "head_sha" in r.url.params]


def test_the_re_run_of_a_failed_close_gates_run_is_ingested_by_the_next_cycle(
    fleet: Fleet,
) -> None:
    # Spec question 0042, item 5 (b): Agatha decision 33de6211, decision 0120.
    home = fleet.homes["n_luis_mac"]
    values = {"session": session(fleet), "merge_conclusion": "failure"}
    gate = close_gate(fleet, [key_of(fleet, "n_luis_mac")])
    cycle(home, Cassette("close_gate_merged.json", values))
    done = Cassette("close_gate_ci_done.json", values)
    cycle(home, done)
    with fleet.node("n_luis_mac") as node:
        [failed] = evaluations(node)
        doc = node.state().doc
        red = ci_evidence(node)["41000003/1"]
    assert failed["data"]["result"] == "failed"
    assert [v["evidence"] for v in failed["data"]["violations"]] == [red]
    assert doc["tasks"][fleet.task]["state"] == "in_review"
    assert by_commit(done) == []  # nothing had failed when this cycle ingested

    # Each cycle lists the runs of the failed run's commit again, conditionally: an
    # unchanged listing is answered 304, which costs no rate limit.
    done = Cassette("close_gate_ci_done.json", values)
    cycle(home, done)
    [first] = by_commit(done)
    assert first.url.params["head_sha"] == MERGE and "if-none-match" not in first.headers
    done = Cassette("close_gate_ci_done.json", values)
    cycle(home, done)
    [second] = by_commit(done)
    assert second.headers["if-none-match"] == 'W/"runs-9e8d7c6-1"'
    with fleet.node("n_luis_mac") as node:
        assert len(evaluations(node)) == 1

    # The run is re-run. Attempt 2 keeps its created_at, older than the cursor (the
    # later run on main): only the listing by commit returns it, and the same cycle
    # evaluates the gate again.
    rerun = Cassette("close_gate_rerun.json", values)
    cycle(home, rerun)
    [listing] = [
        r
        for r in rerun.requests
        if r.url.path.endswith("/actions/runs") and "head_sha" not in r.url.params
    ]
    assert listing.url.params["created"] == ">=2026-10-26T10:30:00Z"
    assert len(by_commit(rerun)) == 1
    with fleet.node("n_luis_mac") as node:
        [_, passed] = evaluations(node)
        doc = node.state().doc
        green = ci_evidence(node)["41000003/2"]
    assert (passed["data"]["gate"], passed["data"]["result"]) == (gate, "passed")
    assert green in passed["data"]["evidence"]
    assert doc["tasks"][fleet.task]["state"] == "done"
    assert [c for c in doc["conflicts"] if c["kind"] == "gate_disputed"] == []

    # The task passed: its commits are never listed again.
    rerun = Cassette("close_gate_rerun.json", values)
    cycle(home, rerun)
    assert by_commit(rerun) == []


def test_ingest_ci_since_lists_runs_from_a_date_ignoring_the_cursor(
    fleet: Fleet, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    home = fleet.homes["n_luis_mac"]
    values = {"session": session(fleet), "merge_conclusion": "failure"}
    cycle(home, Cassette("close_gate_merged.json", values))
    cycle(home, Cassette("close_gate_ci_done.json", values))
    cycle(home, Cassette("close_gate_rerun.json", values))  # no close gate failed
    with fleet.node("n_luis_mac") as node:
        assert "41000003/2" not in ci_evidence(node)
    rerun = Cassette("close_gate_rerun.json", values)
    monkeypatch.setattr(github, "make_client", rerun.client)
    argv = ["--home", str(home.root), "ingest", "ci", "--since", "2026-10-26T00:00:00Z"]
    assert main(argv) == 0
    assert "emitted 1 ci" in capsys.readouterr().out
    [listing] = [r for r in rerun.requests if r.url.path.endswith("/actions/runs")]
    assert listing.url.params["created"] == ">=2026-10-26T00:00:00Z"
    with fleet.node("n_luis_mac") as node:
        assert "41000003/2" in ci_evidence(node)


def test_commits_are_listed_in_turn_when_there_are_many() -> None:
    items = [f"c{i}" for i in range(5)]
    assert rotate(items, 0, 10) == (items, 0)
    seen: list[str] = []
    start = 0
    for _ in range(3):
        window, start = rotate(items, start, 2)
        seen += window
    assert seen == ["c0", "c1", "c2", "c3", "c4", "c0"]
    assert rotate(items, 7, 2) == (["c2", "c3"], 4)
