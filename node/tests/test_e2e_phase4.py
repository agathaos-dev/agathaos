"""Phase 4 acceptance end to end: an agent's MCP server, the node, Chromium.

Each criterion of docs/PHASES.md, phase 4, has a test named after it here
(listed in docs/phase-reports/04.md); the second passkey (risk R2) is in
test_e2e_members.py:

- "Playwright test with a virtual authenticator: propose (via MCP) → sign in the
  web → decision in force in the projection":
  `test_proposed_via_mcp_signed_in_the_web_is_in_force`;
- "Supersession chain of three decisions resolves correctly in UI and API":
  `test_supersession_chain_of_three_decisions_in_ui_and_api`;
- "A node-key-signed person event is rejected end to end":
  `test_node_key_signed_person_event_is_rejected_end_to_end`;
- "Signal raised by an agent appears in the inbox of deciders only":
  `test_signal_raised_by_an_agent_reaches_deciders_only`.

The agent is a real `agatha mcp` process, started over stdio by an MCP client
the way Claude Code starts the server `agatha hooks install` registers: the
interpreter's `-m agatha_node mcp --tool claude-code`, in another working
directory, with its own CLAUDE_CODE_SESSION_ID, listing the linked repository
as its root (decision 0053) and reaching the node's daemon (`served`, e2ekit)
at AGATHA_API_URL. The decider works in the web app the node serves and signs
with Chromium's virtual authenticator.
"""

import json
import re
import shlex
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import httpx2
import pytest
from agatha_core.clock import next_clock
from agatha_core.crypto import sign_ed25519
from agatha_core.ids import FORMAT, event_file_bytes, event_path
from agatha_core.validate import Status
from agatha_node.config import Home
from agatha_node.hooks import interpreter_command
from agatha_node.team import TeamNode
from anyio.from_thread import BlockingPortal, start_blocking_portal
from e2ekit import Cli, Device, sign_on_page
from mcp import Client, StdioServerParameters
from mcp_types import ListRootsResult
from nodekit import bare_remote, git, heads_of
from playwright.sync_api import Page, Playwright, expect

pytestmark = pytest.mark.e2e

TEAM = "tm_acme"
CLAUDE_SESSION = "0f8e6c1a-7b2d-4c3e-9a51-2d6f4b8e1c07"
# What the MCP server's process inherits besides what the SDK passes (stdio's
# default environment): the test's isolation from the developer's git config.
INHERITED = ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "XDG_CONFIG_HOME")


class Agent:
    """An MCP client session with a running `agatha mcp` process."""

    def __init__(self, portal: BlockingPortal, client: Client) -> None:
        self.portal, self.client = portal, client

    def tools(self) -> list[str]:
        async def listed() -> list[str]:
            return [t.name for t in (await self.client.list_tools()).tools]

        return self.portal.call(listed)

    def call(self, tool: str, **arguments: Any) -> Any:
        async def called() -> Any:
            return await self.client.call_tool(tool, arguments)

        result = self.portal.call(called)
        assert not result.is_error, result.content
        return result.structured_content


@contextmanager
def mcp_agent(cli: Cli, repo: Path, cwd: Path) -> Iterator[Agent]:
    """`agatha mcp` as Claude Code runs it in a worktree session: its working
    directory is not the repository, its roots are."""
    import os

    command = [*shlex.split(interpreter_command()), "mcp", "--tool", "claude-code"]
    env = {k: os.environ[k] for k in INHERITED if k in os.environ}
    params = StdioServerParameters(
        command=command[0],
        args=command[1:],
        env={
            **env,
            "AGATHA_HOME": str(cli.home),
            "AGATHA_API_URL": f"http://127.0.0.1:{cli.port}",
            "CLAUDE_CODE_SESSION_ID": CLAUDE_SESSION,
        },
        cwd=cwd,
    )

    async def roots(context: Any) -> ListRootsResult:
        return ListRootsResult.model_validate({"roots": [{"uri": repo.as_uri()}]})

    # The client closes normally whatever the test asserts, so a failure shows
    # as itself rather than inside the SDK's task group.
    failure: BaseException | None = None
    with start_blocking_portal() as portal:
        client = Client(params, list_roots_callback=roots, read_timeout_seconds=30)
        with portal.wrap_async_context_manager(client) as connected:
            try:
                yield Agent(portal, connected)
            except BaseException as exc:
                failure = exc
    if failure is not None:
        raise failure


def found_team(cli: Cli, page: Page, tmp_path: Path) -> str:
    """The founder creates a passkey, signs the team, the founder's roles and the
    node's key; returns the log remote."""
    remote = bare_remote(tmp_path / "log.git")
    _, url = cli.draft(
        "team", "create", "--name", "Acme", "--log-remote", remote, "--person", "p_luis"
    )
    page.goto(url)
    page.get_by_role("button", name="Create passkey").click()
    page.get_by_role("button", name="Sign project creation").click()
    expect(page.get_by_test_id("founded")).to_contain_text(f"Project {TEAM} created.")
    page.get_by_role("link", name="Continue to the drafts").click()
    cards = page.get_by_test_id("draft")
    expect(cards).to_have_count(3)
    for short in [cards.nth(i).get_attribute("data-short") for i in range(3)]:
        assert short is not None
        sign_on_page(page, short)
    return remote


def linked_repo(cli: Cli, tmp_path: Path) -> Path:
    """A code repository with one commit, linked to the team (`agatha repo link`)."""
    repo = tmp_path / "api"
    (repo / "src").mkdir(parents=True)
    git(repo, "init", "-q", "--initial-branch=main")
    git(repo, "remote", "add", "origin", "git@github.com:acme/api.git")
    (repo / "src" / "pay.py").write_text("RATE = 10\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "init")
    cli("repo", "link", "--path", str(repo))
    return repo


def api(cli: Cli) -> str:
    return f"http://127.0.0.1:{cli.port}/api/t/{TEAM}"


def get(cli: Cli, path: str) -> Any:
    response = httpx2.get(api(cli) + path, timeout=5)
    assert response.status_code == 200, response.text
    return response.json()


def path_of(decision: str) -> str:
    return f"/t/{TEAM}/decisions/{quote(decision, safe='')}"


def open_inbox(cli: Cli, page: Page) -> None:
    """The decider opens the inbox from the link `agatha inbox` prints."""
    out = cli("inbox", "--port", str(cli.port), "--no-open")
    url = re.search(r"http://localhost:\d+/#s=[A-Za-z0-9_-]+", out)
    assert url is not None, out
    page.goto(url.group(0))
    expect(page).to_have_url(f"http://localhost:{cli.port}/")


def sign_from_decision(page: Page, button: str, back: str) -> str:
    """Act on a Decision view, sign the draft on the Sign page, return to `back`."""
    page.get_by_role("button", name=button).click()
    expect(page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}&back="))
    query = parse_qs(urlsplit(page.url).query)
    [short], [shown_back] = query["draft"], query["back"]
    assert shown_back == back
    sign_on_page(page, short)
    page.get_by_role("link", name="Back to the decision").click()
    expect(page).to_have_url(re.compile(re.escape(back) + "$"))
    return short


def state_doc(cli: Cli) -> dict[str, Any]:
    with TeamNode(Home(cli.home), TEAM) as node:
        doc: dict[str, Any] = node.state().doc
    return doc


def stored(cli: Cli, event_id: str) -> Any:
    with TeamNode(Home(cli.home), TEAM) as node:
        return node.store.get(event_id)


def test_proposed_via_mcp_signed_in_the_web_is_in_force(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        found_team(cli, page, tmp_path)
        short, url = cli.draft(
            "initiative", "create", "--title", "Phase 4", "--repo", "github.com/acme/api"
        )
        page.goto(url)
        assert short is not None
        sign_on_page(page, short)
        task_short, url = cli.draft("task", "create", "--initiative", short, "--title", "Drafts")
        page.goto(url)
        assert task_short is not None
        sign_on_page(page, task_short)
        [(initiative, created)] = get(cli, "/state")["initiatives"].items()
        [task] = created["tasks"]
        repo = linked_repo(cli, tmp_path)
        workdir = tmp_path / "elsewhere"
        workdir.mkdir()

        with mcp_agent(cli, repo, workdir) as agent:
            # The agent works on the task and proposes a decision about a file.
            session = agent.call("agatha_start_session", task=task)["session"]
            proposed = agent.call(
                "agatha_propose_decision",
                subject="Where drafts live",
                alternatives=["Files", "SQLite"],
                recommended=1,
                scope=initiative,
                files=["src/pay.py"],
            )
            assert proposed["status"] == "valid", proposed
            decision = proposed["id"]
            head = git(repo, "rev-parse", "HEAD")

            # It reaches the decider's inbox in the web.
            open_inbox(cli, page)
            item = page.get_by_test_id("inbox-item")
            expect(item).to_have_count(1)
            expect(item).to_have_attribute("data-kind", "decision")
            expect(item).to_have_attribute("data-subject", decision[7:15])
            expect(item).to_contain_text("Where drafts live")
            expect(item).to_contain_text("claude-code for someone")
            # Anchors and the link to the decision are in the card's details.
            item.get_by_role("button", name="Details").click()
            expect(item).to_contain_text(f"file github.com/acme/api src/pay.py @{head[:8]}")

            # The decider opens it and signs the recommended alternative with the passkey.
            item.get_by_role("link", name="Open decision").click()
            decision_path = path_of(decision)
            expect(page).to_have_url(f"http://localhost:{cli.port}{decision_path}")
            state = page.get_by_test_id("state")
            expect(state).to_have_text("Proposed")
            alternatives = page.get_by_test_id("alternative")
            expect(alternatives.nth(1)).to_contain_text("recommended")
            signature = sign_from_decision(page, "Sign: SQLite (recommended)", decision_path)
            expect(state).to_have_text("Signed")
            expect(alternatives.nth(1)).to_contain_text("in force")
            expect(alternatives.nth(0)).not_to_contain_text("in force")

            # The API's Decision view: in force, signed by the person.
            shown = get(cli, f"/decisions/{quote(decision, safe='')}")
            assert (shown["decision"]["state"], shown["decision"]["choice"]) == ("signed", 1)
            assert shown["proposed"]["actor"] == {
                "kind": "agent",
                "person": "p_luis",
                "tool": "claude-code",
            }
            [step] = shown["steps"]
            assert step["id"].startswith(f"sha256:{signature}")
            assert (step["type"], step["actor"]) == (
                "decision.signed",
                {"kind": "person", "person": "p_luis"},
            )
            assert "decision.superseded" in shown["actions"]  # in force: it may be replaced
            assert get(cli, "/inbox/p_luis")["items"] == []

            # The agent reads the signed decision back through MCP.
            found = agent.call("agatha_decisions_for", anchor="src/pay.py")["decisions"]
            assert (found[decision]["state"], found[decision]["choice"]) == ("signed", 1)
            context = agent.call("agatha_task_context", task=task)
            assert context["decisions"][decision]["state"] == "signed"
            ended = agent.call("agatha_end_session", summary="Proposed where drafts live.")
            assert ended["session"] == session
    finally:
        browser.close()

    # The projection: in force, signed with the passkey (a presence key).
    doc = state_doc(cli)
    taken = doc["decisions"][decision]
    assert (taken["state"], taken["choice"]) == ("signed", 1)
    assert "superseded_by" not in taken and "pending_by" not in taken
    [signed] = taken["history"]
    event = stored(cli, signed).event
    assert event["actor"] == {"kind": "person", "person": "p_luis"}
    assert event["signature"]["scheme"] == "webauthn-es256"
    assert doc["keys"][event["signature"]["key"]]["key_class"] == "presence"
    assert doc["invalid_by_authority"] == [] and doc["inbox"] == []
    assert cli("verify").startswith(f"{doc['events']} stored events ({doc['events']} valid)")


def test_supersession_chain_of_three_decisions_in_ui_and_api(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    subjects = (
        "Where drafts live",
        "Where drafts live, with several nodes",
        "Where drafts live, in the hosted mode",
    )
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        found_team(cli, page, tmp_path)
        repo = linked_repo(cli, tmp_path)
        with mcp_agent(cli, repo, tmp_path) as agent:

            def propose(subject: str, alternatives: list[str], recommended: int) -> str:
                proposed = agent.call(
                    "agatha_propose_decision",
                    subject=subject,
                    alternatives=alternatives,
                    recommended=recommended,
                    files=["src/pay.py"],
                )
                assert proposed["status"] == "valid", proposed
                return str(proposed["id"])

            # The agent proposes; the decider signs it in the web.
            first = propose(subjects[0], ["Files", "SQLite"], 0)
            open_inbox(cli, page)
            page.get_by_test_id("inbox-item").get_by_role("button", name="Details").click()
            page.get_by_test_id("inbox-item").get_by_role("link", name="Open decision").click()
            sign_from_decision(page, "Sign: Files (recommended)", path_of(first))
            state = page.get_by_test_id("state")
            expect(state).to_have_text("Signed")

            # Each later proposal replaces the one in force once the decider
            # supersedes it on its view and signs the new one.
            chain = [first]
            for subject, alternatives in zip(
                subjects[1:], (["Files", "SQLite"], ["Files", "Postgres"]), strict=True
            ):
                new = propose(subject, alternatives, 1)
                page.goto(f"http://localhost:{cli.port}{path_of(chain[-1])}")
                sign_from_decision(page, f"Supersede with: {subject}", path_of(new))
                expect(state).to_have_text("Proposed")
                expect(page.get_by_test_id("replaces")).to_contain_text(subjects[len(chain) - 1])
                sign_from_decision(page, f"Sign: {alternatives[1]} (recommended)", path_of(new))
                expect(state).to_have_text("Signed")
                chain.append(new)

            # UI: the chain of three on each Decision view, the last in force.
            shown_chain = page.get_by_test_id("chain-decision")
            for current, shown in enumerate(chain):
                page.goto(f"http://localhost:{cli.port}{path_of(shown)}")
                expect(shown_chain).to_have_count(3)
                for i, expected in enumerate(("superseded", "superseded", "signed")):
                    expect(shown_chain.nth(i)).to_have_attribute("data-state", expected)
                    if i != current:
                        link = shown_chain.nth(i).get_by_role("link")
                        expect(link).to_have_attribute("href", path_of(chain[i]))
                expect(shown_chain.nth(current)).to_have_attribute("data-current", "true")
                expect(shown_chain.nth(2)).to_contain_text("in force")
                expect(state).to_have_text("Signed" if current == 2 else "Superseded")

            # API: each Decision view gives the same chain; only the last may be acted on.
            for current, shown in enumerate(chain):
                view = get(cli, f"/decisions/{quote(shown, safe='')}")
                assert [(c["id"], c["state"]) for c in view["chain"]] == [
                    (chain[0], "superseded"),
                    (chain[1], "superseded"),
                    (chain[2], "signed"),
                ]
                links = {c["id"]: (c["replaces"], c.get("superseded_by")) for c in view["chain"]}
                assert links == {
                    chain[0]: ([], chain[1]),
                    chain[1]: ([chain[0]], chain[2]),
                    chain[2]: ([chain[1]], None),
                }
                assert ("decision.superseded" in view["actions"]) == (current == 2)

            # The agent sees the same through MCP: the last decision is the one in force.
            found = agent.call("agatha_decisions_for", anchor="src/pay.py")["decisions"]
            assert [found[d]["state"] for d in chain] == ["superseded", "superseded", "signed"]
    finally:
        browser.close()

    doc = state_doc(cli)
    assert [doc["decisions"][d]["choice"] for d in chain] == [0, 1, 1]
    assert doc["inbox"] == [] and doc["conflicts"] == [] and doc["invalid_by_authority"] == []


def forged(cli: Cli, type_: str, data: dict[str, Any]) -> dict[str, Any]:
    """A person event of the node's person signed with the node's key on disk:
    what a compromised node or an agent reading the key could make (test only)."""
    home = Home(cli.home)
    config = home.load()
    with TeamNode(home, TEAM) as node:
        heads = heads_of(node.store)
    clocks = [h["clock"] for h in heads]
    event = {
        "format": FORMAT,
        "team": TEAM,
        "type": type_,
        "actor": {"kind": "person", "person": "p_luis"},
        "clock": dict(next_clock(time.time_ns() // 1_000_000, clocks, config.node)),
        "parents": sorted(h["id"] for h in heads),
        "data": data,
    }
    return sign_ed25519(event, home.private_key(config), config.key)


def test_node_key_signed_person_event_is_rejected_end_to_end(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    token = Home(cli.home).load().api_token
    bearer = {"Authorization": f"Bearer {token}"}
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        remote = found_team(cli, page, tmp_path)
        repo = linked_repo(cli, tmp_path)
        with mcp_agent(cli, repo, tmp_path) as agent:
            decision = agent.call(
                "agatha_propose_decision",
                subject="Where drafts live",
                alternatives=["Files", "SQLite"],
                recommended=0,
                files=["src/pay.py"],
            )["id"]

            # No agent-facing path signs it: no MCP tool, and the agent route
            # refuses a person actor and a person-only type.
            assert not [t for t in agent.tools() if "sign" in t.split("_")]
            for actor in ({"kind": "person"}, {"kind": "agent", "tool": "claude-code"}):
                refused = httpx2.post(
                    f"{api(cli)}/agent/events",
                    json={
                        "type": "decision.signed",
                        "actor": actor,
                        "data": {"proposal": decision, "choice": 0},
                    },
                    headers=bearer,
                    timeout=5,
                )
                assert refused.status_code == 403, refused.text

            # Signed with the node key and posted to the node: stored, invalid.
            posted = forged(cli, "decision.signed", {"proposal": decision, "choice": 0})
            response = httpx2.post(
                f"{api(cli)}/events", content=json.dumps(posted), headers=bearer, timeout=5
            )
            assert response.status_code == 422, response.text
            assert response.json()["reason"] == "scheme_not_allowed"

            # Claiming the passkey scheme with the node key, written into the
            # shared log by another node's git: imported by sync, invalid.
            claimed = forged(cli, "decision.signed", {"proposal": decision, "choice": 1})
            claimed["signature"] = dict(claimed["signature"], scheme="webauthn-es256")
            rogue = tmp_path / "rogue"
            git(tmp_path, "clone", "-q", remote, str(rogue))
            (rogue / event_path(claimed["id"])).parent.mkdir(parents=True, exist_ok=True)
            (rogue / event_path(claimed["id"])).write_bytes(event_file_bytes(claimed))
            git(rogue, "add", ".")
            git(rogue, "commit", "-q", "-m", "a person event signed by a node key")
            git(rogue, "push", "-q", "origin", "main")
            assert cli("sync").startswith("imported: 1 invalid;")

            # Stored and listed, never applied: the decision is still proposed,
            # in the decider's inbox, and the agent sees it so.
            listed = {e["id"]: e for e in get(cli, "/invalid")["events"]}
            assert (listed[posted["id"]]["type"], listed[posted["id"]]["reason"]) == (
                "decision.signed",
                "scheme_not_allowed",
            )
            assert listed[claimed["id"]]["reason"] == "key_class_mismatch"
            shown = get(cli, f"/decisions/{quote(decision, safe='')}")
            assert (shown["decision"]["state"], shown["steps"]) == ("proposed", [])
            items = get(cli, "/inbox/p_luis")["items"]
            assert [i["subject"] for i in items] == [decision]
            found = agent.call("agatha_decisions_for", anchor="src/pay.py")["decisions"]
            assert found[decision]["state"] == "proposed"

            # In the web too; then the decider signs it with the passkey.
            open_inbox(cli, page)
            item = page.get_by_test_id("inbox-item")
            expect(item).to_have_count(1)
            item.get_by_role("button", name="Details").click()
            item.get_by_role("link", name="Open decision").click()
            state = page.get_by_test_id("state")
            expect(state).to_have_text("Proposed")
            steps = page.get_by_test_id("step")
            expect(steps).to_have_count(1)  # the proposal only
            expect(steps).to_have_attribute("data-type", "decision.proposed")
            sign_from_decision(page, "Sign: Files (recommended)", path_of(decision))
            expect(state).to_have_text("Signed")
    finally:
        browser.close()

    # Only the passkey's signature counts; the forged events stay stored and
    # invalid, and the node never pushes them to the log.
    taken = state_doc(cli)["decisions"][decision]
    [signed] = taken["history"]
    assert (taken["state"], taken["choice"]) == ("signed", 0)
    assert stored(cli, signed).event["signature"]["scheme"] == "webauthn-es256"
    for event in (posted, claimed):
        assert stored(cli, event["id"]).status is Status.INVALID
    cli("sync")
    clone = tmp_path / "check"
    git(tmp_path, "clone", "-q", remote, str(clone))
    assert not (clone / event_path(posted["id"])).exists()
    assert "ok" in cli("verify")


def test_signal_raised_by_an_agent_reaches_deciders_only(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        found_team(cli, page, tmp_path)

        # Two more people: Ana a dev, Eva a decider.
        with TeamNode(Home(cli.home), TEAM) as node:
            added = [
                node.draft("person.added", {"person": p, "name": n}).short
                for p, n in (("p_ana", "Ana"), ("p_eva", "Eva"))
            ]
        grants = []
        for person, role in (("p_ana", "dev"), ("p_eva", "decider")):
            short, url = cli.draft("role", "grant", "--person", person, "--role", role)
            grants.append(short)
        page.goto(url)
        for short in [*added, *grants]:
            assert short is not None
            sign_on_page(page, short)

        repo = linked_repo(cli, tmp_path)
        with mcp_agent(cli, repo, tmp_path) as agent:
            signal = agent.call(
                "agatha_raise_signal",
                severity=3,
                reason="Secret in a log",
                files=["src/pay.py"],
            )["id"]

            # Deciders see it in their inboxes; the dev does not.
            def inbox(person: str) -> list[str]:
                return [i["subject"] for i in get(cli, f"/inbox/{person}")["items"]]

            assert (inbox("p_luis"), inbox("p_eva"), inbox("p_ana")) == ([signal], [signal], [])

            # The decider handles it in the web with the passkey.
            open_inbox(cli, page)
            item = page.get_by_test_id("inbox-item")
            expect(item).to_have_count(1)
            expect(item).to_have_attribute("data-kind", "signal")
            expect(item).to_contain_text("Secret in a log")
            expect(item).to_contain_text("claude-code for someone")
            item.get_by_role("button", name="Details").click()
            expect(item.get_by_test_id("severity")).to_have_text("High urgency")
            item.get_by_label("What was done").fill("Rotated the key")
            item.get_by_role("button", name="Mark as handled").click()
            item.get_by_role("button", name="Continue to sign").click()
            expect(page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}$"))
            [handled] = parse_qs(urlsplit(page.url).query)["draft"]
            sign_on_page(page, handled)
            page.get_by_role("link", name="Inbox").click()
            expect(page.get_by_test_id("empty")).to_have_text("Nothing in your inbox.")
            assert (inbox("p_luis"), inbox("p_eva"), inbox("p_ana")) == ([], [], [])
            assert agent.call("agatha_status")["signals"] == {}
    finally:
        browser.close()

    doc = state_doc(cli)
    assert doc["roles"]["p_ana"]["team"] == ["dev"]
    assert doc["roles"]["p_eva"]["team"] == ["decider"]
    assert doc["signals"][signal]["state"] == "handled"
    assert doc["signals"][signal]["raised_by"] == {
        "kind": "agent",
        "person": "p_luis",
        "tool": "claude-code",
    }
