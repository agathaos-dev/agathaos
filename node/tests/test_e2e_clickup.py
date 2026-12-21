"""End to end in Chromium: ClickUp tasks picked in Settings, signed, on the Board
(docs/decisions/0188).

The founder registers the node's encryption key and creates an initiative; the
node holds a ClickUp token. In Settings > Integrations the picker opens the only
workspace and space, the founder picks a list, chooses a task and a subtask
(which names its parent), and imports them. The Sign page signs the two
acceptances with one passkey prompt, and both tasks are on the Board. ClickUp is
the fixture workspace served on loopback (`clickupkit`), never the live API.
"""

from pathlib import Path

import pytest
from agatha_node.clickup import API_ENV, set_token
from agatha_node.config import Home
from clickupkit import TOKEN, Workspace
from e2ekit import Cli, Device
from playwright.sync_api import Playwright, expect
from test_e2e_briefs import signed
from test_e2e_phase4 import TEAM, found_team, state_doc

pytestmark = pytest.mark.e2e


def test_clickup_tasks_picked_imported_signed_and_on_the_board(
    served: Cli, playwright: Playwright, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli = served
    workspace = Workspace()
    browser = playwright.chromium.launch()
    try:
        with workspace.serve() as url:
            monkeypatch.setenv(API_ENV, url)
            page = Device(browser).page
            found_team(cli, page, tmp_path)
            signed(cli, page, "key", "register", "--encryption")
            signed(cli, page, "initiative", "create", "--title", "Phase 7",
                   "--repo", "github.com/acme/api")  # fmt: skip
            set_token(Home(cli.home), TEAM, TOKEN)

            page.goto(f"http://localhost:{cli.port}/board")
            page.get_by_role("link", name="Settings").click()
            page.get_by_role("link", name="Integrations").click()
            picker = page.get_by_test_id("clickup")
            expect(picker.get_by_test_id("clickup-configured")).to_be_visible()
            expect(picker).not_to_contain_text(TOKEN)
            # One workspace and one space: both chosen; the list is the person's pick.
            picker.get_by_role("combobox", name="List").select_option("5001")
            rows = picker.get_by_test_id("clickup-task")
            expect(rows).to_have_count(3)
            subtask = rows.filter(has_text="Tests for passkey sign-in")
            parent = subtask.get_by_test_id("parent")
            expect(parent).to_have_text(" Subtask of Sign in with passkeys")
            picker.get_by_role("checkbox", name="Choose Sign in with passkeys").check()
            picker.get_by_role("checkbox", name="Choose Tests for passkey sign-in").check()
            expect(picker.get_by_test_id("clickup-selected")).to_have_text("Selected: 2.")
            picker.get_by_role("button", name="Import and sign").click()

            # The Sign page: the two acceptances, signed with one passkey prompt.
            expect(page.get_by_test_id("from-inbox")).to_contain_text("Integrations")
            page.get_by_role("button", name="Sign these 2 together").click()
            review = page.get_by_test_id("batch-review")
            expect(review.get_by_test_id("review-draft")).to_have_count(2)
            review.get_by_role("button", name="Sign with one passkey prompt").click()
            results = page.locator('[data-testid="batch-result"][data-status="valid"]')
            expect(results).to_have_count(2)

            # Both tasks are on the Board; the picker shows them imported.
            page.get_by_role("link", name="Work").click()
            board = page.get_by_test_id("board")
            open_column = board.locator('[data-testid="column"][data-state="open"]')
            expect(open_column.get_by_test_id("card").get_by_role("link")).to_have_text(
                ["Sign in with passkeys", "Tests for passkey sign-in"], ignore_case=False
            )
            page.goto(f"http://localhost:{cli.port}/settings/integrations")
            picker.get_by_role("combobox", name="List").select_option("5001")
            expect(picker.get_by_test_id("imported")).to_have_count(2)
    finally:
        browser.close()

    doc = state_doc(cli)
    titles = sorted(t["title"] for t in doc["tasks"].values())
    assert titles == ["Sign in with passkeys", "Tests for passkey sign-in"]
    assert all(p["state"] == "accepted" for p in doc["task_proposals"].values())
    assert doc["invalid_by_authority"] == []
