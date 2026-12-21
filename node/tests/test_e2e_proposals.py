"""End to end in Chromium: an agent proposes a task over MCP, and the person
confirms it from the inbox, ending with a signed `task.created`.

On 2026-11-01 Luis could not find a task proposal in the inbox and used
`agatha task create --from-proposal` instead: a filter kept in the browser from
an earlier visit hid it, and nothing on the page said so. The inbox now says how
many items a filter hides and that it was kept, next to Clear filters. The agent
is a real `agatha mcp` process (`mcp_agent`, test_e2e_phase4.py); the person
works in the web app the node serves and signs with Chromium's virtual
authenticator.
"""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from e2ekit import Cli, Device, sign_on_page
from playwright.sync_api import Playwright, expect
from test_e2e_briefs import signed
from test_e2e_phase4 import found_team, linked_repo, mcp_agent, open_inbox, state_doc

pytestmark = pytest.mark.e2e

FIRST = "P15.18 Read APIs for Settings' read-only sections"
TITLE = 'P15.18 Board laid out like Shortcut\'s, and "Your queue" shown once'


def test_task_proposed_via_mcp_is_confirmed_from_the_inbox(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        found_team(cli, page, tmp_path)
        # The brief of the proposal is encrypted for the initiative's readers.
        signed(cli, page, "key", "register", "--encryption")
        signed(
            cli,
            page,
            "initiative",
            "create",
            "--title",
            "Phase 15",
            "--repo",
            "github.com/acme/api",
        )
        [initiative] = state_doc(cli)["initiatives"]
        repo = linked_repo(cli, tmp_path)

        # As on 2026-11-01: one proposal with a brief, then one without.
        with mcp_agent(cli, repo, tmp_path) as agent:
            first = agent.call(
                "agatha_propose_task",
                initiative=initiative,
                title=FIRST,
                brief="## Scope\n- Read APIs.",
            )["id"]
            second = agent.call("agatha_propose_task", initiative=initiative, title=TITLE)["id"]

        open_inbox(cli, page)
        for proposal, title in ((first, FIRST), (second, TITLE)):
            item = page.locator(f'[data-testid="inbox-item"][data-subject="{proposal[7:15]}"]')
            expect(item).to_contain_text(title)
            item.get_by_role("button", name="Create task").click()
            item.get_by_role("button", name="Continue to sign").click()
            expect(page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}$"))
            [created] = parse_qs(urlsplit(page.url).query)["draft"]
            sign_on_page(page, created)
            if proposal == first:
                # A filter this browser kept from an earlier visit.
                page.evaluate(
                    "f => localStorage.setItem('agatha.inbox.filter', f)",
                    json.dumps({"group": "sign", "team": "all", "initiative": "all"}),
                )
            page.get_by_role("link", name="Inbox").click()
            if proposal == first:
                expect(page.get_by_test_id("inbox-item")).to_have_count(0)
                expect(page.get_by_test_id("filtered")).to_contain_text(
                    "These filters were kept from your last visit."
                )
                page.get_by_role("button", name="Clear filters").click()
        expect(page.locator('[data-kind="task_proposal"]')).to_have_count(0)
    finally:
        browser.close()

    doc = state_doc(cli)
    for proposal, title in ((first, FIRST), (second, TITLE)):
        taken = doc["task_proposals"][proposal]
        assert taken["state"] == "accepted"
        assert doc["tasks"][taken["task"]]["title"] == title
    assert not [i for i in doc["inbox"] if i["kind"] == "task_proposal"]
