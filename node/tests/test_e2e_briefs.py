"""End to end in Chromium: a task's brief in the Task view, edited from the page (phase 6, T5b).

The founder registers the node's encryption key, the CLI drafts an initiative,
an agent proposes a decision that the founder signs, and the CLI drafts a task
with a brief (`--brief-file`) that implements it. The Task view shows the brief,
rendered from Markdown with who wrote it, and the decision with its chosen
alternative and implementation. Editing the brief from the page makes a
`task.updated` draft that carries the new brief; the Sign page shows it, the
passkey signs it, and the Task view shows the new brief. The Decision view
lists the task under its implementation (decision 0121).
"""

import re
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import pytest
from e2ekit import Cli, Device, seed, sign_on_page
from playwright.sync_api import Page, Playwright, expect
from test_e2e_phase4 import TEAM, found_team, state_doc

pytestmark = pytest.mark.e2e

BRIEF = "## Scope\n\nRetry with **backoff**.\n\n- three retries at most\n"
NEW_BRIEF = "## Scope\n\nRetry with **backoff** and jitter.\n\n- five retries at most\n"


def signed(cli: Cli, page: Page, *argv: str) -> str:
    """Run a CLI draft command and sign its draft on the page it links; its short id."""
    short, url = cli.draft(*argv)
    assert short is not None
    page.goto(url)
    sign_on_page(page, short)
    return short


def test_a_brief_shown_edited_and_signed_in_chromium(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    base = f"http://localhost:{cli.port}"
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        found_team(cli, page, tmp_path)
        signed(cli, page, "key", "register", "--encryption")
        initiative = signed(
            cli, page, "initiative", "create", "--title", "Phase 6", "--repo", "github.com/acme/api"
        )
        decision = seed(
            cli,
            TEAM,
            "decision.proposed",
            {"kind": "agent", "tool": "claude-code"},
            {
                "subject": "Backoff",
                "alternatives": ["exponential", "fixed"],
                "recommended": 0,
                "scope": "team",
                "anchors": [],
            },
        )
        signed(cli, page, "decision", "sign", decision[7:15], "--choice", "0")
        brief = tmp_path / "brief.md"
        brief.write_text(BRIEF)
        signed(
            cli, page, "task", "create", "--initiative", initiative, "--title", "Retries",
            "--brief-file", str(brief), "--implements", decision[7:15],
        )  # fmt: skip
        [task] = [t for t, v in state_doc(cli)["tasks"].items() if v["title"] == "Retries"]

        # The Task view shows the brief, who wrote it, and the decision it implements.
        task_path = f"/t/{TEAM}/tasks/{quote(task, safe='')}"
        page.goto(base + task_path)
        shown = page.get_by_test_id("brief")
        expect(shown.get_by_role("heading", name="Scope")).to_be_visible()
        expect(shown.locator("strong")).to_have_text("backoff")
        expect(shown).to_contain_text("three retries at most")
        expect(shown).to_contain_text("Written by someone")
        implemented = page.get_by_test_id("implemented")
        expect(implemented).to_have_attribute("data-implementation", "pending")
        expect(implemented.get_by_role("link", name="Backoff")).to_be_visible()
        expect(implemented).to_contain_text("Signed · exponential")

        # Editing the brief from the page makes a draft that carries the new brief.
        page.get_by_text("Edit the title, brief or decisions").click()
        page.get_by_label("Brief (Markdown)").fill(NEW_BRIEF)
        page.get_by_role("button", name="Draft the update").click()
        expect(page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}&back="))
        query = parse_qs(urlsplit(page.url).query)
        [short], [back] = query["draft"], query["back"]
        assert back == task_path
        card = page.locator(f'[data-testid="draft"][data-short="{short}"]')
        expect(card).to_have_attribute("data-type", "task.updated")
        expect(card.get_by_test_id("content")).to_contain_text("five retries at most")

        # After signing, the view shows the new brief.
        sign_on_page(page, short)
        page.get_by_role("link", name="Back to the task").click()
        expect(page).to_have_url(base + task_path)
        shown = page.get_by_test_id("brief")
        expect(shown).to_contain_text("five retries at most")
        expect(shown).not_to_contain_text("three retries")
        expect(page.get_by_test_id("entry").last).to_contain_text("Task updated")

        # The Decision view lists the task under its implementation.
        page.get_by_test_id("implemented").get_by_role("link", name="Backoff").click()
        expect(page.get_by_test_id("implementation")).to_have_text("Pending")
        expect(page.get_by_test_id("implemented-by")).to_contain_text("Retries")
    finally:
        browser.close()

    doc = state_doc(cli)
    assert doc["tasks"][task]["brief"]["event"][7:15] == short
    assert doc["tasks"][task]["implements"] == [decision]
    assert doc["decisions"][decision]["implemented_by"] == [task]
    assert doc["invalid_by_authority"] == []
