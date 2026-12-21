"""The quickstart guides name only `agatha` commands and flags that exist.

Every `agatha ...` command in a fenced shell block of docs/quickstart/*.md is
parsed with the CLI's own parser, so a renamed subcommand or flag fails here
instead of in a newcomer's terminal. Placeholders such as `<token>` parse as
plain values.
"""

import argparse
import re
import shlex
import subprocess
from pathlib import Path
from typing import Any

import pytest
from agatha_node.api import create_app
from agatha_node.cli import build_parser, main
from agatha_node.config import Home
from agatha_node.team import TeamNode, fresh_state
from fastapi.testclient import TestClient
from nodekit import Page, Person, bare_remote

ROOT = Path(__file__).resolve().parent.parent
GUIDES = sorted((ROOT / "docs" / "quickstart").glob("*.md"))
FENCE = re.compile(r"^```(?:bash|sh)\n(.*?)^```", re.MULTILINE | re.DOTALL)
INLINE = re.compile(r"(?<!`)`(agatha [^`]+)`(?!`)")
AGATHA = re.compile(r"^(?:agatha|~/\.agatha/runtime/\.venv/bin/agatha)$")
# Planning files a newcomer must not be sent to: the future of the work lives in Agatha.
NOT_FOR_NEWCOMERS = ["docs/PHASES.md", "docs/spec-questions", "docs/handoff.md"]


def commands(text: str) -> list[list[str]]:
    """Each `agatha` invocation in the guide's shell blocks, as argv after `agatha`."""
    found = []
    for block in FENCE.findall(text):
        for line in block.splitlines():
            for part in re.split(r"&&|\|", line):
                words = shlex.split(part.strip())
                if words and AGATHA.match(words[0]):
                    found.append(words[1:])
    return found


def inline_commands(text: str) -> list[list[str]]:
    """Each `agatha ...` code span of the guide's prose, as argv after `agatha`; a span
    may wrap across lines. `agatha --version` only prints the version."""
    spans = (" ".join(span.split()) for span in INLINE.findall(FENCE.sub("", text)))
    return [words[1:] for words in map(shlex.split, spans) if words[1:] != ["--version"]]


def unknown_in(argv: list[str]) -> str | None:
    """A subcommand or flag of `argv` the CLI does not have, or None. Prose names a
    command without its required arguments, so this checks names, not a whole parse."""
    parser = build_parser()
    words = iter(argv)
    for word in words:
        subcommands = {
            name: sub
            for action in parser._actions
            if isinstance(action, argparse._SubParsersAction)
            for name, sub in action.choices.items()
        }
        if word.startswith("-"):
            if word.split("=")[0] not in parser._option_string_actions:
                return f"the flag {word}"
        elif subcommands:
            if word not in subcommands:
                return f"the subcommand {word}"
            parser = subcommands[word]
    return None


def test_there_are_guides() -> None:
    names = {path.name for path in GUIDES}
    assert {
        "second-developer.md",
        "admin-add-a-developer.md",
        "continue-a-task.md",
        "new-organization.md",
    } <= names


@pytest.mark.parametrize("guide", GUIDES, ids=lambda path: path.name)
def test_every_agatha_command_parses(guide: Path) -> None:
    text = guide.read_text(encoding="utf-8")
    for argv in inline_commands(text):
        problem = unknown_in(argv)
        if problem:
            pytest.fail(f"{guide.name}: `agatha {shlex.join(argv)}` names {problem}")
    for argv in commands(text):
        try:
            build_parser().parse_args(argv)
        except SystemExit:
            pytest.fail(f"{guide.name}: `agatha {shlex.join(argv)}` is not a valid command")


def test_the_newcomer_guide_names_the_commands_of_its_path() -> None:
    text = (ROOT / "docs" / "quickstart" / "second-developer.md").read_text(encoding="utf-8")
    named = {tuple(argv[:2]) for argv in commands(text)}
    for expected in [
        ("init",),
        ("team", "join"),
        ("key", "request"),
        ("key", "register"),
        ("repo", "link"),
        ("hooks", "install"),
        ("serve",),
    ]:
        assert any(cmd[: len(expected)] == expected for cmd in named), expected


@pytest.mark.parametrize("guide", GUIDES, ids=lambda path: path.name)
def test_no_guide_sends_the_newcomer_to_planning_files(guide: Path) -> None:
    text = guide.read_text(encoding="utf-8")
    for path in NOT_FOR_NEWCOMERS:
        assert path not in text, f"{guide.name} points to {path}"


# -- docs/quickstart/new-organization.md runs as written (spec 08, record 0147) --------
#
# Its `agatha` commands run in order in a temporary AGATHA_HOME, with the placeholders
# replaced by the Acme example and the GitHub log repositories by local bare remotes. A
# draft is signed with a software passkey on the page's routes (nodekit, test-only)
# where the guide says to sign in the browser. What needs the browser's real passkey,
# the network or another tool is skipped, and only parsed above: `serve`, `baseline`
# (the scanner and GitHub), Claude Code's hooks (`claude mcp add`), the inbox, the
# decision an agent proposes, and replicating a developer the guide does not add.
NEW_ORGANIZATION = ROOT / "docs" / "quickstart" / "new-organization.md"
PLACEHOLDERS = {
    "<Org>": "Acme",
    "<org>": "org_acme",
    "<Project>": "Acme app",
    "<project>": "tm_acme_app",
    "<owner>": "acme-co",
    "<repo>": "app",
    "<person>": "p_luis",
    "<node>": "n_luis_mac",
    "<developer>": "p_ana",
    "<first initiative>": "Launch",
    "<first task>": "First screen",
}
SKIPPED = [
    ("serve",),
    ("baseline",),
    ("hooks", "install", "--tool", "claude-code"),
    ("inbox",),
    ("decision", "sign"),
    ("org", "replicate"),
]
# Commands that draft: told of a port where nothing listens, and to open no browser.
DRAFTING = {
    ("org", "create"),
    ("key", "register"),
    ("project", "create"),
    ("initiative", "create"),
    ("task", "create"),
}
NOTHING_LISTENS = ["--port", "1", "--no-open"]
ORIGIN = "http://localhost:1"


def skipped(argv: list[str]) -> bool:
    return any(argv[: len(prefix)] == list(prefix) for prefix in SKIPPED)


class Guide:
    """Runs the guide's commands as its reader would, signing what they sign."""

    def __init__(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.capsys = capsys
        self.user = tmp_path / "user"  # `~`
        self.home = Home(tmp_path / "agatha")
        self.remotes = {
            "git@github.com:acme-co/agatha-org-log.git": bare_remote(tmp_path / "org-log.git"),
            "git@github.com:acme-co/app-log.git": bare_remote(tmp_path / "app-log.git"),
        }
        # `--port 1` makes the default origin http://localhost:1, as 7340 does for serve.
        self.person = Person("p_luis", origin=ORIGIN)
        self.page: Page | None = None
        self.ran: list[list[str]] = []

    def word(self, word: str) -> str:
        for placeholder, value in PLACEHOLDERS.items():
            word = word.replace(placeholder, value)
        if word.startswith("~/"):
            word = str(self.user / word[2:])
        if word == "<initiative>":
            [word] = self.doc("tm_acme_app")["initiatives"]
        return self.remotes.get(word, word)

    def doc(self, log: str) -> dict[str, Any]:
        with TeamNode(self.home, log) as node:
            doc: dict[str, Any] = fresh_state(node).doc
        return doc

    def run(self, argv: list[str]) -> str:
        argv = [self.word(w) for w in argv]
        if tuple(argv[:2]) in DRAFTING:
            argv += NOTHING_LISTENS
        code = main(argv)
        out, err = self.capsys.readouterr()
        assert code == 0, f"`agatha {shlex.join(argv)}` failed: {err}"
        self.ran.append(argv)
        self.sign(out)
        return out

    def sign(self, out: str) -> None:
        """What the printed Register or Sign page asks for, one assertion each."""
        found = re.search(r"/(sign|register)#s=([A-Za-z0-9_-]+)", out)
        if found is None:
            return
        if self.page is None:
            self.page = Page(TestClient(create_app(self.home)), found.group(2))
        if found.group(1) == "register":
            response = self.page.register(self.person, "org_acme", origin=ORIGIN)
            assert response.status_code == 200, response.text
        while ready := [d for d in self.page.drafts() if d["ready"] and not d["blocked_by"]]:
            for draft in ready:
                response = self.page.sign(self.person, draft["id"])
                assert response.status_code == 201, response.text


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def test_the_guide_runs_from_an_empty_machine_to_a_first_task(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    guide = Guide(tmp_path, capsys)
    monkeypatch.setenv("AGATHA_HOME", str(guide.home.root))
    monkeypatch.delenv("AGATHA_PROJECT", raising=False)
    # The clone of the code repository the guide assumes (step 1), and brief.md (step 8).
    checkout = guide.user / "src" / "app"
    checkout.mkdir(parents=True)
    git(checkout, "init", "-q", "--initial-branch=main")
    git(checkout, "remote", "add", "origin", "git@github.com:acme-co/app.git")
    work = tmp_path / "work"
    work.mkdir()
    (work / "brief.md").write_text("## Scope\nThe first screen.\n", encoding="utf-8")
    monkeypatch.chdir(work)

    for argv in commands(NEW_ORGANIZATION.read_text(encoding="utf-8")):
        if not skipped(argv):
            guide.run(argv)

    ran = {tuple(argv[:2]) for argv in guide.ran}
    for expected in [
        ("init", "--node"),
        ("org", "create"),
        ("project", "create"),
        ("repo", "link"),
        ("hooks", "install"),
        ("initiative", "create"),
        ("task", "create"),
        ("verify", "--project"),
    ]:
        assert expected in ran, expected

    org = guide.doc("org_acme")
    assert org["organization"]["id"] == "org_acme"
    assert org["roles"]["p_luis"] == {"organization": ["admin"]}
    assert org["projects"]["tm_acme_app"]["repos"] == ["github.com/acme-co/app"]
    project = guide.doc("tm_acme_app")
    assert project["team"]["organization"] == "org_acme"
    # The node's keys came from the organization log as replicas, the encryption key too.
    classes = {key["key_class"] for key in project["keys"].values()}
    assert classes == {"presence", "node", "encryption"}
    [task] = project["tasks"].values()
    assert task["title"] == "First screen" and task["state"] == "open"
    link = (checkout / ".agatha" / "repo.toml").read_text(encoding="utf-8")
    assert 'team = "tm_acme_app"' in link and 'organization = "org_acme"' in link
    assert (checkout / ".git" / "hooks" / "prepare-commit-msg").exists()
    # Both logs were pushed to their remotes by the guide's syncs.
    for remote in guide.remotes.values():
        assert subprocess.run(
            ["git", "ls-remote", remote], capture_output=True, text=True, check=True
        ).stdout


def test_the_guide_names_what_it_skips() -> None:
    """A skipped command is still in the guide: the list does not hide a removed step."""
    found = commands(NEW_ORGANIZATION.read_text(encoding="utf-8"))
    for prefix in SKIPPED:
        assert any(argv[: len(prefix)] == list(prefix) for argv in found), prefix
