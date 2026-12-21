"""End to end in Chromium: Get started, from an empty node to a first signed
decision (P15.5 acceptance, criterion 1).

`agatha init` leaves an empty node; `agatha open start` prints the one link the
person needs. Everything else happens in the web app with a virtual
authenticator, except the commands Get started shows, which the test runs as
shown (with `--path`, since it cannot `cd` into the checkout): linking the
checkout and starting the agent session. The agent's proposal comes through the
node's agent route, as an agent's MCP call would send it.

1. The organization, from the Name the id follows; its passkey on the Register
   page, its founding drafts on the Sign page, and back to Get started.
2. The project with its repository, a new log.
3. The checkout, linked with the command the page shows; the page sees it.
4. The passkey step is done already: the founder's passkey signs in the project.
5. A first initiative and task from the page, then the session command; the page
   sees the session in the log.
6. The agent proposes a decision; the person opens it from Get started and signs.
"""

import re
import subprocess
from pathlib import Path

import httpx2
import pytest
from agatha_node.config import Home
from e2ekit import Cli, Device, serving, sign_every_draft
from nodekit import bare_remote
from playwright.sync_api import Locator, Page, Playwright, expect

pytestmark = pytest.mark.e2e

ORG = "org_acme"
PROJECT = "tm_payments"
REPO = "github.com/acme/pay"


def step(page: Page, name: str) -> Locator:
    return page.locator(f'[data-testid="start-step"][data-step="{name}"]')


def current(page: Page, name: str) -> None:
    expect(step(page, name)).to_have_attribute("aria-current", "step", timeout=15_000)


def back_to_start(page: Page) -> None:
    page.get_by_role("link", name="Back to Get started").click()
    expect(page).to_have_url(re.compile(r"/start$"))


def test_an_empty_node_to_a_first_signed_decision_in_chromium(
    tmp_path: Path, web: Path, playwright: Playwright, request: pytest.FixtureRequest
) -> None:
    home = Home(tmp_path / "h")
    home.init("n_luis_mac")
    checkout = tmp_path / "pay"
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    with serving([home], web, request) as [cli]:
        run(cli, playwright, tmp_path, checkout)


def run(cli: Cli, playwright: Playwright, tmp_path: Path, checkout: Path) -> None:
    out = cli("open", "start", "--port", str(cli.port), "--no-open")
    url = re.search(r"http://localhost:\d+/start#s=[A-Za-z0-9_-]+", out)
    assert url is not None, out
    browser = playwright.chromium.launch()
    try:
        device = Device(browser)
        page = device.page
        page.goto(url.group(0))
        expect(page.get_by_test_id("start-progress")).to_have_text("Step 1 of 6")
        current(page, "organization")

        # 1. The organization; its id follows the name.
        form = page.get_by_test_id("start-organization")
        form.get_by_label("Name").fill("Acme")
        expect(form.get_by_label("Organization id (org_…)")).to_have_value(ORG)
        form.get_by_label("Your person id (p_…)").fill("p_luis")
        form.get_by_label("Empty git repository for the organization log").fill(
            bare_remote(tmp_path / "org.git")
        )
        form.get_by_role("button", name="Draft the organization").click()
        expect(page).to_have_url(re.compile(r"/register\?back=%2Fstart$"))
        page.get_by_role("button", name="Create passkey").click()
        page.get_by_role("button", name="Sign project creation").click()
        expect(page.get_by_test_id("founded")).to_contain_text(ORG)
        page.get_by_role("link", name="Continue to the drafts").click()
        expect(page).to_have_url(re.compile(r"/sign\?back=%2Fstart$"))
        assert sign_every_draft(page)  # the founder's roles and this computer's key
        back_to_start(page)
        expect(step(page, "organization")).to_have_attribute("data-state", "done")
        current(page, "project")

        # 2. The project, a new log with its repository.
        form = page.get_by_test_id("start-project")
        form.get_by_label("Project name").fill("Payments")
        form.get_by_label("Repositories (host/path, one per line)").fill(REPO)
        form.get_by_label("Empty git repository for the project log").fill(
            bare_remote(tmp_path / "pay.git")
        )
        form.get_by_role("button", name="Draft the project").click()
        expect(page).to_have_url(re.compile(r"/sign\?back=%2Fstart$"))
        assert "project.created" in sign_every_draft(page)
        back_to_start(page)
        current(page, "repository")
        # 4. The passkey that founded the organization signs in the project log.
        expect(step(page, "passkey")).to_have_attribute("data-state", "done")

        # 3. The checkout, linked with the command shown.
        command = step(page, "repository").get_by_test_id("command").locator("code")
        expect(command).to_have_text(f"agatha repo link --team {PROJECT} --repo {REPO}")
        cli(*command.inner_text().split()[1:], "--path", str(checkout))
        current(page, "session")  # the page polls the node

        # 5. A first initiative and task from the page, then the agent session.
        session = step(page, "session")
        expect(session).to_contain_text("First create a task")
        session.get_by_text("New initiative").click()
        form = session.get_by_test_id("new-initiative")
        form.get_by_label("Title").fill("Payments v1")
        form.get_by_label("Repositories (host/path, one per line)").fill(REPO)
        form.get_by_role("button", name="Draft the initiative").click()
        assert sign_every_draft(page) == ["initiative.created"]
        back_to_start(page)
        session.get_by_text("New task").click()
        form = session.get_by_test_id("new-task")
        form.get_by_label("Title").fill("Retry webhooks")
        form.get_by_role("button", name="Draft the task").click()
        assert sign_every_draft(page) == ["task.created"]
        back_to_start(page)
        command = session.get_by_test_id("command").locator("code")
        expect(command).to_contain_text(f"agatha session start --team {PROJECT} --task sha256:")
        expect(session.get_by_role("status")).to_have_text(
            "Waiting for the session to appear in the log…"
        )
        cli(*command.inner_text().split()[1:], "--path", str(checkout))
        current(page, "decision")
        expect(session).to_have_attribute("data-state", "done")

        # 6. The agent proposes; the person opens it from Get started and signs it.
        token = Home(cli.home).load().api_token
        response = httpx2.post(
            f"http://127.0.0.1:{cli.port}/api/t/{PROJECT}/agent/events",
            json={
                "type": "decision.proposed",
                "actor": {"kind": "agent", "tool": "claude-code"},
                "data": {
                    "subject": "Retry webhooks with backoff",
                    "alternatives": [
                        {"id": "exp", "title": "Exponential"},
                        {"id": "fixed", "title": "Fixed"},
                    ],
                    "recommended": "exp",
                    "scope": "team",
                    "anchors": [],
                },
            },
            headers={"Authorization": f"Bearer {token}"},
            timeout=5,
        )
        assert response.status_code == 201, response.text
        decision = step(page, "decision")
        expect(decision).to_have_attribute("data-state", "waiting", timeout=15_000)
        decision.get_by_role("link", name="Open the inbox").click()
        expect(page.get_by_role("heading", level=1)).to_have_text("Retry webhooks with backoff")
        page.get_by_role("button", name="Sign: Exponential (recommended)").click()
        expect(page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}&back="))
        assert sign_every_draft(page) == ["decision.signed"]
        page.get_by_role("link", name="Back to the decision").click()
        expect(page.get_by_test_id("state")).to_have_text("Signed")
        # The first run is finished: Get started leaves the navigation (P15.16).
        expect(page.get_by_role("link", name="Get started")).to_have_count(0)
        page.goto(f"http://localhost:{cli.port}/start")
        expect(page.get_by_test_id("start-finished")).to_contain_text("All set")
        expect(page.locator('[data-testid="start-step"][data-state="done"]')).to_have_count(6)
    finally:
        browser.close()
