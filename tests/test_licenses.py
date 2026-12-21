"""Per-directory licenses agree with LICENSES.md and the package manifests (decision 0017)."""

import hashlib
import json
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

EXPECTED = {
    "core": "AGPL-3.0-only",
    "node": "AGPL-3.0-only",
    "web": "AGPL-3.0-only",
    "server": "AGPL-3.0-only",
    "spec": "MIT",
    "scanner": "MIT",
    "integrations": "MIT",
}

LICENSE_SHA256 = {
    # https://www.gnu.org/licenses/agpl-3.0.txt, unmodified, downloaded 2026-10-21.
    "AGPL-3.0-only": "0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0",
    # SPDX MIT template with "Copyright (c) 2026 Luis Fuentes".
    "MIT": "1a8587839793488efea3fe4d3834f198afe76d481ef2bfc5959895dff29bfd4e",
}


def licenses_md_map() -> dict[str, str]:
    text = (ROOT / "LICENSES.md").read_text(encoding="utf-8")
    return dict(re.findall(r"^\| `([a-z]+)/` \| ([A-Za-z0-9.-]+) \|$", text, re.MULTILINE))


def toml(path: str) -> dict[str, object]:
    with (ROOT / path).open("rb") as f:
        return tomllib.load(f)


def manifest_licenses() -> dict[str, object]:
    def table(data: dict[str, object], key: str) -> dict[str, object]:
        value = data[key]
        assert isinstance(value, dict)
        return value

    package_json = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    return {
        "core": table(toml("core/pyproject.toml"), "project")["license"],
        "node": table(toml("node/pyproject.toml"), "project")["license"],
        "web": package_json["license"],
        "scanner": table(toml("scanner/Cargo.toml"), "package")["license"],
    }


def test_licenses_md_lists_exactly_the_licensed_directories() -> None:
    assert licenses_md_map() == EXPECTED


@pytest.mark.parametrize(("directory", "spdx"), sorted(EXPECTED.items()))
def test_license_file_has_the_expected_text(directory: str, spdx: str) -> None:
    digest = hashlib.sha256((ROOT / directory / "LICENSE").read_bytes()).hexdigest()
    assert digest == LICENSE_SHA256[spdx]


@pytest.mark.parametrize(("directory", "spdx"), sorted(manifest_licenses().items()))
def test_manifest_license_matches_the_map(directory: str, spdx: object) -> None:
    assert spdx == EXPECTED[directory]


@pytest.mark.parametrize("directory", ["core", "node"])
def test_python_distributions_ship_their_license_file(directory: str) -> None:
    project = toml(f"{directory}/pyproject.toml")["project"]
    assert isinstance(project, dict)
    assert project["license-files"] == ["LICENSE"]


def test_root_license_is_mit_for_files_outside_the_component_directories() -> None:
    # LICENSES.md: root files, docs/, tests/ and .github/ are MIT; GitHub reads the root LICENSE.
    digest = hashlib.sha256((ROOT / "LICENSE").read_bytes()).hexdigest()
    assert digest == LICENSE_SHA256["MIT"]
