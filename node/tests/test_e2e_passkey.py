"""End to end in Chromium with a virtual authenticator (phase 4 criterion, Block A).

`agatha serve` (in a thread) serves the built web app; the CLI makes drafts and
prints URLs; the browser registers a passkey, signs team.created, the founder's
roles and node key, then an initiative and a task; `GET /state` shows them.
Then an agent proposes a decision in the initiative: the inbox (the app's home)
lists it, the person opens its Decision view, signs one alternative through a
draft and the Sign page, and comes back to see it signed. The person supersedes
it with a new decision proposed on the view (two drafts), signs the new one,
then supersedes that one with a decision an agent proposed: the chain of three
decisions shows on each Decision view with the last one in force (phase 4
criterion "Supersession chain of three decisions resolves correctly in UI and
API", decision 0064). An agent starts a session on the task; from a decision
the person opens the Task view, sees its state and why, its timeline and the
decisions in its scope, and cancels it through a draft and the Sign page; the
inbox is empty again (decisions 0054, 0058, 0060). Last, an agent raises a
signal: it reaches the decider's inbox and not a dev's, and the decider handles
it with the passkey (phase 4 criterion "Signal raised by an agent appears in the
inbox of deciders only", decision 0062).

Server, CLI and prerequisites are shared with the other browser tests (`e2ekit`).
"""

import re
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import httpx2
import pytest
from agatha_node.config import Home
from agatha_node.team import TeamNode
from e2ekit import Cli, sign_on_page
from nodekit import bare_remote
from playwright.sync_api import Page, Playwright, expect

pytestmark = pytest.mark.e2e

ANCHOR = {
    "kind": "file",
    "repo": "github.com/acme/api",
    "path": "src/pay.py",
    "commit": "c0ffee1234",
}


def sign_from_view(page: Page, button: str, path: str, back_link: str) -> str:
    """Act on a Decision or Task view, sign the draft on the Sign page, and go back."""
    page.get_by_role("button", name=button).click()
    expect(page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}&back="))
    query = parse_qs(urlsplit(page.url).query)
    [short], [back] = query["draft"], query["back"]
    assert back == path
    expect(page.get_by_test_id("from-inbox")).to_contain_text(short)
    sign_on_page(page, short)
    page.get_by_role("link", name=back_link).click()
    expect(page).to_have_url(re.compile(re.escape(path) + "$"))
    return short


def sign_from_decision(page: Page, button: str, decision_path: str) -> str:
    return sign_from_view(page, button, decision_path, "Back to the decision")


def path_of(decision: str) -> str:
    return f"/t/tm_acme/decisions/{quote(decision, safe='')}"


def test_passkey_flow_in_chromium(served: Cli, playwright: Playwright, tmp_path: Path) -> None:
    cli = served
    remote = bare_remote(tmp_path / "log.git")
    _, url = cli.draft(
        "team", "create", "--name", "Acme", "--log-remote", remote, "--person", "p_luis"
    )
    assert "/register#s=" in url

    browser = playwright.chromium.launch()
    try:
        context = browser.new_context(locale="en-US")
        page = context.new_page()
        cdp = context.new_cdp_session(page)
        cdp.send("WebAuthn.enable", {"enableUI": False})
        authenticator = cdp.send(
            "WebAuthn.addVirtualAuthenticator",
            {
                "options": {
                    "protocol": "ctap2",
                    "ctap2Version": "ctap2_1",
                    "transport": "internal",
                    "hasResidentKey": True,
                    "hasUserVerification": True,
                    "isUserVerified": True,
                    "automaticPresenceSimulation": True,
                }
            },
        )

        # Register: create the passkey, sign team.created.
        page.goto(url)
        expect(page).to_have_url(re.compile(r"/register$"))  # the code left the address bar
        page.get_by_role("button", name="Create passkey").click()
        expect(page.get_by_test_id("message")).to_have_text(
            "Passkey created. Now sign the creation of the project."
        )
        page.get_by_role("button", name="Sign project creation").click()
        expect(page.get_by_test_id("founded")).to_contain_text("Project tm_acme created.")
        credentials = cdp.send("WebAuthn.getCredentials", authenticator)["credentials"]
        assert len(credentials) == 1 and credentials[0]["isResidentCredential"]
        assert credentials[0]["rpId"] == "localhost"

        # Sign: the founder's decider and dev roles and this node's key, in order.
        page.get_by_role("link", name="Continue to the drafts").click()
        cards = page.get_by_test_id("draft")
        expect(cards).to_have_count(3)
        shorts = [cards.nth(i).get_attribute("data-short") for i in range(3)]
        expect(cards.nth(1).get_by_role("button", name="Sign")).to_be_disabled()
        for short in shorts:
            assert short is not None
            sign_on_page(page, short)
        expect(page.get_by_test_id("empty")).to_be_visible()

        # The CLI's short id is the one the page shows and signs.
        short, url = cli.draft(
            "initiative", "create", "--title", "Phase 4", "--repo", "github.com/acme/api"
        )
        assert short is not None
        page.goto(url)
        expect(page.locator(f'[data-short="{short}"]')).to_contain_text("Phase 4")
        sign_on_page(page, short)
        task_short, url = cli.draft(
            "task", "create", "--initiative", short, "--title", "Inbox view"
        )
        assert task_short is not None
        page.goto(url)
        sign_on_page(page, task_short)
        api = f"http://127.0.0.1:{cli.port}/api/t/tm_acme"
        [(initiative_id, created)] = (
            httpx2.get(f"{api}/state", timeout=5).json()["initiatives"].items()
        )
        [task] = created["tasks"]

        # Inbox: an agent proposes a decision through the node's agent route.
        token = Home(cli.home).load().api_token

        def agent(type_: str, data: dict[str, object]) -> str:
            response = httpx2.post(
                f"{api}/agent/events",
                json={
                    "type": type_,
                    "actor": {"kind": "agent", "tool": "claude-code"},
                    "data": data,
                },
                headers={"Authorization": f"Bearer {token}"},
                timeout=5,
            )
            assert response.status_code == 201, response.text
            return str(response.json()["id"])

        decision = agent(
            "decision.proposed",
            {
                "subject": "Where drafts live",
                "alternatives": [{"id": "a", "title": "Files"}, {"id": "b", "title": "SQLite"}],
                "recommended": "a",
                "scope": initiative_id,
                "anchors": [ANCHOR],
            },
        )
        out = cli("inbox", "--port", str(cli.port), "--no-open")
        assert "tm_acme: 1 open item for p_luis" in out
        inbox_url = re.search(r"http://localhost:\d+/#s=[A-Za-z0-9_-]+", out)
        assert inbox_url is not None, out
        page.goto(inbox_url.group(0))
        expect(page).to_have_url(f"http://localhost:{cli.port}/")
        item = page.get_by_test_id("inbox-item")
        expect(item).to_have_count(1)
        expect(item).to_have_attribute("data-subject", decision[7:15])
        expect(item).to_contain_text("Where drafts live")
        # Anchors, severity and the link to the decision are in the card's details.
        item.get_by_role("button", name="Details").click()
        expect(item).to_contain_text("file github.com/acme/api src/pay.py @c0ffee12")
        expect(item.get_by_test_id("severity")).to_have_text("No urgency given")

        # Decision view: open it from the inbox, sign it, see it signed.
        item.get_by_role("link", name="Open decision").click()
        decision_path = path_of(decision)
        expect(page).to_have_url(f"http://localhost:{cli.port}{decision_path}")
        expect(page.get_by_role("heading", level=1)).to_have_text("Where drafts live")
        state = page.get_by_test_id("state")
        expect(state).to_have_text("Proposed")
        expect(page.get_by_text("file github.com/acme/api src/pay.py @c0ffee12")).to_be_visible()
        alternatives = page.get_by_test_id("alternative")
        expect(alternatives).to_have_count(2)
        expect(alternatives.nth(0)).to_contain_text("recommended")
        sign_from_decision(page, "Sign: Files (recommended)", decision_path)
        expect(state).to_have_text("Signed")
        expect(alternatives.nth(0)).to_contain_text("in force")
        steps = page.get_by_test_id("step")
        expect(steps).to_have_count(2)  # proposed, signed
        expect(steps.nth(1)).to_have_attribute("data-type", "decision.signed")

        # Supersede it with a new decision proposed here: the proposal, then the supersession.
        form = page.get_by_test_id("supersede-new")
        form.get_by_label("Subject").fill("Where drafts live, with several nodes")
        form.get_by_label("Recommended").select_option("SQLite")
        form.get_by_role("button", name="Propose and supersede").click()
        expect(page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}&back="))
        query = parse_qs(urlsplit(page.url).query)
        [proposal], [second_path] = query["draft"], query["back"]
        cards = page.get_by_test_id("draft")
        expect(cards).to_have_count(2)
        expect(cards.nth(0)).to_have_attribute("data-type", "decision.proposed")
        expect(cards.nth(0)).to_contain_text("Files, SQLite")
        expect(cards.nth(1)).to_have_attribute("data-type", "decision.superseded")
        expect(cards.nth(1)).to_contain_text(f"Where drafts live, with several nodes ({proposal})")
        expect(cards.nth(1).get_by_role("button", name="Sign")).to_be_disabled()
        superseding = cards.nth(1).get_attribute("data-short")
        assert superseding is not None
        for short in (proposal, superseding):
            sign_on_page(page, short)
        page.get_by_role("link", name="Back to the decision").click()

        # The new decision: proposed, it replaces the first once signed.
        expect(page).to_have_url(re.compile(re.escape(second_path) + "$"))
        expect(state).to_have_text("Proposed")
        expect(page.get_by_test_id("replaces")).to_contain_text("Where drafts live")
        sign_from_decision(page, "Sign: SQLite (recommended)", second_path)
        expect(state).to_have_text("Signed")
        chain = page.get_by_test_id("chain-decision")
        expect(chain).to_have_count(2)
        expect(chain.nth(0)).to_have_attribute("data-state", "superseded")
        expect(chain.nth(1)).to_contain_text("in force")

        # An agent proposes a third; the decider supersedes the second with it.
        third = agent(
            "decision.proposed",
            {
                "subject": "Where drafts live, in the hosted mode",
                "alternatives": ["Files", "Postgres"],
                "recommended": 1,
                "scope": initiative_id,
                "anchors": [],
            },
        )
        page.reload()
        sign_from_decision(
            page, "Supersede with: Where drafts live, in the hosted mode", path_of(third)
        )
        expect(state).to_have_text("Proposed")
        sign_from_decision(page, "Sign: Postgres (recommended)", path_of(third))

        # The chain of three on each view: the last in force, each linked.
        second = second_path.rsplit("/", 1)[1].replace("%3A", ":")
        for shown, current in ((third, 2), (decision, 0), (second, 1)):
            page.goto(f"http://localhost:{cli.port}{path_of(shown)}")
            expect(chain).to_have_count(3)
            states = ["superseded", "superseded", "signed"]
            for i, expected in enumerate(states):
                expect(chain.nth(i)).to_have_attribute("data-state", expected)
            expect(chain.nth(current)).to_have_attribute("data-current", "true")
            expect(chain.nth(2)).to_contain_text("in force")
            expect(chain.nth(0)).not_to_contain_text("in force")
            for i, linked in enumerate((decision, second, third)):
                if i != current:
                    link = chain.nth(i).get_by_role("link")
                    expect(link).to_have_attribute("href", path_of(linked))
        expect(state).to_have_text("Superseded")
        expect(page.get_by_test_id("superseded").get_by_role("link")).to_have_text(
            "Where drafts live, in the hosted mode"
        )

        # Task view: an agent works on the task; the decision links to it.
        session = agent("session.started", {"task": task, "trace_level": 2})
        page.get_by_test_id("tasks").get_by_role("link", name="Inbox view").click()
        task_path = f"/t/tm_acme/tasks/{quote(task, safe='')}"
        expect(page).to_have_url(f"http://localhost:{cli.port}{task_path}")
        expect(page.get_by_role("heading", level=1)).to_have_text("Inbox view")
        task_state = page.get_by_test_id("state")
        expect(task_state).to_have_text("In progress")
        expect(page.get_by_test_id("basis")).to_have_text(
            "Sessions started: 1. No pull request counts for it yet."
        )
        entries = page.get_by_test_id("entry")
        expect(entries).to_have_count(2)
        expect(entries.nth(1)).to_have_attribute("data-type", "session.started")
        expect(entries.nth(1)).to_contain_text(session[7:15])
        decisions = page.get_by_test_id("decisions")
        first_link = decisions.get_by_role("link", name="Where drafts live", exact=True)
        expect(first_link).to_have_attribute("href", decision_path)
        expect(decisions).to_contain_text("Superseded · SQLite")
        expect(decisions).to_contain_text("Signed · Postgres")
        page.once("dialog", lambda dialog: dialog.accept())
        cancelled = sign_from_view(page, "Cancel task", task_path, "Back to the task")
        expect(task_state).to_have_text("Cancelled")
        # The founder has no name in the log yet: the basis says "someone" (P15.22).
        expect(page.get_by_test_id("basis")).to_have_text("Cancelled by someone.")
        expect(entries).to_have_count(3)
        expect(entries.nth(2)).to_have_attribute("data-type", "task.cancelled")
        expect(entries.nth(2).get_by_test_id("technical")).to_contain_text(cancelled)
        expect(page.get_by_role("button", name="Cancel task")).to_have_count(0)

        page.get_by_role("link", name="Inbox", exact=True).click()
        expect(page.get_by_test_id("empty")).to_have_text("Nothing in your inbox.")
        expect(page.get_by_test_id("inbox-item")).to_have_count(0)
        # An empty state names the next step (P15.24).
        expect(
            page.get_by_test_id("empty-next").get_by_role("link", name="Next and queue")
        ).to_have_attribute("href", "/board?view=queue")

        # A dev joins: person.added has no command yet, so the node drafts it here;
        # the founder signs it and the CLI's dev grant on the Sign page.
        with TeamNode(Home(cli.home), "tm_acme") as node:
            added = node.draft("person.added", {"person": "p_ana", "name": "Ana"}).short
        grant, url = cli.draft("role", "grant", "--person", "p_ana", "--role", "dev")
        page.goto(url)
        for short in (added, grant):
            assert short is not None
            sign_on_page(page, short)

        # Signal: an agent raises it through the agent route; deciders only see it.
        signal = agent(
            "signal.raised", {"severity": 3, "reason": "Secret in a log", "anchors": [ANCHOR]}
        )
        inboxes = f"{api}/inbox"
        luis_items = httpx2.get(f"{inboxes}/p_luis", timeout=5).json()["items"]
        assert [i["subject"] for i in luis_items] == [signal]
        assert httpx2.get(f"{inboxes}/p_ana", timeout=5).json()["items"] == []  # a dev

        # The decider sees who raised it, why and where, and handles it.
        page.get_by_role("link", name="Inbox").click()
        item = page.get_by_test_id("inbox-item")
        expect(item).to_have_count(1)
        expect(item).to_have_attribute("data-kind", "signal")
        expect(item).to_contain_text("Secret in a log")
        expect(item).to_contain_text("claude-code for someone")
        item.get_by_role("button", name="Details").click()
        expect(item.get_by_test_id("severity")).to_have_text("High urgency")
        expect(item).to_contain_text("file github.com/acme/api src/pay.py @c0ffee12")
        item.get_by_label("What was done").fill("Rotated the key")
        item.get_by_role("button", name="Mark as handled").click()
        item.get_by_role("button", name="Continue to sign").click()
        expect(page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}$"))
        [handled] = parse_qs(urlsplit(page.url).query)["draft"]
        expect(page.get_by_test_id("from-inbox")).to_contain_text(handled)
        sign_on_page(page, handled)
        page.get_by_role("link", name="Inbox").click()
        expect(page.get_by_test_id("empty")).to_have_text("Nothing in your inbox.")

        # Opened at 127.0.0.1, the page moves to localhost (passkeys need a host).
        page.goto(f"http://127.0.0.1:{cli.port}/sign")
        expect(page).to_have_url(f"http://localhost:{cli.port}/sign")

        # Strings follow the browser's language.
        spanish = browser.new_context(locale="es-CL").new_page()
        spanish.goto(f"http://localhost:{cli.port}/sign")
        auth = spanish.get_by_test_id("auth")
        expect(auth).to_contain_text(
            "Este navegador aún no tiene sesión en Agatha en este computador. "
            "Ejecuta agatha open una vez en este computador"
        )
        # Never a dead end: the command that prints a new link to this page.
        expect(auth.locator("code")).to_have_text("agatha sign")
    finally:
        browser.close()

    state = httpx2.get(f"http://127.0.0.1:{cli.port}/api/t/tm_acme/state", timeout=5).json()
    [initiative] = state["initiatives"].values()
    assert initiative["title"] == "Phase 4" and len(initiative["tasks"]) == 1
    assert state["tasks_by_state"] == {"cancelled": [task]}
    assert state["invalid_by_authority"] == []
    full = Home(cli.home).load()
    assert len(full.credentials) == 1
    with TeamNode(Home(cli.home), "tm_acme") as node:
        doc = node.state().doc
        assert node.node_key_registered()
    assert doc["roles"]["p_luis"]["team"] == ["admin", "decider", "dev"]
    a, b, c = (doc["decisions"][d] for d in (decision, second, third))
    assert (a["state"], a["choice"], a["superseded_by"]) == ("superseded", "a", second)
    assert (b["state"], b["choice"], b["superseded_by"]) == ("superseded", 1, third)
    assert (b["replaces"], c["replaces"]) == ([decision], [second])
    assert (c["state"], c["choice"]) == ("signed", 1)
    assert b["proposed_by"] == {"kind": "person", "person": "p_luis"}
    signed, superseding = a["history"]
    assert a["supersedes"] == {superseding: [signed]}
    assert doc["roles"]["p_ana"]["team"] == ["dev"]
    assert doc["signals"][signal]["state"] == "handled"
    assert doc["signals"][signal]["action"] == "Rotated the key"
    assert doc["signals"][signal]["raised_by"] == {
        "kind": "agent",
        "person": "p_luis",
        "tool": "claude-code",
    }
    assert doc["inbox"] == []
    [credential] = full.credentials.values()
    assert doc["keys"][credential.key]["key_class"] == "presence"
