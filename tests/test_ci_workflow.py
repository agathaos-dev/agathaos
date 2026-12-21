"""What CI installs and runs.

The pnpm that CI installs is the one web/package.json pins (docs/decisions/0050).
The scanner job installs the pinned SCIP indexers before its tests and runs the
tests that need them (docs/decisions/0075).
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CI = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
PACKAGE_MANAGER = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))[
    "packageManager"
]
INSTALL = re.compile(r"npm install -g pnpm@(\S+)")


def job(name: str) -> str:
    """The text of one top-level job of ci.yml."""
    match = re.search(rf"^  {name}:\n(.*?)(?=^  \S|\Z)", CI, re.MULTILINE | re.DOTALL)
    assert match, f"no job {name} in ci.yml"
    return match.group(1)


def test_web_installs_the_pnpm_that_package_json_pins() -> None:
    assert PACKAGE_MANAGER.startswith("pnpm@")
    versions = INSTALL.findall(job("web"))
    assert versions == [PACKAGE_MANAGER.removeprefix("pnpm@")]


def test_pnpm_is_installed_with_npm_after_setup_node_and_before_it_is_used() -> None:
    web = job("web")
    position = {
        "node": web.index("actions/setup-node@"),
        "install": web.index("npm install -g pnpm@"),
        "pnpm": web.index("pnpm install --frozen-lockfile"),
    }
    assert position["node"] < position["install"] < position["pnpm"]


def test_no_action_installs_pnpm() -> None:
    assert "pnpm/action-setup" not in CI


def test_pnpm_store_is_cached_by_the_lockfile() -> None:
    web = job("web")
    assert "actions/cache@" in web
    assert "hashFiles('web/pnpm-lock.yaml')" in web
    # setup-node's own `cache: pnpm` runs before pnpm exists; it would fail the job.
    assert not re.search(r"^\s+cache: pnpm$", web, re.MULTILINE)


def test_every_action_is_pinned_by_commit_sha() -> None:
    uses = re.findall(r"^\s+- uses: (\S+)", CI, re.MULTILINE)
    assert uses
    for reference in uses:
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", reference), reference


def test_web_install_keeps_the_frozen_lockfile() -> None:
    assert "pnpm install --frozen-lockfile" in job("web")


def test_scanner_installs_the_pinned_indexers_before_its_tests() -> None:
    scanner = job("scanner")
    position = {
        "node": scanner.index("actions/setup-node@"),
        "python": scanner.index("actions/setup-python@"),
        "cache": scanner.index("actions/cache@"),
        "install": scanner.index("cargo run --locked -- indexers install"),
        "test": scanner.index("cargo test --locked"),
    }
    assert max(position["node"], position["python"], position["cache"]) < position["install"]
    assert position["install"] < position["test"]
    assert "hashFiles('scanner/indexers.lock')" in scanner


def test_scanner_runs_the_tests_that_need_the_indexers() -> None:
    # Without --include-ignored the determinism test (phase 5 criterion 2) would not run.
    assert "cargo test --locked -- --include-ignored" in job("scanner")


def test_scanner_job_runs_the_node_gate_test_with_the_real_scanner() -> None:
    # Phase 5 criterion 3 with agatha-scan and the indexers (decision 0086); it must
    # fail there, not skip, when the scanner or the indexers are missing.
    scanner = job("scanner")
    position = {
        "install": scanner.index("cargo run --locked -- indexers install"),
        "build": scanner.index("cargo test --locked"),
        "uv": scanner.index("astral-sh/setup-uv@"),
        "sync": scanner.index("uv sync --locked"),
        "test": scanner.index("uv run pytest node/tests/test_gate_scanner.py"),
    }
    assert position["install"] < position["build"] < position["test"]
    assert position["uv"] < position["sync"] < position["test"]
    assert "AGATHA_SCAN: ${{ github.workspace }}/scanner/target/debug/agatha-scan" in scanner
    assert 'AGATHA_SCAN_REQUIRED: "1"' in scanner


def test_scanner_job_runs_the_sarif_tests_with_the_real_scanner() -> None:
    # The golden payload, and the same payload from a trimmed SARIF (decision 0105).
    assert "node/tests/test_gate_scanner.py node/tests/test_sarif.py" in job("scanner")


def test_the_server_image_installs_the_pnpm_that_package_json_pins() -> None:
    dockerfile = (ROOT / "server" / "Dockerfile").read_text(encoding="utf-8")
    assert re.findall(r"pnpm@([0-9.]+)", dockerfile) == [PACKAGE_MANAGER.removeprefix("pnpm@")]


def test_the_server_image_is_built_and_smoke_tested() -> None:
    server = job("server-image")
    assert "docker build --file server/Dockerfile" in server
    assert 'AGATHA_DOCKER: "1"' in server and "pytest -m docker server/tests" in server


def test_python_tests_require_postgres() -> None:
    python = job("python")
    assert "image: postgres:" in python and 'AGATHA_POSTGRES_REQUIRED: "1"' in python
