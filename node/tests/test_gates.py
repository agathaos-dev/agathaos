"""Gates in the node: `agatha gate eval`, `gate reverify` and the gate and rule drafts.

`gate eval` reads the gate's rules in force from core's State, indexes base and
head in temporary worktrees of the code checkout, runs `agatha-scan eval` for the
structural rules, adds core's evidence rules and emits `gate.evaluated` as this
node's system actor. `gate reverify` re-runs a stored evaluation; on a gate
without `strict`, a trusted re-evaluation with another result disputes a forged
one and the node raises the dispute's signal (phase 5 acceptance criterion 3).
The scanner here is `fake_scan.py`; test_gate_scanner.py runs the real one.
"""

import json
import re
import shutil
import stat
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from agatha_core import rules
from agatha_core.encoding import b64url_encode
from agatha_core.validate import Status
from agatha_node import gates
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.drafts import signed_event, team_drafts
from agatha_node.emit import EmitRefused
from agatha_node.team import TeamNode
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from nodekit import Fleet, found_team, git

REPO = "github.com/acme/api"
PR = 7
FAKE = Path(__file__).parent / "fake_scan.py"
NODES = {"n_luis_mac": "p_luis", "n_ana_mac": "p_ana", "n_ci": "p_luis"}
FORBIDDEN = ["app/payments/charge.py", "app/inventory/stock.py"]
RULE = {"kind": "must_not_depend", "from": "app/payments/**", "to": "app/inventory/**"}


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    """p_luis (decider, admin) with his laptop and the CI node, p_ana (dev) with hers."""
    return found_team(tmp_path, NODES)


@pytest.fixture
def scanner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "bin" / "agatha-scan"
    path.parent.mkdir()
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{FAKE}" "$@"\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("FAKE_SCAN_LOG", str(tmp_path / "scan.log"))
    return path


def scan_log(tmp_path: Path) -> list[dict[str, Any]]:
    log = tmp_path / "scan.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines()]


def commit(path: Path, deps: list[list[str]], message: str) -> str:
    (path / "deps.json").write_text(json.dumps(deps) + "\n")
    (path / "app").mkdir(exist_ok=True)
    (path / "app" / "main.py").write_text(f"# {message}\n")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", message)
    return git(path, "rev-parse", "HEAD")


@pytest.fixture
def code(tmp_path: Path) -> tuple[Path, str, str]:
    """A code repository: a clean base commit and a head that breaks RULE."""
    path = tmp_path / "code"
    path.mkdir()
    git(path, "init", "-q", "--initial-branch=main")
    (path / ".gitignore").write_text("build/\n")
    base = commit(path, [["app/api.py", "app/payments/charge.py"]], "base")
    head = commit(path, [["app/api.py", "app/payments/charge.py"], FORBIDDEN], "head")
    return path, base, head


def run(capsys: pytest.CaptureFixture[str], fleet: Fleet, node: str, *argv: str) -> Any:
    code = main(["--home", str(fleet.homes[node].root), *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def sync(fleet: Fleet, *names: str) -> None:
    for name in names:
        with fleet.node(name) as node:
            node.sync()


def governance(
    fleet: Fleet,
    *,
    point: str = "merge",
    rule: dict[str, Any] = RULE,
    strict: bool = False,
    evaluators: list[str] | None = None,
) -> tuple[str, str]:
    """Luis defines a rule and configures a gate with it; every node syncs."""
    with fleet.node("n_luis_mac") as node:
        defined = fleet.team.submit(node.store, "rule.defined", {"rule": rule, "scope": "team"})
        data: dict[str, Any] = {"point": point, "rules": [defined["id"]], "strict": strict}
        if evaluators is not None:
            data["evaluators"] = evaluators
        gate = fleet.team.submit(node.store, "gate.configured", data)
        node.sync()
    sync(fleet, "n_ana_mac", "n_ci")
    return defined["id"], gate["id"]


def evaluations(node: TeamNode) -> list[dict[str, Any]]:
    return [e for e in node.store.valid_events() if e["type"] == "gate.evaluated"]


def gate_eval(
    capsys: pytest.CaptureFixture[str],
    fleet: Fleet,
    node: str,
    gate: str,
    scanner: Path,
    code: tuple[Path, str, str],
    *extra: str,
) -> Any:
    path, base, head = code
    return run(
        capsys, fleet, node,
        "gate", "eval", "--gate", gate[7:15], "--pr", str(PR), "--repo", REPO,
        "--path", str(path), "--base", base, "--head", head, "--scanner", str(scanner), *extra,
    )  # fmt: skip


def forge(fleet: Fleet, node: str, data: dict[str, Any], **changes: Any) -> dict[str, Any]:
    """A developer node signs an evaluation it did not compute (what criterion 3 is about)."""
    with fleet.node(node) as team_node:
        emitter = team_node.emitter
        event, result = emitter.emit(
            "gate.evaluated", emitter.system_actor("gate"), {**data, **changes}
        )
        assert result.status is Status.VALID
        team_node.sync()
    return event


def honest(
    capsys: pytest.CaptureFixture[str],
    fleet: Fleet,
    node: str,
    gate: str,
    scanner: Path,
    code: tuple[Path, str, str],
) -> dict[str, Any]:
    """The evaluation a node would emit, from `gate eval --dry-run --json`."""
    status, out, err = gate_eval(capsys, fleet, node, gate, scanner, code, "--dry-run", "--json")
    assert status == 1, err
    shown = json.loads(out)
    assert shown["evaluation"] is None
    data: dict[str, Any] = shown["data"]
    return data


TARGET = {"kind": "pr", "repo": REPO, "number": PR}
KEY = f"pr:{REPO}#{PR}"


# -- gate eval -------------------------------------------------------------------


def test_gate_eval_indexes_base_and_head_and_emits_the_evaluation(
    fleet: Fleet,
    scanner: Path,
    code: tuple[Path, str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rule, gate = governance(fleet, evaluators=["k_ci"])
    path, base, head = code
    (path / "build").mkdir()
    (path / "build" / "ignored.txt").write_text("not indexed\n")
    (path / "scratch.txt").write_text("an untracked file of the developer\n")
    status, out, err = gate_eval(capsys, fleet, "n_ci", gate, scanner, code)
    assert status == 1, err  # the gate failed
    assert f"gate {gate[7:15]} (merge) on {KEY} at {head[:12]}: failed, 1 violation" in out
    assert "must_not_depend app/payments/charge.py -> app/inventory/stock.py" in out
    with fleet.node("n_ci") as node:
        [event] = evaluations(node)
        doc = node.state().doc
    assert f"emitted gate.evaluated {event['id'][7:15]}" in out
    assert event["actor"] == {"kind": "system", "node": "n_ci", "source": "gate"}
    assert event["signature"]["key"] == "k_ci"
    data = event["data"]
    index = {e["commit"]: e for e in scan_log(tmp_path) if e["command"] == "index"}
    assert set(index) == {base, head}
    assert all(e["status"] == "" for e in index.values())  # clean checkouts
    for entry in index.values():  # temporary worktrees, removed afterwards
        assert not Path(entry["repo"]).exists()
        assert not Path(entry["repo"]).is_relative_to(path)
    assert git(path, "worktree", "list", "--porcelain").count("worktree ") == 1
    assert (path / "scratch.txt").exists()
    [evaluated] = [e for e in scan_log(tmp_path) if e["command"] == "eval"]
    assert evaluated["head"] == head and evaluated["base"] == base
    assert evaluated["rules"] == {rule: RULE}
    assert data == {
        "gate": gate,
        "target": TARGET,
        "commit": head,
        "scanner_version": "0.1.0+lock.fake",
        "index_hash": data["index_hash"],
        "rule_versions": [rule],
        "base": base,  # the merge base the head was compared with (decision 0100)
        "evidence": [],  # no evidence rule read any
        "result": "failed",
        "violations": [
            {
                "rule": rule,
                "kind": "must_not_depend",
                "reason": "reference",
                "from": FORBIDDEN[0],
                "to": FORBIDDEN[1],
                "references": 1,
                "anchors": [
                    {"kind": "file", "repo": REPO, "path": FORBIDDEN[0], "commit": head, "line": 1}
                ],
            }
        ],
    }
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", data["index_hash"])
    assert doc["gate_results"][gate][KEY] == {"result": "failed", "evaluation": event["id"]}
    assert doc["invalid_by_authority"] == []


def test_without_a_base_every_violation_counts_and_head_is_the_checkout(
    fleet: Fleet,
    scanner: Path,
    code: tuple[Path, str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, gate = governance(fleet)
    path, base, head = code
    git(path, "checkout", "-q", base)
    status, out, err = run(
        capsys, fleet, "n_ci",
        "gate", "eval", "--gate", gate, "--pr", str(PR), "--repo", REPO, "--path", str(path),
        "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 0, err  # the base breaks nothing
    assert "no --base: every violation at head counts" in err
    assert f"on {KEY} at {base[:12]}: passed" in out
    [indexed] = [e for e in scan_log(tmp_path) if e["command"] == "index"]
    assert indexed["commit"] == base
    with fleet.node("n_ci") as node:
        [event] = evaluations(node)
    assert event["data"]["commit"] == base and event["data"]["result"] == "passed"
    assert event["data"]["index_hash"] == indexed["hash"]  # the head's index alone


def test_dry_run_and_json_emit_nothing(
    fleet: Fleet, scanner: Path, code: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    _, gate = governance(fleet)
    data = honest(capsys, fleet, "n_ci", gate, scanner, code)
    assert data["result"] == "failed" and data["commit"] == code[2]
    with fleet.node("n_ci") as node:
        assert evaluations(node) == []


def test_a_node_that_is_not_a_trusted_evaluator_does_not_emit_on_a_strict_gate(
    fleet: Fleet, scanner: Path, code: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    _, gate = governance(fleet, strict=True, evaluators=["k_ci"])
    status, out, err = gate_eval(capsys, fleet, "n_ana_mac", gate, scanner, code)
    assert status == 1
    assert "failed, 1 violation" in out
    assert "not emitted: key k_ana_mac is not a trusted evaluator of strict gate" in err
    with fleet.node("n_ana_mac") as node:
        assert evaluations(node) == []


def test_scanner_problems_are_reported(
    fleet: Fleet,
    scanner: Path,
    code: tuple[Path, str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, gate = governance(fleet)
    path, base, _ = code
    status, _, err = gate_eval(capsys, fleet, "n_ci", gate, tmp_path / "missing", code)
    assert status == 2 and "is not an executable agatha-scan" in err
    unknown = "f" * 40
    status, _, err = run(
        capsys, fleet, "n_ci",
        "gate", "eval", "--gate", gate, "--pr", str(PR), "--repo", REPO, "--path", str(path),
        "--head", unknown, "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 2 and f"commit {unknown} is not in {path}" in err
    status, _, err = gate_eval(capsys, fleet, "n_ci", gate, scanner, code, "--setup", "exit 3")
    assert status == 1 and "setup command failed" in err
    assert git(path, "worktree", "list", "--porcelain").count("worktree ") == 1
    with fleet.node("n_ci") as node:
        assert evaluations(node) == []


def test_setup_runs_in_each_checkout_before_indexing(
    fleet: Fleet,
    scanner: Path,
    code: tuple[Path, str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, gate = governance(fleet)
    status, _, err = gate_eval(
        capsys, fleet, "n_ci", gate, scanner, code, "--setup", "mkdir -p build && touch build/deps"
    )
    assert status == 1, err
    assert all(e["status"] == "" for e in scan_log(tmp_path) if e["command"] == "index")
    status, _, err = gate_eval(capsys, fleet, "n_ci", gate, scanner, code, "--setup", "touch x")
    assert status == 1 and "has changes or untracked files" in err


def test_bin_dir_comes_first_on_path_while_each_checkout_is_indexed(
    fleet: Fleet,
    scanner: Path,
    code: tuple[Path, str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # scip-python resolves imports with the python3 on PATH; packages a setup installs
    # (uv's editable workspace members) resolve only with the checkout's own environment.
    _, gate = governance(fleet)
    status, _, err = gate_eval(
        capsys, fleet, "n_ci", gate, scanner, code,
        "--setup", "mkdir -p build/bin", "--bin-dir", "build/bin",
    )  # fmt: skip
    assert status == 1, err
    indexed = [e for e in scan_log(tmp_path) if e["command"] == "index"]
    assert {e["commit"] for e in indexed} == {code[1], code[2]}
    for entry in indexed:
        assert entry["first_on_path"] == str(Path(entry["repo"]) / "build" / "bin")
    status, _, err = gate_eval(
        capsys, fleet, "n_ci", gate, scanner, code, "--bin-dir", "build/bin", "--dry-run"
    )
    assert status == 1
    assert f"build/bin is not a directory in the checkout of {code[1][:12]}" in err
    assert len([e for e in scan_log(tmp_path) if e["command"] == "index"]) == 2


def test_indexes_are_kept_and_reused(
    fleet: Fleet,
    scanner: Path,
    code: tuple[Path, str, str],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, gate = governance(fleet)
    path, base, head = code
    indexes = tmp_path / "indexes"
    keep = ("--indexes", str(indexes), "--dry-run", "--json")
    status, out, err = gate_eval(capsys, fleet, "n_ci", gate, scanner, code, *keep)
    assert status == 1, err
    first = json.loads(out)["data"]
    assert sorted(p.name for p in indexes.iterdir()) == sorted([base, head])
    for sha in (base, head):
        assert (indexes / sha / "index.hash").read_text().startswith("sha256:")

    # Again: nothing is checked out or indexed, and the evaluation is the same.
    status, out, err = gate_eval(capsys, fleet, "n_ci", gate, scanner, code, *keep)
    assert json.loads(out)["data"] == first
    assert f"index of {base[:12]} from {indexes}" in err
    assert len([e for e in scan_log(tmp_path) if e["command"] == "index"]) == 2

    # A new head: only it is indexed. A directory without index.hash is not an index.
    newer = commit(path, [["app/api.py", "app/payments/charge.py"], FORBIDDEN], "newer")
    (indexes / newer).mkdir()
    (indexes / newer / "index.scip").write_text("interrupted\n")
    status, out, err = run(
        capsys, fleet, "n_ci",
        "gate", "eval", "--gate", gate, "--pr", str(PR), "--repo", REPO, "--path", str(path),
        "--base", base, "--head", newer, "--scanner", str(scanner), *keep,
    )  # fmt: skip
    assert status == 1, err
    indexed = [e["commit"] for e in scan_log(tmp_path) if e["command"] == "index"]
    assert indexed[2:] == [newer]
    assert (indexes / newer / "index.scip").read_text() != "interrupted\n"
    [violation] = json.loads(out)["data"]["violations"]
    assert (violation["from"], violation["to"]) == tuple(FORBIDDEN)
    assert git(path, "worktree", "list", "--porcelain").count("worktree ") == 1


# -- evidence rules --------------------------------------------------------------


def record_ci(fleet: Fleet, node: str, task: str, sha: str, result: str, run_id: int) -> None:
    with fleet.node(node) as team_node:
        emitter = team_node.emitter
        data = {
            "kind": "ci",
            "result": result,
            "task": task,
            "repo": REPO,
            "ref": f"{run_id}/1",
            "refs": [
                {"kind": "ci", "provider": "github-actions", "run": run_id},
                {"kind": "commit", "repo": REPO, "sha": sha},
            ],
        }
        _, appended = emitter.emit("evidence.recorded", emitter.system_actor("ci"), data)
        assert appended.status is Status.VALID
        team_node.sync()


def open_pr(fleet: Fleet, node: str, task: str, sha: str, number: int = 12) -> None:
    with fleet.node(node) as team_node:
        emitter = team_node.emitter
        pr = {"kind": "pr", "repo": REPO, "number": number}
        commit = {"kind": "commit", "repo": REPO, "sha": sha}
        data = {"kind": "pr_opened", "repo": REPO, "ref": number, "task": task}
        data["anchors"] = [pr, commit]
        _, appended = emitter.emit("delivery.observed", emitter.system_actor("github"), data)
        assert appended.status is Status.VALID
        team_node.sync()


def test_an_evidence_only_gate_needs_no_scanner_and_reverify_reads_the_evaluations_history(
    fleet: Fleet, code: tuple[Path, str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rule = {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}
    version, gate = governance(fleet, point="close", rule=rule, evaluators=["k_ci"])
    head = code[2]
    open_pr(fleet, "n_ci", fleet.task, head)  # the rule holds on each PR of the task
    no_scanner = str(tmp_path / "no-such-scanner")
    argv = ("gate", "eval", "--gate", gate, "--task", fleet.task, "--head", head)
    status, out, err = run(capsys, fleet, "n_ci", *argv, "--scanner", no_scanner)
    assert status == 1, err
    assert "failed, 1 violation" in out
    assert f"requires_evidence missing on pr:{REPO}#12" in out
    with fleet.node("n_ci") as node:
        [first] = evaluations(node)
    assert first["data"]["commit"] == head
    assert first["data"]["scanner_version"] == gates.NO_INDEX == "none"
    assert first["data"]["index_hash"] == "none"
    assert first["data"]["rule_versions"] == [version]

    record_ci(fleet, "n_ci", fleet.task, head, "success", 501)
    # Re-run on the evaluation's history, where the CI run is not known yet: reproduced.
    status, out, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", first["id"][7:15],
        "--scanner", no_scanner,
    )  # fmt: skip
    assert status == 0, err
    assert "reproduced: failed" in out
    with fleet.node("n_ci") as node:
        assert len(evaluations(node)) == 1

    # A new evaluation reads the whole log and lists the CI run its rule read: other
    # inputs than the first one, so no dispute (Agatha decision 51739b28, decision 0100).
    status, out, err = run(capsys, fleet, "n_ci", *argv, "--scanner", no_scanner)
    assert status == 0, err
    assert "passed" in out and "disputes it" not in err
    with fleet.node("n_ci") as node:
        doc = node.state().doc
        [_, second] = evaluations(node)
    [green] = [e for e, d in doc["evidence"].items() if d["kind"] == "ci"]
    assert (first["data"]["evidence"], second["data"]["evidence"]) == ([], [green])
    assert [c for c in doc["conflicts"] if c["kind"] == "gate_disputed"] == []
    assert doc["gate_results"][gate][fleet.task]["result"] == "passed"
    # A close gate is evaluated without a base: every violation at the commit counts.
    status, _, err = run(capsys, fleet, "n_ci", *argv, "--base", head, "--scanner", no_scanner)
    assert status == 2 and "a close gate is evaluated without a base" in err


def test_a_dispute_on_a_task_is_signalled_with_a_task_anchor(
    fleet: Fleet, code: tuple[Path, str, str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Spec question 0024, item 4: the dispute signal of appendix A, from core.
    rule = {"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}
    _, gate = governance(fleet, point="close", rule=rule, evaluators=["k_ci"])
    argv = ("gate", "eval", "--gate", gate, "--task", fleet.task, "--head", code[2])
    status, _, err = run(capsys, fleet, "n_ci", *argv, "--scanner", str(tmp_path / "none"))
    assert status == 1, err
    with fleet.node("n_ci") as node:
        [truth] = evaluations(node)
        node.sync()
    sync(fleet, "n_ana_mac")
    forge(fleet, "n_ana_mac", truth["data"], result="passed", violations=[])
    sync(fleet, "n_ci")
    with fleet.node("n_ci") as node:
        [raised] = gates.raise_dispute_signals(node)
        stored = node.store.get(raised)
    assert stored is not None and stored.event is not None
    data = stored.event["data"]
    assert data["anchors"] == [{"kind": "task", "task": fleet.task}]
    assert (data["severity"], data["scope"]) == (2, "team")


# -- acceptance criterion 3 --------------------------------------------------------


def test_criterion_3_a_forged_evaluation_is_disputed_after_a_trusted_reevaluation(
    fleet: Fleet, scanner: Path, code: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    """Non-strict gate: Ana's node signs `passed` for a PR that breaks the rule; the
    CI node re-runs it, the result differs, the evaluation is disputed and a signal
    reaches the deciders; the next trusted evaluation closes the dispute."""
    _, gate = governance(fleet, strict=False, evaluators=["k_ci"])
    truth = honest(capsys, fleet, "n_ana_mac", gate, scanner, code)
    assert truth["base"] == code[1] and truth["evidence"] == []
    forged = forge(fleet, "n_ana_mac", truth, result="passed", violations=[])
    sync(fleet, "n_ci", "n_luis_mac")
    with fleet.node("n_luis_mac") as node:
        before = node.state().doc
    # Only the gate's evaluators set its results (spec question 0020, item 2).
    assert KEY not in before["gate_results"].get(gate, {})

    path, base, _ = code
    status, out, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", forged["id"][7:15],
        "--path", str(path), "--base", base, "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 1, err
    assert f"evaluation {forged['id'][7:15]} says passed; re-evaluated: failed" in out
    assert "same inputs, another result: disputed" in out
    with fleet.node("n_ci") as node:
        _, again = evaluations(node)
        [signal] = [e for e in node.store.valid_events() if e["type"] == "signal.raised"]
        doc = node.state().doc
        assert gates.raise_dispute_signals(node) == []  # one signal per dispute
        node.sync()
    assert again["actor"]["node"] == "n_ci" and again["data"]["result"] == "failed"
    assert {k: again["data"][k] for k in truth} == truth
    assert f"raised signal {signal['id'][7:15]}" in out
    assert signal["actor"] == {"kind": "system", "node": "n_ci", "source": "gate"}
    assert signal["data"]["evaluations"] == sorted([forged["id"], again["id"]])
    assert signal["data"]["anchors"] == [
        {"kind": "pr", "repo": REPO, "number": PR},
        {"kind": "commit", "repo": REPO, "sha": truth["commit"]},
    ]
    assert (signal["data"]["severity"], signal["data"]["scope"]) == (2, "team")
    assert doc["gate_results"][gate][KEY]["result"] == "disputed"
    [dispute] = [c for c in doc["conflicts"] if c["kind"] == "gate_disputed"]
    assert dispute["signals"] == [signal["id"]] and "resolved_by" not in dispute
    assert dispute["events"] == sorted([forged["id"], again["id"]])

    sync(fleet, "n_luis_mac")
    with fleet.node("n_luis_mac") as node:
        assert gates.raise_dispute_signals(node) == []  # the CI's signal names it already
        items = rules_inbox(node.state().doc, "p_luis")
    assert [i["subject"] for i in items if i["kind"] == "signal"] == [signal["id"]]

    # The next trusted evaluation of the PR closes the dispute.
    status, out, err = gate_eval(capsys, fleet, "n_ci", gate, scanner, code)
    assert status == 1, err
    with fleet.node("n_ci") as node:
        *_, closing = evaluations(node)
        doc = node.state().doc
    [dispute] = [c for c in doc["conflicts"] if c["kind"] == "gate_disputed"]
    assert dispute["resolved_by"] == closing["id"]
    assert doc["gate_results"][gate][KEY] == {"result": "failed", "evaluation": closing["id"]}


def rules_inbox(doc: dict[str, Any], person: str) -> list[dict[str, Any]]:
    from agatha_node import inbox

    return inbox.items_of(doc, person)


def test_criterion_3_on_a_strict_gate_a_forged_evaluation_is_rejected_as_untrusted(
    fleet: Fleet, scanner: Path, code: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    _, gate = governance(fleet, strict=True, evaluators=["k_ci"])
    truth = honest(capsys, fleet, "n_ana_mac", gate, scanner, code)
    with fleet.node("n_ana_mac") as node:
        emitter = node.emitter
        forged, _ = emitter.emit(
            "gate.evaluated", emitter.system_actor("gate"), {**truth, "result": "passed"}
        )
        node.sync()
    sync(fleet, "n_ci")
    with fleet.node("n_ci") as node:
        doc = node.state().doc
    assert {"event": forged["id"], "reason": "untrusted_evaluator"} in doc["invalid_by_authority"]
    assert KEY not in doc["gate_results"].get(gate, {})
    status, _, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", forged["id"],
        "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 1
    assert "is invalid by authority (untrusted_evaluator): it counts for nothing" in err
    status, _, err = gate_eval(capsys, fleet, "n_ci", gate, scanner, code)
    assert status == 1, err
    with fleet.node("n_ci") as node:
        doc = node.state().doc
    assert doc["gate_results"][gate][KEY]["result"] == "failed"
    assert [c for c in doc["conflicts"] if c["kind"] == "gate_disputed"] == []


# -- reverify ----------------------------------------------------------------------


def test_reverify_reproduces_an_honest_evaluation_and_emits_nothing(
    fleet: Fleet, scanner: Path, code: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    _, gate = governance(fleet)  # no evaluators: Ana's evaluation sets the result
    gate_eval(capsys, fleet, "n_ana_mac", gate, scanner, code)
    sync(fleet, "n_ana_mac", "n_ci")
    path, base, _ = code
    # The latest evaluation of the gate on the PR, named by gate and target.
    status, out, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--gate", gate[7:15], "--pr", str(PR),
        "--repo", REPO, "--path", str(path), "--base", base, "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 0, err
    assert "reproduced: failed" in out
    with fleet.node("n_ci") as node:
        assert len(evaluations(node)) == 1
        assert node.state().doc["conflicts"] == []


def test_reverify_with_other_inputs_says_which_and_emits_nothing(
    fleet: Fleet, scanner: Path, code: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    _, gate = governance(fleet, evaluators=["k_ci"])
    truth = honest(capsys, fleet, "n_ana_mac", gate, scanner, code)
    no_rules = forge(fleet, "n_ana_mac", truth, rule_versions=[], result="passed", violations=[])
    before_base = {k: v for k, v in truth.items() if k not in ("base", "evidence")}
    old_form = forge(fleet, "n_ana_mac", before_base, commit=truth["commit"])
    sync(fleet, "n_ci")
    path, base, _ = code
    # It re-runs with the stored base, so --base is not needed.
    status, out, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", no_rules["id"],
        "--path", str(path), "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 1
    assert "other inputs (rule_versions): no dispute" in out
    status, _, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", no_rules["id"],
        "--path", str(path), "--base", code[2], "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 2 and "leave out --base" in err
    # An evaluation recorded without base and evidence keeps those inputs when re-run.
    status, out, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", old_form["id"],
        "--path", str(path), "--base", base, "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 0, err
    assert "reproduced: failed" in out
    with fleet.node("n_ci") as node:
        assert [e["id"] for e in evaluations(node)] == [no_rules["id"], old_form["id"]]


def test_a_forged_index_hash_does_not_hide_a_lie(
    fleet: Fleet, scanner: Path, code: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    # Spec question 0020, item 1: scanner_version and index_hash are not dispute inputs.
    _, gate = governance(fleet, evaluators=["k_ci"])
    truth = honest(capsys, fleet, "n_ana_mac", gate, scanner, code)
    lying = forge(
        fleet, "n_ana_mac", truth, result="passed", violations=[], index_hash="sha256:" + "0" * 64
    )
    sync(fleet, "n_ci")
    path, _, _ = code
    status, out, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", lying["id"],
        "--path", str(path), "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 1
    assert "same inputs, another result: disputed" in out
    with fleet.node("n_ci") as node:
        doc = node.state().doc
    [dispute] = [c for c in doc["conflicts"] if c["kind"] == "gate_disputed"]
    assert lying["id"] in dispute["events"] and dispute["signals"]


def test_unknown_evaluations_and_targets_are_usage_errors(
    fleet: Fleet, scanner: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, gate = governance(fleet)
    status, _, err = run(capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", "abcd1234")
    assert status == 2 and "no gate evaluation abcd1234" in err
    status, _, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--gate", gate, "--task", fleet.task
    )
    assert status == 2 and "has no evaluation of" in err
    status, _, err = run(
        capsys, fleet, "n_ci", "gate", "eval", "--gate", "beef0000", "--task", fleet.task
    )
    assert status == 2 and "no gate beef0000" in err


# -- person drafts -----------------------------------------------------------------


def sign_drafts(fleet: Fleet, node_name: str) -> list[dict[str, Any]]:
    """Sign every waiting draft of the node's person, as the web page would."""
    signed = []
    with fleet.node(node_name) as node:
        for draft in team_drafts(node.home, node.team):
            assert draft.id is not None
            person = fleet.team.person(draft.person)
            signature = person.authenticator.signature_for(draft.id, person.key)
            event = signed_event(draft, signature)
            assert node.submit(event).status is Status.VALID
            signed.append(event)
            (node.home.drafts_dir(node.team) / f"{draft.id[7:]}.json").unlink()
        node.refresh()
    return signed


def test_rule_define_and_gate_configure_make_person_drafts(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    status, out, err = run(
        capsys, fleet, "n_luis_mac", "rule", "define", "--rule", json.dumps(RULE),
        "--scope", "team", "--port", "1",
    )  # fmt: skip
    assert status == 0, err
    assert re.search(r"^draft [0-9a-f]{8}  rule.defined  must_not_depend \(team\)$", out, re.M)
    with fleet.node("n_luis_mac") as node:
        assert not [e for e in node.store.valid_events() if e["type"] == "rule.defined"]
    [defined] = sign_drafts(fleet, "n_luis_mac")
    assert defined["actor"] == {"kind": "person", "person": "p_luis"}
    assert defined["signature"]["scheme"] == "webauthn-es256"
    assert defined["data"] == {"rule": RULE, "scope": "team"}

    status, out, err = run(
        capsys, fleet, "n_luis_mac", "gate", "configure", "--point", "merge",
        "--rule", defined["id"][7:15], "--evaluator", "k_ci", "--port", "1",
    )  # fmt: skip
    assert status == 0, err
    assert "gate.configured  merge, 1 rule, evaluators k_ci" in out
    [configured] = sign_drafts(fleet, "n_luis_mac")
    assert configured["data"] == {
        "point": "merge",
        "rules": [defined["id"]],
        "strict": False,
        "evaluators": ["k_ci"],
    }
    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
    assert rules.rules_in_force(doc, configured["id"]) == {defined["id"]: RULE}

    status, out, err = run(
        capsys, fleet, "n_luis_mac", "gate", "configure", "--point", "merge",
        "--rule", defined["id"], "--strict", "--evaluator", "k_ci", "--evaluator", "k_ci",
        "--port", "1",
    )  # fmt: skip
    assert status == 0, err
    assert "a new gate: the 1 merge gate already configured still counts" in out
    [strict] = sign_drafts(fleet, "n_luis_mac")
    assert strict["data"]["strict"] is True and strict["data"]["evaluators"] == ["k_ci"]


def test_rule_and_gate_drafts_refuse_what_cannot_be_signed(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    def refused(node: str, *argv: str) -> str:
        status, _, err = run(capsys, fleet, node, *argv, "--port", "1")
        assert status == 2, err
        return str(err)

    rule = json.dumps(RULE)
    assert "not a JSON object" in refused("n_luis_mac", "rule", "define", "--rule", "[1]")
    assert "unknown rule kind 'nope'" in refused(
        "n_luis_mac", "rule", "define", "--rule", '{"kind": "nope"}'
    )
    assert "p_ana is not an admin of team" in refused("n_ana_mac", "rule", "define", "--rule", rule)
    assert "no rule version deadbeef" in refused(
        "n_luis_mac", "gate", "configure", "--point", "merge", "--rule", "deadbeef"
    )
    version, _ = governance(fleet)
    assert "k_nobody is not a node key" in refused(
        "n_luis_mac", "gate", "configure", "--point", "merge", "--rule", version,
        "--evaluator", "k_nobody",
    )  # fmt: skip
    assert "a strict gate needs an evaluator" in refused(
        "n_luis_mac", "gate", "configure", "--point", "merge", "--rule", version, "--strict"
    )
    assert "p_ana is not an admin of the team" in refused(
        "n_ana_mac", "gate", "configure", "--point", "merge", "--rule", version
    )
    with fleet.node("n_luis_mac") as node:
        assert team_drafts(node.home, node.team) == []


def refusals(fleet: Fleet, capsys: pytest.CaptureFixture[str]) -> Any:
    def refused(node: str, *argv: str) -> str:
        status, _, err = run(capsys, fleet, node, *argv, "--port", "1")
        assert status == 2, err
        return str(err)

    return refused


def test_rule_retire_drafts_a_retirement_that_gates_then_skip(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    # Spec question 0018, item 2: `rule.retired`, a person draft signed with a passkey.
    version, gate = governance(fleet)
    status, out, err = run(
        capsys, fleet, "n_luis_mac", "rule", "retire", version[7:15], "--port", "1"
    )
    assert status == 0, err
    assert re.search(rf"^draft [0-9a-f]{{8}}  rule.retired  {version[7:15]}$", out, re.M)
    assert "once signed, the 1 gate listing it no longer enforces it" in out
    [retired] = sign_drafts(fleet, "n_luis_mac")
    assert retired["actor"] == {"kind": "person", "person": "p_luis"}
    assert retired["data"] == {"rule": version}
    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
    assert doc["rules"][version]["retired_by"] == retired["id"]
    assert doc["rules"][version]["in_force"] is False
    assert rules.rules_in_force(doc, gate) == {}

    refused = refusals(fleet, capsys)
    assert "was retired by" in refused("n_luis_mac", "rule", "retire", version)
    assert "was retired by" in refused(
        "n_luis_mac", "gate", "configure", "--point", "merge", "--rule", version
    )
    with fleet.node("n_luis_mac") as node:
        decision = fleet.team.submit(node.store, "decision.proposed", {
            "subject": "Core stays apart", "alternatives": ["enforce"], "recommended": 0,
            "scope": "team", "anchors": [], "rule": RULE,
        })  # fmt: skip
        other = fleet.team.submit(node.store, "rule.defined", {"rule": RULE, "scope": "team"})
        node.sync()
    sync(fleet, "n_ana_mac")
    assert "is a decision's rule: supersede the decision" in refused(
        "n_luis_mac", "rule", "retire", decision["id"]
    )
    assert "p_ana is not an admin of team" in refused("n_ana_mac", "rule", "retire", other["id"])
    with fleet.node("n_luis_mac") as node:
        assert team_drafts(node.home, node.team) == []


def test_gate_configure_replaces_a_gate_that_then_counts_at_no_point(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    # Spec question 0018, item 4: `gate.configured.replaces`.
    version, gate = governance(fleet)
    status, out, err = run(
        capsys, fleet, "n_luis_mac", "gate", "configure", "--point", "merge",
        "--rule", version, "--replaces", gate[7:15], "--port", "1",
    )  # fmt: skip
    assert status == 0, err
    assert f"gate.configured  merge, 1 rule, replaces {gate[7:15]}" in out
    assert f"once signed, gate {gate[7:15]} counts at no point" in out
    assert "a new gate" not in out
    [replacing] = sign_drafts(fleet, "n_luis_mac")
    assert replacing["data"] == {
        "point": "merge",
        "rules": [version],
        "strict": False,
        "replaces": gate,
    }
    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
    assert doc["gates"][gate]["replaced_by"] == [replacing["id"]]

    status, _, err = run(
        capsys, fleet, "n_luis_mac", "gate", "eval", "--gate", gate[7:15], "--task", fleet.task
    )
    assert status == 2 and f"gate {gate[7:15]} was replaced by {replacing['id'][7:15]}" in err
    refused = refusals(fleet, capsys)
    assert "was already replaced by" in refused(
        "n_luis_mac", "gate", "configure", "--point", "merge", "--rule", version,
        "--replaces", gate,
    )  # fmt: skip
    assert "pass --rule, or --replaces" in refused(
        "n_luis_mac", "gate", "configure", "--point", "merge"
    )
    # Replacing a gate with one without rules retires it.
    status, out, err = run(
        capsys, fleet, "n_luis_mac", "gate", "configure", "--point", "merge",
        "--replaces", replacing["id"], "--port", "1",
    )  # fmt: skip
    assert status == 0, err
    assert "gate.configured  merge, 0 rules, replaces" in out


def test_the_node_never_signs_rules_gates_or_keys() -> None:
    """Invariant 5: no agent or system path emits rule.*, gate.configured or key.*."""
    from agatha_core.store import SQLiteEventStore
    from agatha_node.emit import Emitter

    store = SQLiteEventStore(":memory:")
    emitter = Emitter(store, "tm_test", "n_x", "k_x", Ed25519PrivateKey.generate(), "p_luis")
    for type_ in (
        "rule.defined",
        "rule.retired",
        "gate.configured",
        "key.registered",
        "key.revoked",
    ):
        for actor in (emitter.agent_actor("claude-code"), emitter.system_actor("gate")):
            with pytest.raises(EmitRefused):
                emitter.build(type_, actor, {})


# -- keys of other nodes -------------------------------------------------------------


def public_key() -> str:
    return b64url_encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw())


def test_key_register_drafts_another_nodes_key_for_its_person(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    key = public_key()
    status, out, err = run(
        capsys, fleet, "n_luis_mac", "key", "register", "--node", "--for-node", "n_ci_gh",
        f"--public-key={key}", "--port", "1",
    )  # fmt: skip
    assert status == 0, err
    assert "key.registered  k_ci_gh (node) of p_luis" in out
    [registered] = sign_drafts(fleet, "n_luis_mac")
    assert registered["data"] == {
        "key": "k_ci_gh",
        "key_class": "node",
        "person": "p_luis",
        "public_key": key,
        "node": "n_ci_gh",
    }
    with fleet.node("n_luis_mac") as node:
        doc = node.state().doc
    assert doc["keys"]["k_ci_gh"]["node"] == "n_ci_gh"
    status, out, _ = run(
        capsys, fleet, "n_luis_mac", "key", "register", "--node", "--for-node", "n_ci_gh",
        f"--public-key={key}", "--port", "1",
    )  # fmt: skip
    assert status == 0 and "node key k_ci_gh is already registered" in out


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["--for-node", "n_x", "--public-key", "AAAA"], "pass --node"),
        (["--node", "--for-node", "n_x"], "--for-node needs --public-key"),
        (["--node", "--public-key", "AAAA"], "--public-key needs --for-node"),
        (["--node", "--for-node", "N_X", "--public-key", "AAAA"], "node name must match"),
        (["--node", "--for-node", "n_x", "--public-key", "AAAA"], "32-byte ed25519 key"),
        (["--node", "--for-node", "n_luis_mac", "--public-key", "AAAA"], "this node's own key"),
    ],
)
def test_key_register_for_another_node_checks_its_arguments(
    fleet: Fleet, capsys: pytest.CaptureFixture[str], argv: list[str], message: str
) -> None:
    status, _, err = run(capsys, fleet, "n_luis_mac", "key", "register", *argv, "--port", "1")
    assert status == 2 and message in err


def test_init_imports_a_node_key_kept_as_a_secret(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The CI node's key is made once with `agatha init`; CI recreates the node from it."""
    made = Home(tmp_path / "made")
    assert main(["--home", str(made.root), "init", "--node", "n_ci"]) == 0
    printed = capsys.readouterr().out
    secret = made.key_path("n_ci").read_text()
    secret_file = tmp_path / "secret"
    secret_file.write_text(secret)
    again = Home(tmp_path / "again")
    assert (
        main(["--home", str(again.root), "init", "--node", "n_ci", "--key-file", str(secret_file)])
        == 0
    )
    assert capsys.readouterr().out.splitlines()[1] == printed.splitlines()[1]
    assert again.key_path("n_ci").read_text() == secret
    assert stat.S_IMODE(again.key_path("n_ci").stat().st_mode) == 0o600
    import io

    monkeypatch.setattr(sys, "stdin", io.StringIO(secret))
    stdin_home = Home(tmp_path / "stdin")
    assert main(["--home", str(stdin_home.root), "init", "--node", "n_ci", "--key-file", "-"]) == 0
    assert stdin_home.key_path("n_ci").read_text() == secret
    secret_file.write_text("not a key\n")
    status = main(["--home", str(tmp_path / "bad"), "init", "--key-file", str(secret_file)])
    assert status == 2 and "is not a base64url ed25519 private key" in capsys.readouterr().err


# -- read API for the web ---------------------------------------------------------------


def test_gates_api_shows_rules_results_evaluations_and_disputes(
    fleet: Fleet, scanner: Path, code: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    rule, gate = governance(fleet, evaluators=["k_ci"])
    truth = honest(capsys, fleet, "n_ana_mac", gate, scanner, code)
    forged = forge(fleet, "n_ana_mac", truth, result="passed", violations=[])
    sync(fleet, "n_ci")
    path, base, _ = code
    run(
        capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", forged["id"],
        "--path", str(path), "--base", base, "--scanner", str(scanner),
    )  # fmt: skip
    client = TestClient(create_app(fleet.homes["n_ci"]))
    team = fleet.team.team
    listed = client.get(f"/api/t/{team}/gates")
    assert listed.status_code == 200, listed.text
    shown = listed.json()["gates"][gate]
    assert shown["point"] == "merge" and shown["strict"] is False
    assert shown["evaluators"] == ["k_ci"]
    assert shown["rules"] == [
        {"version": rule, "rule": RULE, "scope": "team", "origin": "rule.defined", "in_force": True}
    ]
    assert shown["results"][KEY]["result"] == "disputed"
    [dispute] = shown["disputes"]
    assert dispute["target"] == KEY and "resolved_by" not in dispute
    one = client.get(f"/api/t/{team}/gates/{gate}")
    assert one.status_code == 200, one.text
    detail = one.json()
    assert detail["gate"] == gate
    assert [(e["id"], e["key"], e["trusted"], e["target"]) for e in detail["evaluations"]] == [
        (forged["id"], "k_ana_mac", False, KEY),
        (detail["evaluations"][1]["id"], "k_ci", True, KEY),
    ]
    assert detail["evaluations"][1]["data"]["result"] == "failed"
    assert detail["rejected"] == []
    assert client.get(f"/api/t/{team}/gates/sha256:{'0' * 64}").status_code == 404


def test_gates_api_lists_evaluations_a_strict_gate_rejected(
    fleet: Fleet, scanner: Path, code: tuple[Path, str, str], capsys: pytest.CaptureFixture[str]
) -> None:
    _, gate = governance(fleet, strict=True, evaluators=["k_ci"])
    truth = honest(capsys, fleet, "n_ana_mac", gate, scanner, code)
    with fleet.node("n_ana_mac") as node:
        emitter = node.emitter
        forged, _ = emitter.emit("gate.evaluated", emitter.system_actor("gate"), truth)
    client = TestClient(create_app(fleet.homes["n_ana_mac"]))
    detail = client.get(f"/api/t/{fleet.team.team}/gates/{gate}").json()
    assert detail["evaluations"] == []
    assert detail["rejected"] == [
        {"id": forged["id"], "key": "k_ana_mac", "reason": "untrusted_evaluator", "target": KEY}
    ]


@pytest.fixture(autouse=True)
def no_stray_worktrees(code: tuple[Path, str, str]) -> Iterator[None]:
    yield
    path = code[0]
    if path.exists():
        assert git(path, "worktree", "list", "--porcelain").count("worktree ") == 1
    shutil.rmtree(path, ignore_errors=True)


def test_a_violation_that_is_not_nfc_is_refused_with_a_clear_error(
    fleet: Fleet, scanner: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A path in NFD (macOS can create one) cannot be in an event (spec question 0022, item 5)."""
    _, gate = governance(fleet)
    path = tmp_path / "nfd"
    path.mkdir()
    git(path, "init", "-q", "--initial-branch=main")
    head = commit(path, [["app/payments/café.py", "app/inventory/stock.py"]], "nfd")
    status, _, err = run(
        capsys, fleet, "n_ci",
        "gate", "eval", "--gate", gate, "--pr", str(PR), "--repo", REPO, "--path", str(path),
        "--head", head, "--scanner", str(scanner),
    )  # fmt: skip
    assert status == 1
    assert "cannot be recorded" in err
    with fleet.node("n_ci") as node:
        assert evaluations(node) == []
