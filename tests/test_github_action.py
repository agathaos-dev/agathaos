"""The agatha-gate GitHub Action (integrations/github-action), without GitHub.

The script runs against a real team: a bare git repository as the log remote,
node homes from node/tests/nodekit.py, the `agatha` command line of this
workspace and node/tests/fake_scan.py as the scanner. The pull request event is
the recorded payload of tests/fixtures/github, with the test's commits.
action.yml and .github/workflows/agatha-gate.yml are checked as text: pinned
actions, secrets only where they are used, no expressions inside scripts.
"""

import io
import json
import os
import re
import shlex
import stat
import sys
from pathlib import Path
from typing import Any

import agatha_gate
import pytest
from agatha_core.encoding import b64url_encode
from agatha_gate import Outcome, Problem, Skipped
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from nodekit import Fleet, found_team, git
from test_gates import FORBIDDEN, NODES, REPO, commit, evaluations, governance

ROOT = Path(__file__).resolve().parent.parent
ACTION = ROOT / "integrations" / "github-action"
WORKFLOW = ROOT / ".github" / "workflows" / "agatha-gate.yml"
# agathaOS's own gate workflow: the public export leaves it out (docs/decisions/0193).
needs_workflow = pytest.mark.skipif(not WORKFLOW.exists(), reason="no agatha-gate.yml here")
EVENT = ROOT / "tests" / "fixtures" / "github" / "pull_request.synchronize.json"
FAKE = ROOT / "node" / "tests" / "fake_scan.py"
DEPLOY_KEY_TEXT = "-----BEGIN OPENSSH PRIVATE KEY-----\nnot-a-real-deploy-key\n-----END"


# -- workflow commands ---------------------------------------------------------------


def test_commands_escape_data_and_properties_as_actions_core_does() -> None:
    line = agatha_gate.command(
        "error", "50% done\nnext: a, b", file="app/a,b.py", line=3, title="x: y"
    )
    assert line == "::error file=app/a%2Cb.py,line=3,title=x%3A y::50%25 done%0Anext: a, b"
    assert agatha_gate.command("notice", "plain") == "::notice::plain"


def read_outputs(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text().splitlines())


# -- check and plan ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("present", "missing"),
    [
        ({}, "node-key and log-deploy-key"),
        ({"AGATHA_GATE_NODE_KEY": "k"}, "log-deploy-key"),
        ({"AGATHA_GATE_DEPLOY_KEY": "d"}, "node-key"),
    ],
)
def test_without_the_secrets_the_action_says_so_and_does_nothing(
    tmp_path: Path, present: dict[str, str], missing: str
) -> None:
    outputs = tmp_path / "outputs"
    env = {"GITHUB_OUTPUT": str(outputs), **present}
    out = io.StringIO()
    assert agatha_gate.main(["check"], env, out) == 0
    assert out.getvalue().startswith(f"::notice title=agatha-gate::No {missing}: nothing")
    assert "integrations/github-action/README.md" in out.getvalue()
    assert read_outputs(outputs) == {"enabled": "false"}
    # `run` alone says the same and touches nothing.
    out = io.StringIO()
    assert agatha_gate.main(["run"], {**env, "RUNNER_TEMP": str(tmp_path)}, out) == 0
    assert "nothing was evaluated" in out.getvalue()
    assert not (tmp_path / "agatha-gate").exists()


def test_with_both_secrets_the_action_is_enabled(tmp_path: Path) -> None:
    outputs = tmp_path / "outputs"
    env = {
        "GITHUB_OUTPUT": str(outputs),
        "AGATHA_GATE_NODE_KEY": "k",
        "AGATHA_GATE_DEPLOY_KEY": "d",
    }
    out = io.StringIO()
    assert agatha_gate.main(["check"], env, out) == 0
    assert out.getvalue() == ""
    assert read_outputs(outputs) == {"enabled": "true"}


def event_file(tmp_path: Path, head: str, base: str, base_ref: str = "main") -> Path:
    event = json.loads(EVENT.read_text())
    event["pull_request"]["head"]["sha"] = head
    event["pull_request"]["base"]["sha"] = base
    event["pull_request"]["base"]["ref"] = base_ref
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event))
    return path


def test_the_pull_request_comes_from_the_recorded_event() -> None:
    env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_EVENT_PATH": str(EVENT)}
    assert agatha_gate.pull_request(env) == agatha_gate.PullRequest(
        number=42, head="1" * 40, base="2" * 40, base_ref="main"
    )
    assert agatha_gate.pull_request({**env, "GITHUB_EVENT_NAME": "push"}) is None


def test_plan_evaluates_against_the_merge_base(tmp_path: Path) -> None:
    # The base branch moved on after the pull request branched: violations that
    # only the base branch's new commits fixed must not count against the head.
    code = tmp_path / "code"
    code.mkdir()
    git(code, "init", "-q", "--initial-branch=main")
    fork_point = commit(code, [], "start")
    git(code, "switch", "-q", "-c", "feature")
    head = commit(code, [FORBIDDEN], "feature")
    git(code, "switch", "-q", "main")
    moved = commit(code, [], "main moves on")
    outputs = tmp_path / "outputs"
    env = {
        **os.environ,
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_EVENT_PATH": str(event_file(tmp_path, head, moved)),
        "GITHUB_OUTPUT": str(outputs),
        "AGATHA_GATE_PATH": str(code),
    }
    assert agatha_gate.main(["plan"], env, io.StringIO()) == 0
    assert read_outputs(outputs) == {
        "pull-request": "true",
        "number": "42",
        "head": head,
        "base": fork_point,
    }
    missing = {**env, "GITHUB_EVENT_PATH": str(event_file(tmp_path, "f" * 40, moved))}
    out = io.StringIO()
    assert agatha_gate.main(["plan"], missing, out) == 1
    assert "is not in" in out.getvalue() and "fetch-depth: 0" in out.getvalue()


def test_plan_of_another_event_evaluates_nothing(tmp_path: Path) -> None:
    outputs = tmp_path / "outputs"
    env = {"GITHUB_EVENT_NAME": "push", "GITHUB_OUTPUT": str(outputs)}
    out = io.StringIO()
    assert agatha_gate.main(["plan"], env, out) == 0
    assert "Not a pull_request event" in out.getvalue()
    assert read_outputs(outputs) == {"pull-request": "false"}


# -- pieces of run -------------------------------------------------------------------


def test_the_deploy_key_exists_only_while_it_is_used(tmp_path: Path) -> None:
    with agatha_gate.deploy_key(tmp_path, DEPLOY_KEY_TEXT + "\r\n") as env:
        key = tmp_path / "ssh" / "deploy_key"
        assert stat.S_IMODE(key.stat().st_mode) == 0o600
        assert key.read_text() == DEPLOY_KEY_TEXT + "\n"
        known = (tmp_path / "ssh" / "known_hosts").read_text()
        assert known.startswith("github.com ssh-ed25519 ")
        ssh = shlex.split(env["GIT_SSH_COMMAND"])
        assert ssh[:3] == ["ssh", "-i", str(key)]
        assert "StrictHostKeyChecking=yes" in ssh and "BatchMode=yes" in ssh
        assert f"UserKnownHostsFile={tmp_path / 'ssh' / 'known_hosts'}" in ssh
    assert not key.exists()


def test_child_processes_get_no_secrets() -> None:
    env = {
        "PATH": "/bin",
        "AGATHA_GATE_NODE_KEY": "k",
        "AGATHA_GATE_DEPLOY_KEY": "d",
        "ACTIONS_RUNTIME_TOKEN": "t",
        "GITHUB_TOKEN": "g",
        "AGATHA_GATE_SETUP": "uv sync",
    }
    assert agatha_gate.child_env(env) == {"PATH": "/bin", "AGATHA_GATE_SETUP": "uv sync"}


def test_the_repository_slug_is_lowercase() -> None:
    env = {"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "agathaos-dev/agathaos"}
    assert agatha_gate.repo_slug(env) == "github.com/agathaos-dev/agathaos"


GATES: dict[str, Any] = {
    "team": "tm_test",
    "gates": {
        "sha256:" + "a" * 64: {
            "point": "merge",
            "rules": [],
            "strict": True,
            "evaluators": ["k_ci"],
        },  # fmt: skip
        "sha256:" + "b" * 64: {"point": "merge", "rules": [], "strict": False},
        "sha256:" + "c" * 64: {"point": "close", "rules": [], "strict": False},
        "sha256:" + "d" * 64: {
            "point": "merge",
            "rules": [],
            "strict": True,
            "evaluators": ["k_x"],
        },  # fmt: skip
    },
}


def test_every_merge_gate_is_evaluated_unless_it_would_reject_the_ci_key() -> None:
    selected, skipped = agatha_gate.select_gates(GATES, [], "k_ci")
    assert selected == ["sha256:" + "a" * 64, "sha256:" + "b" * 64]
    assert skipped == [
        Skipped("sha256:" + "d" * 64, "strict gate; k_ci is not one of its evaluators")
    ]
    selected, _ = agatha_gate.select_gates(GATES, ["cccc"], "k_ci")
    assert selected == ["sha256:" + "c" * 64]
    with pytest.raises(Problem, match="no gate eeee"):
        agatha_gate.select_gates(GATES, ["eeee"], "k_ci")


def test_a_replaced_gate_is_skipped() -> None:
    # SPEC section 8, "Gates": a replaced gate counts at no point (spec question 0018).
    replaced = "sha256:" + "a" * 64
    doc = {
        "gates": {
            **GATES["gates"],
            replaced: {**GATES["gates"][replaced], "replaced_by": ["sha256:" + "b" * 64]},
        }
    }
    selected, skipped = agatha_gate.select_gates(doc, [], "k_ci")
    assert selected == ["sha256:" + "b" * 64]
    assert skipped[0] == Skipped(replaced, "replaced by " + "b" * 12)
    _, skipped = agatha_gate.select_gates(doc, ["aaaa"], "k_ci")
    assert skipped == [Skipped(replaced, "replaced by " + "b" * 12)]


def test_the_ci_key_must_be_registered_and_not_revoked() -> None:
    agatha_gate.check_key({"keys": {"k_ci": {"key_class": "node"}}}, "k_ci")
    with pytest.raises(Problem, match="k_ci is not registered"):
        agatha_gate.check_key({"team": "tm_test", "keys": {}}, "k_ci")
    with pytest.raises(Problem, match="revoked"):
        agatha_gate.check_key({"keys": {"k_ci": {"revoked_by": "sha256:" + "e" * 64}}}, "k_ci")


def violation(n: int) -> dict[str, Any]:
    return {
        "rule": "sha256:" + "f" * 64,
        "kind": "layers",
        "reason": "reference",
        "from": f"core/m{n}.py",
        "to": "node/x.py",
        "from_layer": 2,
        "to_layer": 1,
        "anchors": [{"kind": "file", "repo": REPO, "path": f"core/m{n}.py", "line": n}],
    }


def test_annotations_point_at_the_violations_and_stop_at_github_s_limit() -> None:
    gate = "sha256:" + "a" * 64
    failed = Outcome(gate, "merge", "failed", "sha256:" + "1" * 64,
                     data={"violations": [violation(n) for n in range(1, 13)]})  # fmt: skip
    evidence = {"rule": "sha256:" + "f" * 64, "kind": "requires_evidence", "reason": "missing",
                "anchors": []}  # fmt: skip
    lines = agatha_gate.annotation_lines([failed], [Skipped("sha256:" + "d" * 64, "why")])
    errors = [line for line in lines if line.startswith("::error")]
    assert len(errors) == agatha_gate.MAX_ANNOTATIONS
    assert errors[0] == (
        "::error file=core/m1.py,line=1,title=agatha-gate%3A layers::layers: core/m1.py -> "
        "node/x.py (layer 2 -> 1) breaks rule ffffffff of the merge gate aaaaaaaa"
    )
    assert errors[-1] == "::error title=agatha-gate::3 more: see the job summary"
    assert lines[-1] == "::notice title=agatha-gate::gate dddddddd skipped: why"
    [line] = agatha_gate.annotation_lines(
        [Outcome(gate, "merge", "failed", data={"violations": [evidence]})], []
    )
    assert line == (
        "::error title=agatha-gate%3A requires_evidence::requires_evidence: missing "
        "breaks rule ffffffff of the merge gate aaaaaaaa"
    )
    [line] = agatha_gate.annotation_lines([Outcome(gate, "merge", "error", error="no scanner")], [])
    assert line == "::error title=agatha-gate%3A not evaluated::gate aaaaaaaa: no scanner"


def test_the_summary_lists_every_violation() -> None:
    gate = "sha256:" + "a" * 64
    outcomes = [
        Outcome(gate, "merge", "failed", "sha256:" + "1" * 64,
                data={"violations": [violation(n) for n in range(1, 13)]},
                signals=["sha256:" + "5" * 64]),
        Outcome("sha256:" + "b" * 64, "merge", "passed", "sha256:" + "2" * 64,
                data={"violations": []}),
    ]  # fmt: skip
    text = agatha_gate.summary(
        outcomes, [], pr=7, head="3" * 40, base="4" * 40, base_ref="main", repo=REPO,
        key="k_ci", synced=True,
    )  # fmt: skip
    assert text.startswith("## Agatha gate: failed\n")
    assert "| `aaaaaaaa` | merge | failed | 12 | `11111111` |" in text
    assert "| `bbbbbbbb` | merge | passed | 0 | `22222222` |" in text
    assert text.count("- layers: core/m") == 12
    assert "- layers: core/m12.py -> node/x.py (layer 2 -> 1) at `core/m12.py:12`" in text
    assert "Signed by the CI node key `k_ci` and pushed to the team log." in text
    assert "Dispute signals raised: `55555555`." in text


# -- run, end to end -------------------------------------------------------------------


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    """p_luis with his laptop and the CI node (k_ci, registered), p_ana with hers."""
    return found_team(tmp_path, NODES)


@pytest.fixture
def scanner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "bin" / "agatha-scan"
    path.parent.mkdir()
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I "{FAKE}" "$@"\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("FAKE_SCAN_LOG", str(tmp_path / "scan.log"))
    return path


def code_repo(tmp_path: Path) -> tuple[Path, str, str, str]:
    """A base commit, a clean pull request head and one that breaks the rule."""
    path = tmp_path / "code"
    path.mkdir()
    git(path, "init", "-q", "--initial-branch=main")
    (path / ".gitignore").write_text("build/\n")
    base = commit(path, [["app/api.py", "app/payments/charge.py"]], "base")
    git(path, "switch", "-q", "-c", "feature")
    clean = commit(path, [["app/api.py", "app/payments/charge.py"]], "clean")
    broken = commit(path, [["app/api.py", "app/payments/charge.py"], FORBIDDEN], "broken")
    return path, base, clean, broken


def action_env(
    fleet: Fleet, tmp_path: Path, scanner: Path, path: Path, head: str, base: str
) -> dict[str, str]:
    node_key = (fleet.homes["n_ci"].root / "keys" / "n_ci.ed25519").read_text()
    runner = tmp_path / "runner"
    runner.mkdir(exist_ok=True)
    return {
        **os.environ,
        "RUNNER_TEMP": str(runner),
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_EVENT_PATH": str(event_file(tmp_path, head, base)),
        "GITHUB_OUTPUT": str(tmp_path / "outputs"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
        "AGATHA_GATE_NODE_KEY": node_key,
        "AGATHA_GATE_DEPLOY_KEY": DEPLOY_KEY_TEXT,
        "AGATHA_GATE_LOG_REMOTE": fleet.remote,
        "AGATHA_GATE_PERSON": "p_luis",
        "AGATHA_GATE_REPO": REPO,
        "AGATHA_GATE_PATH": str(path),
        "AGATHA_GATE_AGATHA": f"{shlex.quote(sys.executable)} -m agatha_node",
        "AGATHA_GATE_SCANNER": str(scanner),
        # The setup sees what an indexer of the pull request's code would see.
        "AGATHA_GATE_SETUP": f"mkdir -p build/bin && env > {shlex.quote(str(tmp_path))}/seen",
        "AGATHA_GATE_BIN_DIR": "build/bin",
        "AGATHA_GATE_INDEXES": str(tmp_path / "indexes"),
    }


def scans(tmp_path: Path) -> list[dict[str, Any]]:
    log = tmp_path / "scan.log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def test_a_pull_request_that_breaks_a_signed_rule_fails_the_check(
    fleet: Fleet, scanner: Path, tmp_path: Path
) -> None:
    # Phase 5 acceptance criterion 5, without GitHub: the Action evaluates the
    # strict merge gate as the CI node, pushes the signed evaluation to the log
    # and fails, with an annotation on the file and line of the violation.
    rule, gate = governance(fleet, strict=True, evaluators=["k_ci"])
    path, base, _, broken = code_repo(tmp_path)
    env = action_env(fleet, tmp_path, scanner, path, broken, base)
    out = io.StringIO()
    assert agatha_gate.main(["run"], env, out) == 1

    printed = out.getvalue().splitlines()
    assert (
        f"::error file={FORBIDDEN[0]},line=1,title=agatha-gate%3A must_not_depend::"
        f"must_not_depend: {FORBIDDEN[0]} -> {FORBIDDEN[1]} breaks rule {rule[7:15]} "
        f"of the merge gate {gate[7:15]}"
    ) in printed
    outputs = read_outputs(tmp_path / "outputs")
    assert outputs["result"] == "failed"
    summary = (tmp_path / "summary.md").read_text()
    assert summary.startswith("## Agatha gate: failed\n")
    assert "pushed to the team log" in summary

    with fleet.node("n_luis_mac") as node:
        node.sync()
        [evaluation] = evaluations(node)
        doc = node.state().doc
    assert outputs["evaluations"] == evaluation["id"]
    assert evaluation["signature"]["key"] == "k_ci"
    assert evaluation["actor"] == {"kind": "system", "node": "n_ci", "source": "gate"}
    assert evaluation["data"]["commit"] == broken
    assert evaluation["data"]["target"] == {"kind": "pr", "repo": REPO, "number": 42}
    key = f"pr:{REPO}#42"
    assert doc["gate_results"][gate][key] == {"result": "failed", "evaluation": evaluation["id"]}
    assert doc["invalid_by_authority"] == []

    # The secrets reached no child process, and nothing of the node is left behind.
    seen = (tmp_path / "seen").read_text()
    assert "AGATHA_GATE_NODE_KEY" not in seen
    assert "not-a-real-deploy-key" not in seen and "AGATHA_GATE_DEPLOY_KEY" not in seen
    assert env["AGATHA_GATE_NODE_KEY"].strip() not in seen
    assert not (tmp_path / "runner" / "agatha-gate").exists()
    indexed = [e for e in scans(tmp_path) if e["command"] == "index"]
    assert {e["commit"] for e in indexed} == {base, broken}
    assert all(e["first_on_path"].endswith("/build/bin") for e in indexed)
    assert sorted(p.name for p in (tmp_path / "indexes").iterdir()) == sorted([base, broken])


def test_the_fixed_pull_request_passes_and_reuses_the_base_index(
    fleet: Fleet, scanner: Path, tmp_path: Path
) -> None:
    _, gate = governance(fleet, strict=True, evaluators=["k_ci"])
    path, base, clean, broken = code_repo(tmp_path)
    assert (
        agatha_gate.main(
            ["run"], action_env(fleet, tmp_path, scanner, path, broken, base), io.StringIO()
        )
        == 1
    )
    out = io.StringIO()
    env = action_env(fleet, tmp_path, scanner, path, clean, base)
    assert agatha_gate.main(["run"], env, out) == 0, out.getvalue()
    assert read_outputs(tmp_path / "outputs")["result"] == "passed"
    assert not [line for line in out.getvalue().splitlines() if line.startswith("::error")]
    indexed = [e["commit"] for e in scans(tmp_path) if e["command"] == "index"]
    assert indexed.count(base) == 1 and indexed[-1] == clean
    with fleet.node("n_luis_mac") as node:
        node.sync()
        doc = node.state().doc
    assert doc["gate_results"][gate][f"pr:{REPO}#42"]["result"] == "passed"
    assert len(evaluations_of(fleet)) == 2


def evaluations_of(fleet: Fleet) -> list[dict[str, Any]]:
    with fleet.node("n_luis_mac") as node:
        return evaluations(node)


def test_without_a_merge_gate_the_action_passes_with_a_notice(
    fleet: Fleet, scanner: Path, tmp_path: Path
) -> None:
    governance(fleet, point="close")
    path, base, _, broken = code_repo(tmp_path)
    out = io.StringIO()
    env = action_env(fleet, tmp_path, scanner, path, broken, base)
    assert agatha_gate.main(["run"], env, out) == 0
    assert "::notice title=agatha-gate::No merge gate to evaluate in team" in out.getvalue()
    assert read_outputs(tmp_path / "outputs")["result"] == "skipped"
    assert scans(tmp_path) == []
    assert evaluations_of(fleet) == []


def test_an_unregistered_ci_key_fails_with_what_to_do(
    fleet: Fleet, scanner: Path, tmp_path: Path
) -> None:
    governance(fleet)
    path, base, _, broken = code_repo(tmp_path)
    env = action_env(fleet, tmp_path, scanner, path, broken, base)
    other = Ed25519PrivateKey.generate().private_bytes_raw()
    env.update(AGATHA_GATE_NODE_KEY=b64url_encode(other), AGATHA_GATE_NODE="n_ci2")
    out = io.StringIO()
    assert agatha_gate.main(["run"], env, out) == 1
    assert "the CI node key k_ci2 is not registered in team" in out.getvalue()
    assert read_outputs(tmp_path / "outputs")["result"] == "error"
    assert evaluations_of(fleet) == []


def test_a_scanner_failure_fails_the_check_and_emits_nothing(
    fleet: Fleet, scanner: Path, tmp_path: Path
) -> None:
    governance(fleet, strict=True, evaluators=["k_ci"])
    path, base, _, broken = code_repo(tmp_path)
    env = action_env(fleet, tmp_path, scanner, path, broken, base)
    env["AGATHA_GATE_SETUP"] = "exit 3"
    out = io.StringIO()
    assert agatha_gate.main(["run"], env, out) == 1
    assert "title=agatha-gate%3A not evaluated::gate " in out.getvalue()
    assert "setup command failed" in out.getvalue()
    assert read_outputs(tmp_path / "outputs") == {"result": "failed", "evaluations": ""}
    assert evaluations_of(fleet) == []


# -- action.yml and the workflow, as text --------------------------------------------


def uses(text: str) -> list[str]:
    return re.findall(r"^\s+(?:- )?uses: (\S+)", text, re.MULTILINE)


@pytest.mark.parametrize(
    "path", [ACTION / "action.yml", pytest.param(WORKFLOW, marks=needs_workflow)]
)
def test_every_remote_action_is_pinned_by_commit_sha(path: Path) -> None:
    found = [u for u in uses(path.read_text()) if not u.startswith("./")]
    assert found
    for reference in found:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", reference), reference


@pytest.mark.parametrize(
    "path", [ACTION / "action.yml", pytest.param(WORKFLOW, marks=needs_workflow)]
)
def test_scripts_take_inputs_from_the_environment_not_from_expressions(path: Path) -> None:
    # An expression inside `run:` is pasted into the script before it runs.
    text = path.read_text()
    blocks = re.findall(r"^(\s+)(?:- )?run: (?:[|>]-?\n((?:\1  .*\n|\s*\n)*)|(.*)\n)", text,
                        re.MULTILINE)  # fmt: skip
    assert blocks
    for _, block, line in blocks:
        assert "${{" not in block + line, block + line


def test_secrets_reach_only_the_steps_that_use_them() -> None:
    action = (ACTION / "action.yml").read_text()
    assert action.count("${{ inputs.node-key }}") == 2  # check and gate
    assert action.count("${{ inputs.log-deploy-key }}") == 2
    if not WORKFLOW.exists():
        return
    workflow = WORKFLOW.read_text()
    assert workflow.count("${{ secrets.AGATHA_CI_NODE_KEY }}") == 1  # the Action's input
    assert workflow.count("${{ secrets.AGATHA_LOG_DEPLOY_KEY }}") == 1


@needs_workflow
def test_the_workflow_checks_out_the_head_and_runs_tools_of_the_base() -> None:
    workflow = WORKFLOW.read_text()
    assert re.search(r"^  pull_request:\n", workflow, re.MULTILINE)
    assert "pull_request_target" not in workflow
    assert re.search(r"^permissions:\n  contents: read\n", workflow, re.MULTILINE)
    assert workflow.count("persist-credentials: false") == 2
    assert "ref: ${{ github.event.pull_request.head.sha }}\n          fetch-depth: 0" in workflow
    base = "ref: ${{ github.event.pull_request.base.sha }}\n          path: .agatha-tools"
    assert base in workflow
    assert "uses: ./.agatha-tools/integrations/github-action" in workflow
    assert "bin-dir: .venv/bin" in workflow


def test_indexes_are_saved_even_when_the_gate_fails() -> None:
    action = (ACTION / "action.yml").read_text()
    assert "actions/cache@" not in action  # its post step saves only on success
    position = {
        "restore": action.index("id: indexes\n"),
        "gate": action.index("id: gate\n"),
        "save": action.rindex("actions/cache/save@"),
    }
    assert position["restore"] < position["gate"] < position["save"]
    save = action[action.rindex("- if:", 0, position["save"]) : position["save"]]
    assert save.startswith("- if: always() && ")
