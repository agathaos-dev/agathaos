"""End to end in Chromium: the inbox of 2026-10-29 at 1280x800 (phase 15, tasks 4 and 15).

That day Luis could not find the two task proposals he had to confirm: the
inbox sorted by severity, then age, and two older signals filled the first
screen. The built web app opens here on the inbox the node returned then
(`web/src/fixtures/inbox-tm_example-2026-10-29.json`, recorded from the
tm_example node), with the node's routes answered from that recording. The
count of what waits for an answer sits inside the first 800 pixels; narrowed
to it, the two signals come first (the node's order) and both proposals follow
within the next screen, one line each (record 0165).
"""

import json
import mimetypes
from pathlib import Path

import pytest
from playwright.sync_api import Playwright, Route

pytestmark = pytest.mark.e2e

ROOT = Path(__file__).resolve().parents[2]
RECORDED = ROOT / "web" / "src" / "fixtures" / "inbox-tm_example-2026-10-29.json"
ORIGIN = "http://localhost:7399"
TEAM = "tm_example"
PROPOSALS = [
    "Sign from a second computer: a node learns a passkey registered through another node",
    "Spec after the hosted MVP: open core, organizations and projects, managed service,"
    " Codex hooks, phases",
]


def test_what_waits_on_the_first_screen(web: Path, playwright: Playwright, tmp_path: Path) -> None:
    inbox = json.loads(RECORDED.read_text())
    answers = {
        "/api/web/session": {"signed_in": True, "expires_in": 2592000},
        "/api": {
            "node": "n_luis_mac",
            "version": "0",
            "teams": [TEAM],
            "persons": {TEAM: "p_luis"},
            "web": True,
        },
        f"/api/t/{TEAM}/inbox/p_luis": inbox,
    }

    def answer(route: Route) -> None:
        path = route.request.url.removeprefix(ORIGIN).split("#")[0].split("?")[0]
        if path in answers:
            route.fulfill(json=answers[path])
        elif path.startswith("/api"):
            route.fulfill(status=404, json={"detail": "not recorded"})
        else:
            file = web / (path.lstrip("/") or "index.html")
            file = file if file.is_file() else web / "index.html"
            kind = mimetypes.guess_type(file.name)[0] or "text/html"
            route.fulfill(body=file.read_bytes(), content_type=kind)

    browser = playwright.chromium.launch()
    try:
        page = browser.new_page(viewport={"width": 1280, "height": 800}, locale="en-US")
        page.route(f"{ORIGIN}/**", answer)
        page.goto(f"{ORIGIN}/#s=recorded")
        page.get_by_test_id("inbox-item").first.wait_for()
        page.screenshot(path=str(tmp_path / "inbox-1280x800.png"))
        answer_group = page.get_by_role("button", name="Answer or confirm 4")
        box = answer_group.bounding_box()
        assert box is not None and box["y"] + box["height"] <= 800
        answer_group.click()
        for title in PROPOSALS:
            line = page.get_by_test_id("item-ask").filter(has_text=title)
            box = line.bounding_box()
            assert box is not None, title
            assert box["y"] >= 0 and box["y"] + box["height"] <= 2 * 800, (title, box)
    finally:
        browser.close()
