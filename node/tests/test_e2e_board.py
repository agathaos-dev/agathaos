"""End to end in Chromium: the Board and the History from a real node (phase 6, T5a).

The founder creates an initiative and two tasks through the CLI and the Sign
page. An agent starts a session on one of them and records an attempt on a
file (seeded through the test kit as the node's agent actor). On the Board the
tasks sit in the columns core computed; dragging a card onto Done changes
nothing, in the page or in the log (phase 6 acceptance: no control moves a task
to done by hand). The card opens the Task view, whose file anchor opens that
file's History, which links the attempt back to its task (decision 0109).
"""

from pathlib import Path
from urllib.parse import quote

import pytest
from e2ekit import Cli, Device, seed, sign_on_page
from playwright.sync_api import Playwright, expect
from test_e2e_gates import signed_from_cli
from test_e2e_phase4 import TEAM, found_team, state_doc

pytestmark = pytest.mark.e2e

REPO = "github.com/acme/api"
SHA = "c3" * 20
FILE = {"kind": "file", "repo": REPO, "path": "src/pay.py", "commit": SHA, "line": 7}
AGENT = {"kind": "agent", "person": "p_luis", "tool": "claude-code"}


def test_board_and_history_from_a_real_node_in_chromium(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    port = cli.port
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        found_team(cli, page, tmp_path)
        signed_from_cli(cli, page, "initiative", "create", "--title", "Phase 6", "--repo", REPO)
        [initiative] = state_doc(cli)["initiatives"]
        signed_from_cli(cli, page, "task", "create", "--initiative", initiative,
                        "--title", "Board view")  # fmt: skip
        signed_from_cli(cli, page, "task", "create", "--initiative", initiative,
                        "--title", "History view")  # fmt: skip
        tasks = {doc["title"]: task for task, doc in state_doc(cli)["tasks"].items()}
        session = seed(
            cli, TEAM, "session.started", AGENT, {"task": tasks["History view"], "trace_level": 2}
        )
        seed(
            cli,
            TEAM,
            "attempt.recorded",
            AGENT,
            {"session": session, "result": "discarded", "anchors": [FILE], "note": "too slow"},
        )

        # The Board: each task in the column of its computed state.
        page.get_by_role("link", name="Work").click()
        board = page.get_by_test_id("board")
        open_column = board.locator('[data-testid="column"][data-state="open"]')
        working = board.locator('[data-testid="column"][data-state="in_progress"]')
        done = board.locator('[data-testid="column"][data-state="done"]')
        expect(open_column.get_by_test_id("card").get_by_role("link")).to_have_text(["Board view"])
        card = working.get_by_test_id("card")
        expect(card).to_have_count(1)
        expect(card.get_by_role("link")).to_have_text("History view")
        expect(page.get_by_role("combobox", name="Initiative")).to_contain_text(
            "Phase 6 · In progress"
        )
        # Like Shortcut's (P15.18): each column scrolls on its own; the queue is not here.
        expect(working.get_by_test_id("column-scroll")).to_have_count(1)
        expect(page.get_by_test_id("queue")).to_have_count(0)

        # No control moves a task: no button on the board, nothing draggable; a
        # drag onto Done moves nothing.
        events = state_doc(cli)["events"]
        expect(board.get_by_role("button")).to_have_count(0)
        expect(page.locator("[draggable]")).to_have_count(0)
        card.drag_to(done)
        expect(done.get_by_test_id("card")).to_have_count(0)
        expect(working.get_by_test_id("card")).to_have_count(1)
        assert state_doc(cli)["events"] == events
        page.reload()
        expect(working.get_by_test_id("card")).to_have_count(1)

        # The card opens the Task view; its file anchor opens the file's History.
        card.get_by_role("link", name="History view").click()
        expect(page.get_by_role("heading", level=1, name="History view")).to_be_visible()
        # The card carries the Board it came from (P15.19): the page links back to it.
        expect(page).to_have_url(
            f"http://localhost:{port}/t/{TEAM}/tasks/{quote(tasks['History view'], safe='')}"
            "?from=%2Fboard"
        )
        expect(page.get_by_test_id("back")).to_have_attribute("href", "/board")
        anchor = page.get_by_test_id("anchors").get_by_role(
            "link", name=f"file {REPO} src/pay.py @{SHA[:8]}"
        )
        anchor.click()
        history = page.get_by_test_id("history")
        expect(history.get_by_role("heading", level=2)).to_have_text(
            f"History of file {REPO} src/pay.py"
        )
        shown = history.get_by_test_id("event")
        expect(shown).to_have_count(1)
        expect(shown).to_have_attribute("data-type", "attempt.recorded")
        expect(shown).to_contain_text("discarded: too slow")
        expect(shown.get_by_test_id("matched")).to_have_text(f"Anchored at src/pay.py:7 @{SHA[:8]}")
        shown.get_by_role("link", name="Task: History view").click()
        expect(page.get_by_role("heading", level=1, name="History view")).to_be_visible()

        # A browser without a session (decision ec1fecee): `agatha open` prints a link
        # to the Board, or to a task, that lands there and signs that browser in.
        tab = browser.new_context(locale="en-US").new_page()
        tab.goto(f"http://localhost:{port}/board")
        expect(tab.get_by_test_id("auth")).to_contain_text("agatha open board")
        out = cli("open", "board", "--port", str(port), "--no-open")
        tab.goto(out.split(" at ", 1)[1].split()[0])
        expect(tab.get_by_test_id("board").get_by_test_id("card")).to_have_count(2)
        expect(tab).to_have_url(f"http://localhost:{port}/board")  # the code left the URL
        # Signed in once: another tab of that browser needs no link.
        second = tab.context.new_page()
        second.goto(f"http://localhost:{port}/board")
        expect(second.get_by_test_id("board").get_by_test_id("card")).to_have_count(2)
        out = cli("open", tasks["Board view"][7:15], "--port", str(port), "--no-open")
        other = browser.new_context(locale="en-US").new_page()
        other.goto(out.split(" at ", 1)[1].split()[0])
        expect(other.get_by_role("heading", level=1, name="Board view")).to_be_visible()
    finally:
        browser.close()

    doc = state_doc(cli)
    assert doc["tasks"][tasks["Board view"]]["state"] == "open"
    assert doc["tasks"][tasks["History view"]]["state"] == "in_progress"
    assert doc["sessions"][session]["attempts"] == 1
    assert doc["invalid_by_authority"] == []


def test_dragging_the_queue_on_the_board_confirms_a_new_order_with_the_passkey(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    """Phase 6, T6: the node proposes the person's queue; on the Board the person drags
    a task to the top and confirms; the Sign page signs `queue.confirmed` with the
    passkey. The order changes, no task changes column (decision 0116)."""
    cli = served
    browser = playwright.chromium.launch()
    try:
        page = Device(browser).page
        found_team(cli, page, tmp_path)
        signed_from_cli(cli, page, "initiative", "create", "--title", "Phase 6", "--repo", REPO)
        [initiative] = state_doc(cli)["initiatives"]
        for title in ("Queues", "Board", "Shortcut"):
            signed_from_cli(cli, page, "task", "create", "--initiative", initiative,
                            "--title", title)  # fmt: skip
        assert cli("queue", "propose").startswith("proposed ")
        tasks = {doc["title"]: task for task, doc in state_doc(cli)["tasks"].items()}
        states = {t: doc["state"] for t, doc in state_doc(cli)["tasks"].items()}

        page.get_by_role("link", name="Work").click()
        # The queue shows in Next and queue only, not on the Board (P15.18).
        expect(page.get_by_test_id("board")).to_be_visible()
        expect(page.get_by_test_id("queue")).to_have_count(0)
        # The Inbox links to Next and queue instead of confirming there (P15.24).
        page.get_by_test_id("nav-inbox").click()
        proposal = page.locator('[data-testid="inbox-item"][data-kind="queue_proposal"]')
        expect(proposal.get_by_role("button", name="Confirm this order")).to_have_count(0)
        proposal.get_by_role("link", name="Reorder and confirm in Next and queue").click()
        queue = page.get_by_test_id("queue")
        rows = queue.get_by_test_id("queued")
        expect(rows.locator(".queue-title")).to_have_text(["Queues", "Board", "Shortcut"])
        rows.nth(2).drag_to(rows.nth(0))
        expect(rows.locator(".queue-title")).to_have_text(["Shortcut", "Queues", "Board"])
        queue.get_by_role("button", name="Confirm this order").click()

        # The Sign page shows the order by title, then the passkey signs it.
        draft = page.locator('[data-testid="draft"]')
        expect(draft).to_contain_text("Confirm queue")
        expect(draft).to_contain_text("Shortcut, Queues, Board")
        short = draft.get_attribute("data-short")
        assert short is not None
        sign_on_page(page, short)
        page.get_by_role("link", name="Back to Next and queue").click()
        # Back in Next and queue: the next task first, the whole queue under it.
        expect(page.get_by_test_id("next").get_by_role("link")).to_have_text("Shortcut")
        expect(page.get_by_test_id("confirmed-queue").locator("a")).to_have_text(
            ["Shortcut", "Queues", "Board"]
        )
    finally:
        browser.close()

    doc = state_doc(cli)
    assert doc["queues"]["p_luis"]["tasks"] == [tasks[t] for t in ("Shortcut", "Queues", "Board")]
    assert {t: d["state"] for t, d in doc["tasks"].items()} == states
    assert doc["invalid_by_authority"] == []
