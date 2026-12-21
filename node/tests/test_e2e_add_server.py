"""End to end in Chromium: Settings, Add a server, against a second node (P15.5
acceptance, criterion 2), with a fingerprint that does not match.

The second node stands in for the hosted server (docs/dogfood/hosted.md section
4): it joins the team as `p_agatha_server`, an observer. Luis's node runs the
whole flow from Settings; the server's side runs the commands the flow shows.
Each person's device is a browser context with its own virtual authenticator:
Luis's, and the one the server's temporary passkey is created on.

1. The server's origin, signed alone.
2. Its person and the observer role, each signed alone (SPEC section 3).
3. The server's key request: a token from someone else first, whose fingerprint
   differs from the one the server's page shows; Luis says it does not match and
   nothing is drafted. Then the server's own token: the same fingerprint, shown
   large on both sides; Luis says it matches and signs the registration.
4. The server signs its computer and encryption keys with the temporary passkey.
5. Luis revokes the temporary passkey; the flow says the server is added.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from agatha_node import drafts, keyrequest
from agatha_node.config import Home
from agatha_node.team import TeamNode
from e2ekit import Cli, Device, serving, sign_every_draft
from nodekit import Person, bare_remote
from playwright.sync_api import Playwright, expect

pytestmark = pytest.mark.e2e

TEAM = "tm_acme"
SERVER = "p_agatha_server"


def url_in(out: str) -> str:
    found = re.search(r"http://localhost:\d+/\w+#[cs]=[A-Za-z0-9_-]+", out)
    assert found is not None, out
    return found.group(0)


def doc_of(cli: Cli) -> dict[str, Any]:
    with TeamNode(Home(cli.home), TEAM) as node:
        doc: dict[str, Any] = node.state().doc
    return doc


def test_add_a_server_from_settings_in_chromium(
    tmp_path: Path, web: Path, playwright: Playwright, request: pytest.FixtureRequest
) -> None:
    homes = []
    for name in ("n_luis_mac", "n_agatha_server"):
        home = Home(tmp_path / name)
        home.init(name)
        homes.append(home)
    with serving(homes, web, request) as [mac, server]:
        run(mac, server, playwright, tmp_path)


def run(mac: Cli, server: Cli, playwright: Playwright, tmp_path: Path) -> None:
    remote = bare_remote(tmp_path / "log.git")
    _, url = mac.draft(
        "team", "create", "--name", "Acme", "--log-remote", remote, "--person", "p_luis",
        "--origin", f"http://localhost:{mac.port}",
    )  # fmt: skip
    server_origin = f"http://localhost:{server.port}"
    browser = playwright.chromium.launch()
    try:
        luis = Device(browser).page
        luis.goto(url)
        luis.get_by_role("button", name="Create passkey").click()
        luis.get_by_role("button", name="Sign project creation").click()
        luis.get_by_role("link", name="Continue to the drafts").click()
        sign_every_draft(luis)

        luis.goto(url_in(mac("settings", "--port", str(mac.port), "--no-open")))
        # `agatha settings` opens /settings, now My account (P15.17); adding a server
        # is part of Setup (P15.21), folded under its title.
        expect(luis).to_have_url(re.compile(r"/settings/account$"))
        luis.get_by_role("link", name="Setup", exact=True).click()
        expect(luis).to_have_url(re.compile(r"/settings/setup$"))
        fold = luis.get_by_test_id("fold-add-server")

        def open_fold() -> None:
            if fold.get_attribute("open") is None:
                fold.locator("summary").click()

        open_fold()
        flow = luis.get_by_test_id("add-server")
        steps = flow.get_by_test_id("server-step")
        expect(steps).to_have_count(5)

        def at(step: str) -> None:
            expect(flow.locator(f'[data-step="{step}"]')).to_have_attribute("aria-current", "step")

        def back_to_settings() -> None:
            luis.get_by_role("link", name="Back to Setup").click()
            expect(luis).to_have_url(re.compile(r"/settings/setup$"))
            open_fold()

        # 1. The server's address.
        at("origin")
        flow.get_by_label("Address (origin)").fill(server_origin)
        flow.get_by_role("button", name="Add the address").click()
        assert sign_every_draft(luis) == ["team.origin_added"]
        back_to_settings()

        # 2. Its person, an observer: two access events, each signed alone.
        at("person")
        expect(flow).to_contain_text(f"{server_origin} is an address of this project.")
        flow.get_by_role("button", name="Add it as an observer").click()
        assert sign_every_draft(luis) == ["person.added", "role.granted"]
        back_to_settings()
        at("passkey")
        mac("sync")

        # 3. On the server: join, and request the temporary passkey with the command shown.
        command = flow.get_by_test_id("command").locator("code").inner_text()
        request_command = f"agatha key request --presence --person {SERVER} --no-open"
        assert command == f"agatha sync && {request_command}"
        server("team", "join", "--log-remote", remote, "--person", SERVER)
        out = server("key", "request", "--presence", "--port", str(server.port), "--no-open")
        temporary = Device(browser)
        temporary.page.goto(url_in(out))
        expect(temporary.page.get_by_test_id("invite-domain")).to_have_text(
            f"This passkey works at {server_origin} only (domain localhost)."
        )
        temporary.page.get_by_role("button", name="Create passkey").click()
        shown = temporary.page.get_by_test_id("key-request")
        token = temporary.page.get_by_label("Request token").input_value()
        fingerprint = shown.get_by_test_id("phrase").inner_text()

        # Someone else's token first: another key, another fingerprint.
        forged = keyrequest.KeyRequest(TEAM, SERVER, "k_agatha_server_deadbeef",
                                       Person("p_mallory").public_key())  # fmt: skip
        assert forged.phrase != fingerprint
        flow.get_by_label("Request token from the server").fill(forged.token)
        flow.get_by_role("button", name="Show the fingerprint").click()
        expect(flow.get_by_test_id("server-fingerprint")).to_have_text(forged.phrase)
        flow.get_by_role("button", name="It does not match").click()
        expect(flow.get_by_test_id("message")).to_contain_text("Nothing was registered.")
        expect(flow.get_by_test_id("server-fingerprint")).to_have_count(0)
        assert drafts.team_drafts(Home(mac.home), TEAM) == []

        # The server's own token: the same fingerprint on both sides.
        flow.get_by_label("Request token from the server").fill(token)
        flow.get_by_role("button", name="Show the fingerprint").click()
        expect(flow.get_by_test_id("server-fingerprint")).to_have_text(fingerprint)
        flow.get_by_role("button", name="It matches").click()
        registration = luis.locator('[data-testid="draft"][data-type="key.registered"]')
        expect(registration.get_by_test_id("fingerprint-phrase")).to_have_text(fingerprint)
        assert sign_every_draft(luis) == ["key.registered"]
        back_to_settings()
        at("keys")
        mac("sync")

        # 4. On the server: its keys, signed with the temporary passkey, one by one.
        server("sync")
        out = server("key", "register", "--node", "--encryption", "--port", str(server.port),
                     "--no-open")  # fmt: skip
        temporary.page.goto(url_in(out))
        assert sign_every_draft(temporary.page) == ["key.registered", "key.registered"]
        server("sync")
        mac("sync")
        luis.reload()
        open_fold()
        at("revoke")

        # 5. The temporary passkey, revoked.
        [key] = [k for k, v in doc_of(mac)["keys"].items() if v["person"] == SERVER
                 and v["key_class"] == "presence"]  # fmt: skip
        flow.get_by_role("button", name=f"Revoke {key}").click()
        assert sign_every_draft(luis) == ["key.revoked"]
        back_to_settings()
        expect(flow.get_by_test_id("server-done")).to_contain_text("The server is added.")
    finally:
        browser.close()

    doc = doc_of(mac)
    assert doc["invalid_by_authority"] == []
    assert doc["roles"][SERVER] == {"team": ["observer"]}
    assert doc["keys"]["k_agatha_server"]["node"] == "n_agatha_server"
    assert "revoked_by" in doc["keys"][key]
    assert server_origin in doc["team"]["webauthn_origins"]
