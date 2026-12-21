"""End to end in Chromium: three drafts signed with one passkey prompt (phase 6, T2).

The CLI drafts an initiative and two tasks. On the Sign page the founder checks
the last task, which checks the two drafts before it, reviews the three in
signing order and signs them with one passkey prompt: the virtual
authenticator's sign count rises by exactly one (Chrome DevTools Protocol
`WebAuthn.getCredentials` returns `credentials`, each with `signCount`:
https://chromedevtools.github.io/devtools-protocol/tot/WebAuthn/, checked
against `pdl/domains/WebAuthn.pdl` of ChromeDevTools/devtools-protocol).
`/state` shows the initiative and both tasks; every stored event carries the
batch scheme and the same `batch`; and each event is valid alone in a fresh store
that holds only its own history (SPEC section 3, "Batch signatures"; decisions
0106 and 0113; phase 6 acceptance "One passkey assertion signs a reviewed batch
of drafts, and each event verifies alone").
"""

from pathlib import Path
from typing import Any

import pytest
from agatha_core.store import SQLiteEventStore
from agatha_core.validate import Status
from agatha_node.config import Home
from agatha_node.team import TeamNode
from e2ekit import Cli, Device
from playwright.sync_api import Locator, Playwright, expect
from test_e2e_phase4 import TEAM, found_team, state_doc

pytestmark = pytest.mark.e2e

SELECT = "Include in one signature"


def history(events: dict[str, dict[str, Any]], event_id: str) -> set[str]:
    """The ids of an event's ancestors: its causal history."""
    seen: set[str] = set()
    todo = list(events[event_id]["parents"])
    while todo:
        parent = todo.pop()
        if parent not in seen:
            seen.add(parent)
            todo.extend(events[parent]["parents"])
    return seen


def test_three_drafts_with_one_passkey_prompt_in_chromium(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    browser = playwright.chromium.launch()
    try:
        device = Device(browser)
        page = device.page
        found_team(cli, page, tmp_path)
        initiative, _ = cli.draft(
            "initiative", "create", "--title", "Phase 6", "--repo", "github.com/acme/api"
        )
        assert initiative is not None
        first, _ = cli.draft("task", "create", "--initiative", initiative, "--title", "Batch API")
        second, url = cli.draft(
            "task", "create", "--initiative", initiative, "--title", "Sign page"
        )
        shorts = [initiative, first, second]
        page.goto(url)
        cards = page.get_by_test_id("draft")
        expect(cards).to_have_count(3)
        [credential] = device.credentials()
        before = credential["signCount"]

        # Checking the last task checks the initiative it needs, not the other task.
        def box(short: str | None) -> Locator:
            return page.locator(f'[data-testid="draft"][data-short="{short}"]').get_by_label(SELECT)

        box(second).check()
        expect(box(initiative)).to_be_checked()
        expect(box(first)).not_to_be_checked()
        expect(page.get_by_test_id("batch-count")).to_have_text("2 drafts, one passkey prompt")
        box(first).check()
        for short in shorts:
            expect(box(short)).to_be_checked()
        expect(page.get_by_test_id("batch-count")).to_have_text("3 drafts, one passkey prompt")

        # The review lists every draft in signing order before the one prompt.
        page.get_by_role("button", name="Review and sign").click()
        reviewed = page.get_by_test_id("review-draft")
        expect(reviewed).to_have_count(3)
        for i, (short, type_) in enumerate(
            zip(shorts, ["initiative.created", "task.created", "task.created"], strict=True)
        ):
            expect(reviewed.nth(i)).to_have_attribute("data-short", short)
            expect(reviewed.nth(i)).to_have_attribute("data-type", type_)
        expect(reviewed.nth(0)).to_contain_text("Phase 6")
        expect(reviewed.nth(1)).to_contain_text("Batch API")
        expect(reviewed.nth(2)).to_contain_text("Sign page")
        assert device.credentials()[0]["signCount"] == before  # no prompt yet

        page.get_by_role("button", name="Sign with one passkey prompt").click()
        # The results of the visit: the founder's drafts signed before, then these three.
        results = page.get_by_test_id("batch-result")
        expect(results).to_have_count(6)
        for short in shorts:
            line = page.locator(f'[data-testid="batch-result"][data-short="{short}"]')
            expect(line.get_by_test_id("result-text")).to_have_text(
                f"Draft {short} signed and recorded."
            )
        expect(results.nth(3)).to_contain_text("Starts the initiative «Phase 6».")
        expect(page.get_by_test_id("empty")).to_have_text(
            "Nothing pending. Agatha is still watching."
        )
        [credential] = device.credentials()
        assert credential["signCount"] == before + 1
    finally:
        browser.close()

    state = state_doc(cli)
    [(initiative_id, created)] = state["initiatives"].items()
    assert created["title"] == "Phase 6"
    assert sorted(state["tasks"][t]["title"] for t in created["tasks"]) == [
        "Batch API",
        "Sign page",
    ]
    assert state["invalid_by_authority"] == []

    with TeamNode(Home(cli.home), TEAM) as node:
        rows = list(node.store.rows())
    assert all(r.status is Status.VALID for r in rows)
    events = {r.id: r.event for r in rows if r.id is not None and r.event is not None}
    batched = ("initiative.created", "task.created")
    signed = [i for i, e in events.items() if e["type"] in batched]
    assert len(signed) == 3 and signed[0] == initiative_id
    assert [events[i]["id"][7:15] for i in signed] == shorts
    signatures = [events[i]["signature"] for i in signed]
    assert {s["scheme"] for s in signatures} == {"webauthn-es256-batch"}
    assert all(s == signatures[0] for s in signatures)
    assert signatures[0]["batch"] == sorted(signed)

    # Each event verifies alone: a fresh store with only its causal history.
    assert signed[1] not in history(events, signed[0])
    assert signed[2] not in history(events, signed[1])
    order = [r.id for r in rows]
    for event_id in signed:
        own = history(events, event_id)
        fresh = SQLiteEventStore(":memory:")
        for ancestor in sorted(own, key=order.index):
            assert fresh.append(events[ancestor]).status is Status.VALID
        result = fresh.append(events[event_id])
        assert result.status is Status.VALID, result
        assert {r.id for r in fresh.rows()} == own | {event_id}
