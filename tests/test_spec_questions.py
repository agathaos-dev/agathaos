"""docs/spec-questions/ is frozen since phase 6 T10: new questions are Agatha decisions.

No question file is added after 0046, and a question that is not resolved names, in
its Status line, the Agatha decision where it is open.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS = ROOT / "docs" / "spec-questions"
LAST_FILED = 46
FILE_NAME = re.compile(r"^(\d{4})-[a-z0-9]+(-[a-z0-9]+)*\.md$")
DECISION_ID = re.compile(r"`sha256:[0-9a-f]{64}`")


def question_files() -> list[Path]:
    return sorted(path for path in QUESTIONS.glob("*.md") if path.name != "README.md")


def status(text: str) -> str:
    """The Status item: its first line and the indented lines that continue it."""
    match = re.search(r"^- Status: .*(?:\n  .*)*", text, re.MULTILINE)
    assert match, "no Status line"
    return match.group(0)


def test_no_question_is_filed_after_the_freeze() -> None:
    numbers = []
    for path in question_files():
        match = FILE_NAME.match(path.name)
        assert match, f"{path.name} is not named NNNN-title.md"
        numbers.append(int(match.group(1)))
    assert max(numbers) == LAST_FILED


def test_readme_says_new_questions_go_to_agatha() -> None:
    text = (QUESTIONS / "README.md").read_text(encoding="utf-8")
    assert "Frozen" in text
    assert "agatha_propose_decision" in text


@pytest.mark.parametrize("path", question_files(), ids=lambda path: path.name[:4])
def test_a_question_not_resolved_names_its_agatha_decision(path: Path) -> None:
    item = status(path.read_text(encoding="utf-8"))
    if item.startswith("- Status: Resolved"):
        return
    assert DECISION_ID.search(item), f"{path.name}: open only in a file"
