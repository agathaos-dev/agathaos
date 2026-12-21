"""The self-hosting guide and what left agathaOS with it (decision record 0180).

An organization's deployment lives in a repository of its own: the guide points
only at files that exist, names only `agatha` commands that exist, and nothing in
agathaOS names a particular organization's deployment but the decision records
(tests/test_export_public.py checks it, and the public export removes those too).
"""

import re
import shlex
from pathlib import Path

import pytest
from agatha_node.cli import build_parser

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "self-hosting" / "render.md"
# The documents that point at the guide or at the template; the public export
# has no docs/dogfood (docs/decisions/0193).
DOCUMENTS = [
    path
    for path in [
        GUIDE,
        ROOT / "README.md",
        ROOT / "docs" / "dogfood" / "hosted.md",
        ROOT / "docs" / "quickstart" / "new-organization.md",
    ]
    if path.exists()
]
LINK = re.compile(r"\]\(([^)\s]+)\)")
AGATHA = re.compile(r"`(?:agatha-render )?(agatha [^`]+)`")


def relative_links(path: Path) -> list[str]:
    targets = (t.split("#")[0] for t in LINK.findall(path.read_text(encoding="utf-8")))
    return [t for t in targets if t and not re.match(r"^[a-z]+:", t)]


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_every_relative_link_resolves(path: Path) -> None:
    links = relative_links(path)
    assert links
    for target in links:
        resolved = (path.parent / target).resolve()
        assert resolved.is_relative_to(ROOT), target
        assert resolved.exists(), f"{path.name} links to {target}, which does not exist"


def test_the_guide_and_the_template_are_linked() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "docs/self-hosting/render.md" in readme
    assert "deploy/render/render.yaml" in readme
    assert "../../deploy/render/render.yaml" in GUIDE.read_text(encoding="utf-8")


def test_every_agatha_command_of_the_guide_parses() -> None:
    spans = [" ".join(span.split()) for span in AGATHA.findall(GUIDE.read_text(encoding="utf-8"))]
    assert "agatha key register --node --encryption --no-open" in spans
    for span in spans:
        # Placeholders such as <project> or <key id> stand for one word.
        args = shlex.split(re.sub(r"<([\w -]+)>", lambda m: "X" + m[1].replace(" ", "_"), span))[1:]
        if args in (["org", "create"], ["project", "create"]):
            continue  # named in prose; the quickstart gives them in full
        try:
            build_parser().parse_args(args)
        except SystemExit:
            pytest.fail(f"`{span}` is not a valid command")
