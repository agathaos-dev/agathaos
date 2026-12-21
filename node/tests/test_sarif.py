"""SARIF ingestion: analysis evidence and `threshold` (phase 5 acceptance criterion 4).

`agatha ingest sarif` runs `agatha-scan sarif` on a recorded Semgrep 1.182.1
log (scanner/tests/fixtures/sarif), emits one `evidence.recorded` of kind
`analysis` as this node's system actor and keeps the raw SARIF in separable
content. No test runs Semgrep. The scanner is a stand-in that prints the golden
payload a scanner test pins to the real binary's output; one test runs the real
binary when it is built.
"""

import gzip
import hashlib
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from agatha_core import rules
from agatha_core.encoding import b64url_decode
from agatha_core.validate import Status
from agatha_node.cli import main
from agatha_node.content import Content
from agatha_node.ingest import SARIF_CONTENT_KIND, trim_sarif, unpack_sarif
from agatha_node.team import TeamNode
from nodekit import Fleet, found_team

ROOT = Path(__file__).resolve().parents[2]
SEMGREP = ROOT / "scanner/tests/fixtures/sarif/semgrep"
GOLDEN = ROOT / "scanner/tests/golden/sarif-semgrep.json"
REPO = "github.com/acme/api"
HEAD = "cc288e909ef19673e9945a2b56233a4ff353cd42"  # the fixture's head commit
RUN = 9100
BUILT = ROOT / "scanner/target/debug/agatha-scan"


@pytest.fixture
def fleet(tmp_path: Path) -> Fleet:
    return found_team(tmp_path, encryption=True)


@pytest.fixture
def scanner(tmp_path: Path) -> Path:
    """A stand-in `agatha-scan`: checks its arguments, prints the golden payload."""
    path = tmp_path / "bin" / "agatha-scan"
    path.parent.mkdir()
    path.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "args = sys.argv[1:]\n"
        f"log = {str(tmp_path / 'scanner-args.json')!r}\n"
        "open(log, 'w').write(json.dumps(args))\n"
        "if args[0] != 'sarif' or '--in' not in args:\n"
        "    sys.exit('agatha-scan: error: unexpected arguments')\n"
        "if open(args[args.index('--in') + 1], 'rb').read(1) != b'{':\n"
        "    sys.exit('agatha-scan: error: the SARIF file is not JSON')\n"
        "print('agatha-scan: note: a note for the person', file=sys.stderr)\n"
        f"sys.stdout.buffer.write(open({str(GOLDEN)!r}, 'rb').read())\n"
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def ingest(
    capsys: pytest.CaptureFixture[str],
    fleet: Fleet,
    scanner: Path,
    *extra: str,
    node: str = "n_luis_mac",
) -> tuple[int, str]:
    argv = [
        "--home",
        str(fleet.homes[node].root),
        "ingest",
        "sarif",
        "--file",
        str(SEMGREP / "head.sarif"),
        "--repo",
        REPO,
        "--commit",
        HEAD,
        "--scanner",
        str(scanner),
        *extra,
    ]
    code = main(argv)
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def analyses(node: TeamNode) -> list[dict[str, Any]]:
    return [
        e
        for e in node.store.valid_events()
        if e["type"] == "evidence.recorded" and e["data"]["kind"] == "analysis"
    ]


def test_the_semgrep_fixture_becomes_analysis_evidence_once(
    fleet: Fleet, scanner: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    raw = (SEMGREP / "head.sarif").read_bytes()
    code, output = ingest(
        capsys, fleet, scanner, "--run", str(RUN), "--baseline", str(SEMGREP / "base.sarif")
    )
    assert code == 0, output
    assert "emitted 1 analysis" in output
    assert "agatha-scan: note: a note for the person" in output
    assert "raw SARIF recorded in separable content" in output
    args = json.loads((tmp_path / "scanner-args.json").read_text())
    assert args == [
        "sarif",
        "--in",
        str(SEMGREP / "head.sarif"),
        "--repo",
        REPO,
        "--commit",
        HEAD,
        "--baseline",
        str(SEMGREP / "base.sarif"),
    ]

    with fleet.node("n_luis_mac") as node:
        [event] = analyses(node)
        count = len(node.store)
        doc = node.state().doc
    golden = json.loads(GOLDEN.read_text())
    assert event["actor"] == {"kind": "system", "node": "n_luis_mac", "source": "sarif"}
    data = event["data"]
    assert data == {
        **golden,
        "refs": [{"kind": "ci", "provider": "github-actions", "run": RUN}, *golden["refs"]],
        "ref": f"{HEAD}/sha256:{hashlib.sha256(raw).hexdigest()}",
    }
    assert data["counts"] == {"error": 1, "warning": 1, "note": 2, "none": 0}
    assert data["new"] == 2 and data["source"] == "semgrep"
    # The raw SARIF (messages, code snippets) is not in the event.
    text = json.dumps(event)
    assert "return eval(expression)" not in text and "arbitrary code" not in text
    assert set(event["content"]) == {"hash", "cipher", "key_scope"}
    evidence = doc["evidence"][event["id"]]
    assert evidence["counts"] == data["counts"] and evidence["new"] == 2
    assert {"kind": "commit", "repo": REPO, "sha": HEAD} in evidence["anchors"]

    # Twice: nothing new, no second blob.
    code, output = ingest(capsys, fleet, scanner, "--run", str(RUN))
    assert code == 0 and "emitted nothing new; 1 already in the log" in output
    with fleet.node("n_luis_mac") as node:
        assert len(node.store) == count
        assert sum(r["blobs"] for r in Content(node, node.state().doc).status()) == 1


def test_the_raw_sarif_is_readable_by_readers_of_its_scope(
    fleet: Fleet, scanner: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, output = ingest(capsys, fleet, scanner, "--task", fleet.task[:12])
    assert code == 0, output
    with fleet.node("n_luis_mac") as node:
        [event] = analyses(node)
        doc = node.state().doc
        opened = Content(node, doc).open(event["content"])
        assert [r["scope"] for r in Content(node, doc).records(event["content"]["key_scope"])]
        node.sync()
    # The task's initiative is the scope; the evidence counts for the task.
    assert event["data"]["task"] == fleet.task
    assert event["id"] in doc["tasks"][fleet.task]["evidence"]
    assert opened["state"] == "available"
    plain = opened["plaintext"]
    assert plain["kind"] == SARIF_CONTENT_KIND
    assert plain["media_type"] == "application/sarif+json"
    assert gzip.decompress(b64url_decode(plain["data"])) == (SEMGREP / "head.sarif").read_bytes()
    assert unpack_sarif(plain) == (SEMGREP / "head.sarif").read_bytes()

    with fleet.node("n_ana_mac") as other:
        other.sync()
        other_doc = other.state().doc
        content = Content(other, other_doc)
        keys = {r["scope"] for r in content.records(event["content"]["key_scope"])}
        assert keys == {fleet.initiative}
        assert (
            unpack_sarif(content.open(event["content"])["plaintext"])
            == (SEMGREP / "head.sarif").read_bytes()
        )


def test_without_a_task_the_raw_sarif_uses_the_team_scope(
    fleet: Fleet, scanner: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ingest(capsys, fleet, scanner)[0] == 0
    with fleet.node("n_luis_mac") as node:
        [event] = analyses(node)
        content = Content(node, node.state().doc)
        scopes = {r["scope"] for r in content.records(event["content"]["key_scope"])}
    assert scopes == {"team"}
    assert "task" not in event["data"]


def test_without_an_encryption_key_the_evidence_is_recorded_without_content(
    tmp_path: Path, scanner: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fleet = found_team(tmp_path)  # node keys only
    code, output = ingest(capsys, fleet, scanner)
    assert code == 0, output
    assert "emitted 1 analysis" in output
    assert "raw SARIF not recorded: this node has no registered encryption key" in output
    with fleet.node("n_luis_mac") as node:
        [event] = analyses(node)
    assert "content" not in event


def test_a_raw_sarif_over_the_content_limit_is_not_recorded(
    fleet: Fleet, scanner: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    big = tmp_path / "big.sarif"
    noise = hashlib.sha256(b"seed").hexdigest()
    results = [
        {"message": {"text": hashlib.sha256(f"{noise}{i}".encode()).hexdigest()}}
        for i in range(2000)
    ]
    big.write_text(json.dumps({"version": "2.1.0", "runs": [{"results": results}]}))
    argv = ["--file", str(big)]
    code, output = ingest(capsys, fleet, scanner, *argv)
    assert code == 0, output
    assert "raw SARIF not recorded: content over 32768 bytes, even trimmed" in output
    with fleet.node("n_luis_mac") as node:
        [event] = analyses(node)
    assert "content" not in event


def bloated(tmp_path: Path, unused: int = 400) -> Path:
    """The fixture's head log with many rules no result uses, each with long help texts,
    the used ones in the middle, and results that name their rule by `ruleIndex`."""
    log = json.loads((SEMGREP / "head.sarif").read_text())
    run = log["runs"][0]
    driver = run["tool"]["driver"]

    def noise(*seed: object) -> str:
        return " ".join(hashlib.sha256(f"{seed}{k}".encode()).hexdigest() for k in range(8))

    extra = [
        {
            "id": f"registry.rule-{i}",
            "name": f"registry.rule-{i}",
            "defaultConfiguration": {"level": "note"},
            "shortDescription": {"text": f"Semgrep Finding: registry.rule-{i}"},
            "fullDescription": {"text": noise(i, "full")},
            "help": {"text": noise(i, "help"), "markdown": noise(i, "markdown")},
        }
        for i in range(unused)
    ]
    driver["rules"] = extra[: unused // 2] + driver["rules"] + extra[unused // 2 :]
    index = {r["id"]: i for i, r in enumerate(driver["rules"])}
    for result in run["results"]:
        result["ruleIndex"] = index[result["ruleId"]]
    path = tmp_path / "bloated.sarif"
    path.write_text(json.dumps(log, indent=2))
    return path


def test_a_trimmed_sarif_keeps_runs_results_and_the_rules_they_use(tmp_path: Path) -> None:
    # Spec question 0023, item 1, option (c) (decision 0105).
    raw = bloated(tmp_path).read_bytes()
    assert len(gzip.compress(raw)) > 32 * 1024
    trimmed = trim_sarif(raw)
    assert trimmed is not None and len(gzip.compress(trimmed)) < 4 * 1024
    log = json.loads(trimmed)
    head = json.loads((SEMGREP / "head.sarif").read_text())
    assert log["version"] == "2.1.0" and log["$schema"] == head["$schema"]
    [run] = log["runs"]
    rules = run["tool"]["driver"]["rules"]
    help_texts = ("help", "fullDescription")
    original = head["runs"][0]["tool"]["driver"]["rules"]
    assert rules == [{k: v for k, v in r.items() if k not in help_texts} for r in original]
    for result in run["results"]:
        assert rules[result["ruleIndex"]]["id"] == result["ruleId"]
    kept = [{k: v for k, v in r.items() if k != "ruleIndex"} for r in run["results"]]
    assert kept == head["runs"][0]["results"]
    assert run["invocations"] == [{"executionSuccessful": True}]
    assert trim_sarif(b"not json") is None
    assert trim_sarif(b'{"version": "2.1.0", "runs": [{"results": []}]}') is None  # no tool


def test_a_raw_sarif_over_the_content_limit_is_recorded_trimmed(
    fleet: Fleet, scanner: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = bloated(tmp_path)
    code, output = ingest(capsys, fleet, scanner, "--file", str(path))
    assert code == 0, output
    assert "trimmed SARIF (the raw one does not fit) recorded in separable content" in output
    raw = path.read_bytes()
    with fleet.node("n_luis_mac") as node:
        [event] = analyses(node)
        opened = Content(node, node.state().doc).open(event["content"])
    # The ref names the raw log; the content holds the trimmed one.
    assert event["data"]["ref"] == f"{HEAD}/sha256:{hashlib.sha256(raw).hexdigest()}"
    assert unpack_sarif(opened["plaintext"]) == trim_sarif(raw)


@pytest.mark.skipif(
    not (os.environ.get("AGATHA_SCAN") or BUILT.exists()),
    reason="needs agatha-scan: build scanner/ or set AGATHA_SCAN",
)
def test_the_scanner_reads_the_same_payload_from_a_trimmed_sarif(tmp_path: Path) -> None:
    real = os.environ.get("AGATHA_SCAN") or str(BUILT)
    raw = bloated(tmp_path)
    trimmed = tmp_path / "trimmed.sarif"
    trimmed.write_bytes(trim_sarif(raw.read_bytes()) or b"")
    payloads = []
    for path in (raw, trimmed):
        argv = [real, "sarif", "--in", str(path), "--repo", REPO, "--commit", HEAD]
        argv += ["--baseline", str(SEMGREP / "base.sarif")]
        payloads.append(subprocess.run(argv, check=True, capture_output=True).stdout)
    assert payloads[0] == payloads[1]
    assert json.loads(payloads[0])["counts"] == {"error": 1, "warning": 1, "note": 2, "none": 0}


def test_without_a_task_the_raw_sarif_takes_the_initiative_of_the_commits_pr(
    fleet: Fleet, scanner: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Spec question 0023, item 6: the State lists each PR's commits (decision 0105).
    pr = {"kind": "pr", "repo": REPO, "number": 12}
    with fleet.node("n_luis_mac") as node:
        _, result = node.emitter.emit(
            "delivery.observed",
            node.emitter.system_actor("github"),
            {
                "kind": "pr_opened",
                "repo": REPO,
                "ref": 12,
                "task": fleet.task,
                "anchors": [pr, {"kind": "commit", "repo": REPO, "sha": HEAD}],
            },
        )
        assert result.status is Status.VALID
        assert node.state().doc["prs"][f"pr:{REPO}#12"]["commits"] == [{"repo": REPO, "sha": HEAD}]
    code, output = ingest(capsys, fleet, scanner)
    assert code == 0, output
    assert "(the initiative of the commit's PR)" in output
    with fleet.node("n_luis_mac") as node:
        [event] = analyses(node)
        content = Content(node, node.state().doc)
        scopes = {r["scope"] for r in content.records(event["content"]["key_scope"])}
    assert scopes == {fleet.initiative}
    assert "task" not in event["data"]


def test_scanner_failures_and_a_missing_scanner_are_reported(
    fleet: Fleet,
    scanner: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    garbage = tmp_path / "garbage.sarif"
    garbage.write_text("not json")
    code, output = ingest(capsys, fleet, scanner, "--file", str(garbage))
    assert code == 1
    assert "the SARIF file is not JSON" in output

    monkeypatch.delenv("AGATHA_SCAN", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    home = str(fleet.homes["n_luis_mac"].root)
    argv = ["ingest", "sarif", "--file", str(SEMGREP / "head.sarif"), "--repo", REPO]
    code = main(["--home", home, *argv, "--commit", HEAD])
    output = capsys.readouterr().err
    assert code == 2 and "agatha-scan not found" in output

    # $AGATHA_SCAN names the scanner when --scanner is not given.
    monkeypatch.setenv("AGATHA_SCAN", str(scanner))
    assert main(["--home", home, *argv, "--commit", HEAD]) == 0
    with fleet.node("n_luis_mac") as node:
        assert len(analyses(node)) == 1


def threshold_gate(fleet: Fleet, node: TeamNode, *conditions: tuple[str, str, int]) -> str:
    """A `close` gate whose rules are `threshold` rules on semgrep, defined by p_luis."""
    versions = []
    for metric, op, value in conditions:
        rule = {
            "kind": "threshold",
            "source": "semgrep",
            "metric": metric,
            "op": op,
            "value": value,
        }
        defined = fleet.team.submit(node.store, "rule.defined", {"rule": rule, "scope": "team"})
        versions.append(defined["id"])
    gate = fleet.team.submit(
        node.store, "gate.configured", {"point": "close", "rules": versions, "strict": False}
    )
    return str(gate["id"])


def test_threshold_evaluates_the_semgrep_evidence_pass_and_fail(
    fleet: Fleet, scanner: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Acceptance criterion 4: SARIF becomes `analysis` evidence; `threshold` evaluates it."""
    with fleet.node("n_luis_mac") as node:
        fleet.team.grant(node.store, "p_luis", "admin")
        strict = threshold_gate(fleet, node, ("error", "<=", 0), ("new", "==", 0))
        lenient = threshold_gate(
            fleet, node, ("error", "<=", 1), ("note", "==", 2), ("new", "<", 3)
        )
        before = rules.evaluate(node.state().doc, strict, fleet.task)
    assert before["result"] == "failed"
    assert {v["reason"] for v in before["violations"]} == {"missing"}

    # The task's PR, whose commits include the analyzed one: evidence rules hold on it.
    pr = {"kind": "pr", "repo": REPO, "number": 12}
    with fleet.node("n_luis_mac") as node:
        _, result = node.emitter.emit(
            "delivery.observed",
            node.emitter.system_actor("github"),
            {
                "kind": "pr_opened",
                "repo": REPO,
                "ref": 12,
                "task": fleet.task,
                "anchors": [pr, {"kind": "commit", "repo": REPO, "sha": HEAD}],
            },
        )
        assert result.status is Status.VALID
    code, output = ingest(capsys, fleet, scanner, "--task", fleet.task, "--run", str(RUN))
    assert code == 0, output
    with fleet.node("n_luis_mac") as node:
        doc = with_pr = node.state().doc
        [event] = analyses(node)

    failed = rules.evaluate(doc, strict, fleet.task)
    assert failed["result"] == "failed"
    anchors = doc["evidence"][event["id"]]["anchors"]
    assert {(v["reason"], v["found"], v["evidence"]) for v in failed["violations"]} == {
        ("threshold", 1, event["id"]),
        ("threshold", 2, event["id"]),
    }
    assert all(v["anchors"] == anchors for v in failed["violations"])
    assert {
        "kind": "file",
        "repo": REPO,
        "path": "app/handlers.py",
        "commit": HEAD,
        "line": 16,
    } in (anchors)
    assert rules.evaluate(doc, lenient, fleet.task) == {
        "rule_versions": sorted(doc["gates"][lenient]["rules"]),
        "evidence": [event["id"]],  # the analysis its threshold rules read
        "result": "passed",
        "violations": [],
    }
    assert rules.evaluate(with_pr, strict, pr)["result"] == "failed"
    assert rules.evaluate(with_pr, lenient, pr)["result"] == "passed"


@pytest.mark.skipif(
    not (os.environ.get("AGATHA_SCAN") or BUILT.exists()),
    reason="needs agatha-scan: build scanner/ or set AGATHA_SCAN",
)
def test_the_real_scanner_gives_the_golden_payload(
    fleet: Fleet, capsys: pytest.CaptureFixture[str]
) -> None:
    real = Path(os.environ.get("AGATHA_SCAN") or BUILT)
    code, output = ingest(capsys, fleet, real, "--baseline", str(SEMGREP / "base.sarif"))
    assert code == 0, output
    with fleet.node("n_luis_mac") as node:
        [event] = analyses(node)
    data = {k: v for k, v in event["data"].items() if k != "ref"}
    assert data == json.loads(GOLDEN.read_text())
