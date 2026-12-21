"""README.md points only at files that exist and names only `agatha` commands that exist."""

import re
import shlex
from pathlib import Path

import pytest
from agatha_node.cli import build_parser

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
# Every `agatha ...` code span; the README names complete commands, except bare
# `agatha mcp` in prose about the server.
AGATHA = re.compile(r"`(agatha [^`]+)`")
# Markdown links `[text](target)`; images and inline code are not used for links here.
LINK = re.compile(r"\]\(([^)\s]+)\)")


def relative_links() -> list[str]:
    targets = (target.split("#")[0] for target in LINK.findall(README))
    return [t for t in targets if t and not re.match(r"^[a-z]+:", t)]


def test_readme_has_relative_links() -> None:
    assert len(relative_links()) > 10


@pytest.mark.parametrize("target", relative_links())
def test_every_relative_link_resolves(target: str) -> None:
    path = (ROOT / target).resolve()
    assert path.is_relative_to(ROOT), target
    assert path.exists(), f"README.md links to {target}, which does not exist"


def test_every_agatha_command_parses() -> None:
    spans = [" ".join(span.split()) for span in AGATHA.findall(README)]
    assert "agatha hooks install --tool claude-code" in spans
    for span in (span for span in spans if span != "agatha mcp"):
        try:
            build_parser().parse_args(shlex.split(span)[1:])
        except SystemExit:
            pytest.fail(f"`{span}` is not a valid command")


def test_readme_ends_with_the_dedication() -> None:
    assert README.rstrip().splitlines()[-1] == "Named after Agatha, our beloved pet, in her memory."
