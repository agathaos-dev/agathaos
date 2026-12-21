"""End to end in Chromium: a second person signs from their own node (pilot B1).

Three node homes, each served on a port of its own, share one log remote: Luis's
Mac, Ana's computer and Luis's second computer. Every port is one of the team's
`webauthn_origins` (fixed in `team.created`), as `localhost:7340` is on each
real machine. Each person's device is a browser context with its own virtual
authenticator.

1. Luis founds the team on his Mac, registers its encryption key and drafts a
   task with an encrypted brief.
2. Ana joins from her node, which says she is not a member, holds no role and
   has no passkey. `agatha key request --presence` opens her own node, which
   creates her passkey and shows the request token and its fingerprint.
3. Luis adds her, grants her a role and registers her passkey from the token
   (`agatha key register --presence`). His node prints the same fingerprint,
   and so does the Sign page. Each access event is signed alone, as SPEC section
   3 requires.
4. After sync, Ana's node signs her node and encryption keys with her passkey.
   Once Luis's node wraps the initiative's key for her, she reads the brief
   through `agatha_task_context`.
5. Luis's second computer joins with an empty credential map. It signs its node
   key with the Mac's passkey, which it learns from the log (decision 0130).
"""

import re
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx2
import pytest
from agatha_core.validate import Status
from agatha_node.api import create_app
from agatha_node.config import Home
from agatha_node.gateway import Gateway
from agatha_node.mcp_server import build_server
from agatha_node.team import TeamNode
from e2ekit import Cli, Device, serving, sign_on_page
from fastapi.testclient import TestClient
from nodekit import bare_remote
from playwright.sync_api import Page, Playwright, expect
from test_task_context import call

pytestmark = pytest.mark.e2e

TEAM = "tm_acme"
BRIEF = "## Scope\n\nRetry with **backoff**.\n\n- three retries at most\n"
NODES = ("n_luis_mac", "n_ana_mac", "n_luis_air")


@pytest.fixture
def nodes(tmp_path: Path, web: Path, request: pytest.FixtureRequest) -> Iterator[list[Cli]]:
    homes = []
    for name in NODES:
        home = Home(tmp_path / name)
        home.init(name)
        homes.append(home)
    with serving(homes, web, request) as clis:
        yield clis


def doc_of(cli: Cli) -> dict[str, Any]:
    with TeamNode(Home(cli.home), TEAM) as node:
        doc: dict[str, Any] = node.state().doc
    return doc


def sign_all(page: Page, url: str, count: int) -> None:
    """Open a Sign page and sign its drafts, one passkey prompt each."""
    page.goto(url)
    cards = page.get_by_test_id("draft")
    expect(cards).to_have_count(count)
    for short in [cards.nth(i).get_attribute("data-short") for i in range(count)]:
        assert short is not None
        sign_on_page(page, short)


def signed(cli: Cli, page: Page, *argv: str) -> str:
    short, url = cli.draft(*argv)
    assert short is not None
    sign_all(page, url, 1)
    return short


def page_url(out: str) -> str:
    found = re.search(r"http://localhost:\d+/\w+#[cs]=[A-Za-z0-9_-]+", out)
    assert found is not None, out
    return found.group(0)


def test_ana_signs_from_her_own_node_in_chromium(
    nodes: list[Cli], playwright: Playwright, tmp_path: Path
) -> None:
    mac, ana_node, air = nodes
    remote = bare_remote(tmp_path / "log.git")
    origins = [arg for cli in nodes for arg in ("--origin", f"http://localhost:{cli.port}")]
    create = ("team", "create", "--name", "Acme", "--log-remote", remote, "--person", "p_luis")
    _, url = mac.draft(*create, *origins)
    browser = playwright.chromium.launch()
    try:
        # 1. Luis founds the team on his Mac and drafts a task with an encrypted brief.
        luis = Device(browser).page
        luis.goto(url)
        luis.get_by_role("button", name="Create passkey").click()
        luis.get_by_role("button", name="Sign project creation").click()
        luis.get_by_role("link", name="Continue to the drafts").click()
        expect(luis.get_by_test_id("draft")).to_have_count(3)
        sign_all(luis, luis.url, 3)
        signed(mac, luis, "key", "register", "--encryption")
        initiative = signed(
            mac, luis, "initiative", "create", "--title", "Pilot", "--repo", "github.com/acme/api"
        )
        brief = tmp_path / "brief.md"
        brief.write_text(BRIEF)
        signed(
            mac, luis, "task", "create", "--initiative", initiative, "--title", "Retries",
            "--brief-file", str(brief),
        )  # fmt: skip
        [task] = [t for t, v in doc_of(mac)["tasks"].items() if v["title"] == "Retries"]
        mac("sync")

        # 2. Ana joins from her node, and creates her passkey there.
        out, err = ana_node.run("team", "join", "--log-remote", remote, "--person", "p_ana")
        assert f"joined team {TEAM}" in out
        assert "p_ana is not a member of the team yet" in err
        assert "p_ana has no passkey in the team: run `agatha key request --presence`" in err
        _, request_url = ana_node.draft("key", "request", "--presence")
        assert "/invite#c=" in request_url
        ana = Device(browser).page
        ana.goto(request_url)
        expect(ana.get_by_test_id("invitation-card")).to_contain_text("p_ana")
        expect(ana.get_by_text("Create your passkey as p_ana for project Acme")).to_be_visible()
        ana.get_by_role("button", name="Create passkey").click()
        shown = ana.get_by_test_id("key-request")
        expect(shown).to_contain_text("Send this request token to an admin of tm_acme")
        token = ana.get_by_label("Request token").input_value()
        fingerprint = shown.get_by_test_id("phrase").inner_text()
        assert re.fullmatch(r"[a-z]+( [a-z]+){7}", fingerprint)  # P15.23: eight words
        printed = ana_node("key", "request", "--presence")
        assert token in printed and f"fingerprint: {fingerprint}  (" in printed
        assert ana_node("sign") == "nothing to sign. Agatha is still watching.\n"

        # 3. Luis adds her, grants her a role and registers her passkey from the token.
        api_token = Home(mac.home).load().api_token
        for type_, data in (
            ("person.added", {"person": "p_ana", "name": "Ana"}),
            ("role.granted", {"person": "p_ana", "role": "dev", "scope": "team"}),
        ):
            response = httpx2.post(
                f"http://127.0.0.1:{mac.port}/api/t/{TEAM}/drafts",
                json={"type": type_, "data": data},
                headers={"Authorization": f"Bearer {api_token}"},
                timeout=10,
            )
            assert response.status_code == 201, response.text
        out = mac(
            "key", "register", "--presence", "--person", "p_ana", "--request", token,
            "--port", str(mac.port), "--no-open",
        )  # fmt: skip
        assert f"fingerprint: {fingerprint}  (" in out  # both compare it out loud
        luis.goto(page_url(out))
        registration = luis.locator('[data-testid="draft"][data-type="key.registered"]')
        expect(registration.get_by_test_id("fingerprint-phrase")).to_have_text(fingerprint)
        sign_all(luis, luis.url, 3)
        mac("sync")
        ana_node("sync")

        # 4. Ana's node signs her node and encryption keys with her passkey.
        _, keys_url = ana_node.draft("key", "register", "--node", "--encryption")
        sign_all(ana, keys_url, 2)
        ana_node("sync")
        mac("sync")  # Luis's node wraps the initiative's key for her encryption key
        ana_node("sync")
        home = Home(ana_node.home)
        app = create_app(home)
        server = build_server(lambda: Gateway(home, http=TestClient(app)), "claude-code")
        with ThreadPoolExecutor(1) as pool:  # Playwright's sync API holds this thread's loop
            context = pool.submit(call, server, "agatha_task_context", {"task": task}).result()
        assert context["brief"]["state"] == "available"
        assert context["brief"]["text"] == BRIEF

        # 5. Luis's second computer learns the Mac's passkey from the log.
        out, err = air.run("team", "join", "--log-remote", remote, "--person", "p_luis")
        assert "warning" not in err
        assert Home(air.home).load().credentials == {}
        _, air_url = air.draft("key", "register", "--node")
        sign_all(luis, air_url, 1)
    finally:
        browser.close()

    [mac_credential] = Home(mac.home).load().credentials.values()
    [learned] = Home(air.home).load().credentials.values()
    # The name and RP ID stay with the node that ran the ceremony (decision 814b489f).
    assert mac_credential.rp_id == "localhost" and mac_credential.name is not None
    assert learned == replace(mac_credential, name=None, rp_id=None)
    [ana_credential] = Home(ana_node.home).load().credentials.values()
    assert ana_credential.person == "p_ana"
    air("sync")
    mac("sync")
    for cli in (mac, ana_node, air):
        state = httpx2.get(f"http://127.0.0.1:{cli.port}/api/t/{TEAM}/state", timeout=5).json()
        assert state["invalid_by_authority"] == []
        with TeamNode(Home(cli.home), TEAM) as node:
            assert list(node.store.rows(Status.INVALID)) == []
    doc = doc_of(mac)
    assert doc["keys"][ana_credential.key]["person"] == "p_ana"
    assert doc["keys"]["k_ana_mac"]["node"] == "n_ana_mac"
    assert doc["keys"]["k_ana_mac_x25519"]["key_class"] == "encryption"
    assert doc["keys"]["k_luis_air"]["node"] == "n_luis_air"
    assert doc["roles"]["p_ana"] == {"team": ["dev"]}
