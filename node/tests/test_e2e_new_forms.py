"""End to end in Chromium: a task and an initiative created from the Create page
(W1, moved off the Board by P15.25).

The founder registers the node's encryption key and drafts an initiative from the
CLI. The Board has no New button; Create, at the top of the sidebar, opens
`/create`, where a task drafts a `task.created` with a brief; the Sign page shows
it, the passkey signs it, and the Board shows the task, whose Task view shows the
brief. An initiative with a brief drafts `initiative.created` and an
`initiative.updated` on it; both are signed with one passkey prompt, and the
initiative's page shows its brief (decision 0133).
"""

import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from e2ekit import Cli, Device, sign_on_page
from playwright.sync_api import Page, Playwright, expect
from test_e2e_phase4 import found_team, state_doc

pytestmark = pytest.mark.e2e

BRIEF = "## Scope\n\nRetry with **backoff**.\n\n- three retries at most\n"
INITIATIVE_BRIEF = "Take **payments** reliably.\n"


def signed(cli: Cli, page: Page, *argv: str) -> str:
    short, url = cli.draft(*argv)
    assert short is not None
    page.goto(url)
    sign_on_page(page, short)
    return short


def drafted(page: Page, back_to: str) -> str:
    """The short id of the draft the Sign page was opened on, back to a Work view."""
    expect(page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}&back=%2Fboard"))
    query = parse_qs(urlsplit(page.url).query)
    [short], [back] = query["draft"], query["back"]
    assert back == back_to
    return short


def test_a_task_and_an_initiative_created_from_the_board(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    base = f"http://localhost:{cli.port}"
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        found_team(cli, page, tmp_path)
        signed(cli, page, "key", "register", "--encryption")
        signed(
            cli, page, "initiative", "create", "--title", "Phase 6", "--repo", "github.com/acme/api"
        )

        # The Board has no New button (P15.25): Create, in the sidebar, opens
        # its page, in place. A task.created draft carrying its brief.
        page.goto(base + "/board")
        expect(page.get_by_test_id("toolbar")).to_be_visible()
        expect(page.get_by_role("button", name=re.compile("New task"))).to_have_count(0)
        page.get_by_test_id("side-create").click()
        expect(page).to_have_url(re.compile(r"/create$"))
        expect(page.get_by_role("heading", level=1, name="Create")).to_be_visible()
        expect(page.get_by_text("The why: a goal with a brief")).to_be_visible()
        form = page.get_by_test_id("new-task")
        form.get_by_label("Title").fill("Retries")
        form.get_by_label("Brief (Markdown)").fill(BRIEF)
        form.get_by_role("button", name="Draft the task").click()
        short = drafted(page, "/board")
        card = page.locator(f'[data-testid="draft"][data-short="{short}"]')
        expect(card).to_have_attribute("data-type", "task.created")
        expect(card.get_by_test_id("content")).to_contain_text("three retries at most")
        sign_on_page(page, short)

        # The Board shows the task; its Task view shows the brief.
        page.get_by_role("link", name="Back to the Board").click()
        task_card = page.get_by_test_id("card").filter(has_text="Retries")
        expect(task_card).to_have_attribute("data-state", "open")
        task_card.get_by_role("link", name="Retries").click()
        shown = page.get_by_test_id("brief")
        expect(shown.get_by_role("heading", name="Scope")).to_be_visible()
        expect(shown.locator("strong")).to_have_text("backoff")
        expect(shown).to_contain_text("Written by someone")

        # An initiative with a brief: two drafts, signed in one batch.
        page.goto(base + "/create")
        page.get_by_role("radio", name=re.compile("^Initiative")).check()
        form = page.get_by_test_id("new-initiative")
        form.get_by_label("Title").fill("Payments")
        form.get_by_label("Repositories (host/path, one per line)").fill("github.com/acme/pay")
        form.get_by_label("Priority").fill("2")
        form.get_by_label(re.compile(r"^Brief \(Markdown, optional\)")).fill(INITIATIVE_BRIEF)
        form.get_by_role("button", name="Draft the initiative").click()
        drafted(page, "/board?view=initiatives")
        cards = page.get_by_test_id("draft")
        expect(cards).to_have_count(2)
        expect(cards.nth(0)).to_have_attribute("data-type", "initiative.created")
        expect(cards.nth(1)).to_have_attribute("data-type", "initiative.updated")
        for i in range(2):
            cards.nth(i).get_by_label("Include in one signature").check()
        page.get_by_role("button", name="Review and sign").click()
        expect(page.get_by_test_id("review-draft")).to_have_count(2)
        page.get_by_role("button", name="Sign with one passkey prompt").click()
        results = page.get_by_test_id("batch-result")
        expect(results).to_have_count(2)
        for i in range(2):
            expect(results.nth(i)).to_have_attribute("data-status", "valid")

        page.goto(base + "/board?view=initiatives")  # the Board shows only the board (P15.18)
        page.get_by_role("link", name="Payments").click()
        expect(page.get_by_test_id("brief")).to_contain_text("Take payments reliably.")
        expect(page.get_by_test_id("new-task")).to_be_visible()
    finally:
        browser.close()

    doc = state_doc(cli)
    [task] = [t for t, v in doc["tasks"].items() if v["title"] == "Retries"]
    assert doc["tasks"][task]["brief"]["event"] == task
    [payments] = [i for i, v in doc["initiatives"].items() if v["title"] == "Payments"]
    assert doc["initiatives"][payments]["repos"] == ["github.com/acme/pay"]
    assert doc["initiatives"][payments]["priority"] == 2
    assert "brief" in doc["initiatives"][payments]
    assert doc["invalid_by_authority"] == []
