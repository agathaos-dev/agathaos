"""docs/DECISIONS.md indexes decisions 0001-0025; every later decision is only a record file.

Parallel pull requests each add a record file under docs/decisions/. They must not
append a row to a shared table, because every rebase would conflict there.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DECISIONS = ROOT / "docs" / "decisions"
SECTIONS = ["## Context", "## Decision", "## Alternatives considered", "## Consequences"]
LAST_LISTED = 25
FILE_NAME = re.compile(r"^(\d{4})-[a-z0-9]+(-[a-z0-9]+)*\.md$")


def listed_numbers() -> list[str]:
    text = (ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
    return re.findall(r"^\| (\d{4}) \|", text, re.MULTILINE)


def record_files() -> list[Path]:
    return sorted(path for path in DECISIONS.glob("*.md") if path.name != "0000-template.md")


def records() -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    for path in record_files():
        match = FILE_NAME.match(path.name)
        assert match, f"{path.name} is not named NNNN-title.md"
        found.setdefault(match.group(1), []).append(path)
    return found


def test_table_lists_exactly_0001_to_0025_once_each() -> None:
    assert listed_numbers() == [f"{number:04d}" for number in range(1, LAST_LISTED + 1)]


def test_no_record_number_above_0025_in_the_table() -> None:
    assert [number for number in listed_numbers() if int(number) > LAST_LISTED] == []


@pytest.mark.parametrize("number", [f"{number:04d}" for number in range(1, LAST_LISTED + 1)])
def test_every_listed_row_has_exactly_one_record(number: str) -> None:
    assert len(records().get(number, [])) == 1


def test_record_files_have_unique_four_digit_numbers() -> None:
    duplicated = {number: paths for number, paths in records().items() if len(paths) > 1}
    assert duplicated == {}


def test_index_points_to_the_records_folder() -> None:
    text = (ROOT / "docs" / "DECISIONS.md").read_text(encoding="utf-8")
    assert "docs/decisions/" in text
    assert "ls docs/decisions" in text


@pytest.mark.parametrize("path", record_files(), ids=lambda path: path.name)
def test_record_has_title_status_and_sections(path: Path) -> None:
    number = path.name[:4]
    text = path.read_text(encoding="utf-8")
    assert text.startswith(f"# {number}. ")
    assert re.search(r"^- Status: (Accepted|Proposed|Superseded by \d{4})$", text, re.MULTILINE)
    positions = [text.find(section) for section in SECTIONS]
    assert -1 not in positions, f"{number} is missing a section"
    assert positions == sorted(positions), f"{number} has sections out of order"


def test_template_exists() -> None:
    assert (DECISIONS / "0000-template.md").is_file()
