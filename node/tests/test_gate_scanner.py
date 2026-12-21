"""Phase 5 acceptance criterion 3 with the real `agatha-scan` and its SCIP indexers.

The Python fixture of the scanner (scanner/tests/fixtures/python) is committed
twice: the clean shop as base, and the `must_not_depend` overlay (payments
imports inventory) as head. A developer node forges a `passed` evaluation of
the PR; the CI node re-runs it with the real scanner, the result differs, the
evaluation is disputed and a signal goes to the deciders; the CI's next
evaluation closes the dispute.

Runs where the indexers are installed (`agatha-scan indexers install`, the CI
scanner job): it needs `$AGATHA_SCAN_CACHE`, and `$AGATHA_SCAN` or a built
scanner/target/debug/agatha-scan; elsewhere it is skipped. No network.
"""

import json
import os
import shutil
from pathlib import Path

import pytest
from nodekit import Fleet, found_team, git
from test_gates import KEY, NODES, PR, REPO, evaluations, forge, governance, run, sync

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "scanner/tests/fixtures/python"
BUILT = ROOT / "scanner/target/debug/agatha-scan"
SCANNER = os.environ.get("AGATHA_SCAN") or (str(BUILT) if BUILT.exists() else None)

MISSING = SCANNER is None or not os.environ.get("AGATHA_SCAN_CACHE")
# The CI scanner job sets AGATHA_SCAN_REQUIRED: there the test must run, not skip.
pytestmark = pytest.mark.skipif(
    MISSING and not os.environ.get("AGATHA_SCAN_REQUIRED"),
    reason="needs agatha-scan and its installed indexers ($AGATHA_SCAN_CACHE)",
)

RULE = {"kind": "must_not_depend", "from": "shop/payments/**", "to": "shop/inventory/**"}
FROM, TO = "shop/payments/charge.py", "shop/inventory/stock.py"


def shop(tmp_path: Path) -> tuple[Path, str, str]:
    path = tmp_path / "shop"
    shutil.copytree(FIXTURE / "repo", path)
    git(path, "init", "-q", "--initial-branch=main")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "clean shop")
    base = git(path, "rev-parse", "HEAD")
    shutil.copytree(FIXTURE / "violations/must_not_depend", path, dirs_exist_ok=True)
    git(path, "commit", "-q", "-am", "payments reserves stock")
    return path, base, git(path, "rev-parse", "HEAD")


def test_criterion_3_with_the_real_scanner(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert not MISSING and SCANNER is not None, "agatha-scan or $AGATHA_SCAN_CACHE missing"
    fleet: Fleet = found_team(tmp_path, NODES)
    path, base, head = shop(tmp_path)
    _, gate = governance(fleet, rule=RULE, evaluators=["k_ci"])
    where = ("--pr", str(PR), "--repo", REPO, "--path", str(path), "--scanner", SCANNER)
    argv = ("gate", "eval", "--gate", gate, *where, "--base", base, "--head", head)

    status, out, err = run(capsys, fleet, "n_ana_mac", *argv, "--dry-run", "--json")
    assert status == 1, err
    truth = json.loads(out)["data"]
    assert truth["result"] == "failed"
    [violation] = truth["violations"]
    assert (violation["kind"], violation["from"], violation["to"]) == ("must_not_depend", FROM, TO)
    assert violation["anchors"][0] == {
        "kind": "file", "repo": REPO, "path": FROM, "commit": head, "line": 4,
    }  # fmt: skip
    forged = forge(fleet, "n_ana_mac", truth, result="passed", violations=[])
    sync(fleet, "n_ci")

    status, out, err = run(
        capsys, fleet, "n_ci", "gate", "reverify", "--evaluation", forged["id"],
        "--path", str(path), "--base", base, "--scanner", SCANNER,
    )  # fmt: skip
    assert status == 1, err
    assert "same inputs, another result: disputed" in out
    with fleet.node("n_ci") as node:
        _, again = evaluations(node)
        doc = node.state().doc
    assert {k: again["data"][k] for k in truth} == truth  # the same bytes as Ana's run
    assert doc["gate_results"][gate][KEY]["result"] == "disputed"
    [dispute] = [c for c in doc["conflicts"] if c["kind"] == "gate_disputed"]
    [signal] = dispute["signals"]
    assert doc["signals"][signal]["evaluations"] == sorted([forged["id"], again["id"]])

    status, out, err = run(capsys, fleet, "n_ci", *argv)
    assert status == 1, err
    with fleet.node("n_ci") as node:
        *_, closing = evaluations(node)
        doc = node.state().doc
    [dispute] = [c for c in doc["conflicts"] if c["kind"] == "gate_disputed"]
    assert dispute["resolved_by"] == closing["id"]
    assert doc["gate_results"][gate][KEY] == {"result": "failed", "evaluation": closing["id"]}
    assert git(path, "worktree", "list", "--porcelain").count("worktree ") == 1


# A workspace in the layout of agathaOS: each package under <member>/src, installed
# editable in the checkout's own virtualenv (what `uv sync` does). The setup makes
# that virtualenv offline: a venv and a .pth file listing both members' src.
WORKSPACE_SETUP = (
    "python3 -m venv .venv && .venv/bin/python -c "
    "\"import os, site; open(os.path.join(site.getsitepackages()[0], 'ws.pth'), 'w')"
    ".write(os.path.abspath('lower/src') + '\\n' + os.path.abspath('upper/src') + '\\n')\""
)
LOWER = {"kind": "must_not_depend", "from": "lower/**", "to": "upper/**"}


def workspace(tmp_path: Path) -> tuple[Path, str, str]:
    path = tmp_path / "workspace"
    for member, package in (("lower", "low"), ("upper", "up")):
        source = path / member / "src" / package
        source.mkdir(parents=True)
        (source / "__init__.py").write_text("")
    (path / "upper" / "src" / "up" / "web.py").write_text("def serve() -> None:\n    pass\n")
    (path / "lower" / "src" / "low" / "core.py").write_text("VALUE = 1\n")
    (path / ".gitignore").write_text(".venv/\n")
    git(path, "init", "-q", "--initial-branch=main")
    git(path, "add", "-A")
    git(path, "commit", "-q", "-m", "two members")
    base = git(path, "rev-parse", "HEAD")
    (path / "lower" / "src" / "low" / "core.py").write_text(
        "from up.web import serve\n\nVALUE = 1\nHANDLER = serve\n"
    )
    git(path, "commit", "-q", "-am", "lower imports upper")
    return path, base, git(path, "rev-parse", "HEAD")


def test_workspace_packages_resolve_with_the_checkouts_own_environment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without --bin-dir, `up` resolves with the python3 on PATH, which does not
    # have this checkout's members: the import is not a dependency of the files
    # and the gate passes. With the checkout's venv first on PATH it fails.
    assert not MISSING and SCANNER is not None, "agatha-scan or $AGATHA_SCAN_CACHE missing"
    fleet: Fleet = found_team(tmp_path, NODES)
    path, base, head = workspace(tmp_path)
    _, gate = governance(fleet, rule=LOWER)
    argv = (
        "gate", "eval", "--gate", gate, "--pr", str(PR), "--repo", REPO, "--path", str(path),
        "--base", base, "--head", head, "--scanner", SCANNER, "--dry-run", "--json",
    )  # fmt: skip

    status, out, err = run(capsys, fleet, "n_ci", *argv)
    assert status == 0, err
    assert json.loads(out)["data"]["violations"] == []

    status, out, err = run(
        capsys, fleet, "n_ci", *argv, "--setup", WORKSPACE_SETUP, "--bin-dir", ".venv/bin"
    )
    assert status == 1, err
    [violation] = json.loads(out)["data"]["violations"]
    assert (violation["from"], violation["to"]) == ("lower/src/low/core.py", "upper/src/up/web.py")
