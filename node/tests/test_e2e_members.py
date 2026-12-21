"""End to end in Chromium: a second passkey and other people from the web (risk R2).

Phase 4 criterion "A person adds a second passkey from the web and signs with
either" (docs/dogfood/risks.md, R2; decision 0066). Two devices of the founder,
each a browser context with its own virtual authenticator: the Mac's platform
passkey and a USB security key. From Settings on the Mac, the founder makes a
one-use link and creates the second passkey with it on the security key; the
Mac's passkey signs its registration. With the security key alone (the Mac
lost), the founder revokes the Mac's passkey, sees the warning before revoking
the last one and keeps it, adds a person with a role from the terminal (record
0179: Settings has no form for it on a local node), grants another role from her
card, and invites her through the node's invitation route: on a third device
(her own security key) she creates her passkey, whose registration the founder
signs. The log's projection shows it all, valid.
"""

import re
from pathlib import Path

import httpx2
import pytest
from agatha_node.config import Home
from agatha_node.team import TeamNode
from e2ekit import Cli, Device, sign_on_page
from nodekit import bare_remote
from playwright.sync_api import Locator, Page, Playwright, expect

pytestmark = pytest.mark.e2e


def key_row(page: Page, key: str) -> Locator:
    return page.locator(f'[data-testid="passkeys"] [data-testid="key"][data-key="{key}"]')


def registration_with(page: Page, words: str) -> str:
    """The short id of the passkey registration whose fingerprint words the invitation
    page showed: the Drafts to sign page shows the same words (P15.23)."""
    phrase = page.get_by_test_id("fingerprint-phrase").filter(has_text=words)
    card = page.locator('[data-testid="draft"][data-type="key.registered"]').filter(has=phrase)
    expect(card).to_have_count(1)
    short = card.get_attribute("data-short")
    assert short is not None
    return short


def open_settings(page: Page, section: str) -> None:
    """Settings at the bottom of the sidebar, then one of its sections (P15.17)."""
    page.get_by_role("link", name="Settings", exact=True).click()
    page.get_by_role("link", name=section, exact=True).click()


SECTIONS = {
    "My account": "account",
    "Members": "members",
    "Invitations": "invitations",
    "Gates": "gates",
}


def signed_from_settings(page: Page, port: int, section: str = "Members") -> str:
    """On the Sign page an action of a Settings section opened (P15.16, P15.21):
    sign its draft, go back to that section."""
    slug = SECTIONS[section]
    expect(page).to_have_url(re.compile(rf"/sign\?draft=[0-9a-f]{{8}}&back=%2Fsettings%2F{slug}$"))
    found = re.search(r"draft=([0-9a-f]{8})", page.url)
    assert found is not None
    short = found.group(1)
    made = "made on the My account page" if slug == "account" else "made in Settings"
    expect(page.get_by_test_id("from-inbox")).to_contain_text(made)
    sign_on_page(page, short)
    back = "Back to My account" if slug == "account" else "Back to Settings"
    page.get_by_role("link", name=back).click()
    expect(page).to_have_url(f"http://localhost:{port}/settings/{slug}")
    return short


def test_second_passkey_and_people_in_chromium(
    served: Cli, playwright: Playwright, tmp_path: Path
) -> None:
    cli = served
    port = cli.port
    remote = bare_remote(tmp_path / "log.git")
    _, url = cli.draft(
        "team", "create", "--name", "Acme", "--log-remote", remote, "--person", "p_luis"
    )
    api = f"http://127.0.0.1:{port}/api/t/tm_acme"
    browser = playwright.chromium.launch()
    try:
        # The Mac: found the team with its platform passkey, sign the founder's drafts.
        mac = Device(browser, "internal")
        page = mac.page
        page.goto(url)
        page.get_by_role("button", name="Create passkey").click()
        page.get_by_role("button", name="Sign project creation").click()
        page.get_by_role("link", name="Continue to the drafts").click()
        cards = page.get_by_test_id("draft")
        expect(cards).to_have_count(3)
        for short in [cards.nth(i).get_attribute("data-short") for i in range(3)]:
            assert short is not None
            sign_on_page(page, short)
        [mac_credential] = mac.credentials()
        mac_key = next(c.key for c in Home(cli.home).load().credentials.values())

        # Account: one passkey, so revoking it would lock the team.
        open_settings(page, "My account")
        expect(page).to_have_url(f"http://localhost:{port}/settings/account")
        passkeys = page.get_by_test_id("passkeys")
        expect(passkeys.get_by_test_id("key")).to_have_count(1)
        expect(passkeys.get_by_test_id("key")).to_contain_text("signs on this computer · active")

        # A second passkey on another device, through a one-use link.
        passkeys.get_by_role("button", name="Add a passkey", exact=True).click()
        page.get_by_role("button", name="Add a passkey on another device").click()
        link = passkeys.get_by_label("Invitation link").input_value()
        assert re.fullmatch(rf"http://localhost:{port}/invite#c=[A-Za-z0-9_-]+", link)
        yubikey = Device(browser, "usb")
        second = yubikey.page
        second.goto(link)
        expect(second).to_have_url(f"http://localhost:{port}/invite")  # the code left the bar
        expect(second.get_by_test_id("invitation-card")).to_contain_text("p_luis")
        second.get_by_role("button", name="Create passkey").click()
        invited = second.get_by_test_id("invited")
        expect(invited).to_contain_text("Passkey created. Sign its registration on the Drafts")
        words = invited.get_by_test_id("phrase").inner_text()  # P15.23: the words to compare
        [yubikey_credential] = yubikey.credentials()
        assert yubikey_credential["rpId"] == "localhost"
        assert yubikey_credential["credentialId"] != mac_credential["credentialId"]

        # The Mac's passkey signs the registration of the second one.
        page.goto(f"http://localhost:{port}/sign")
        registration = registration_with(page, words)
        card = page.locator(f'[data-testid="draft"][data-short="{registration}"]')
        expect(card).to_have_attribute("data-type", "key.registered")
        expect(card.get_by_test_id("passkey-registration")).to_contain_text(
            "Sign this only if this passkey was created just now for p_luis"
        )
        sign_on_page(page, registration)
        open_settings(page, "My account")
        expect(passkeys.get_by_test_id("key")).to_have_count(2)
        credentials = Home(cli.home).load().credentials
        [yubikey_key] = [c.key for c in credentials.values() if c.key != mac_key]

        # The Mac is lost: the security key alone signs from now on.
        _, settings_url = cli.draft("settings")
        assert "/settings#s=" in settings_url
        second.goto(settings_url)
        mine = key_row(second, mac_key)
        mine.get_by_role("button", name="Revoke").click()
        confirm = mine.get_by_role("alertdialog")
        expect(confirm).to_contain_text("This passkey will no longer sign for p_luis.")
        expect(confirm.get_by_test_id("warnings")).to_have_count(0)  # another one is left
        confirm.get_by_role("button", name="Revoke").click()
        revocation = signed_from_settings(second, port, "My account")
        expect(key_row(second, mac_key)).to_contain_text("revoked")

        # Revoking the last passkey warns that nobody could sign again; keep it.
        last = key_row(second, yubikey_key)
        last.get_by_role("button", name="Revoke").click()
        warnings = last.get_by_role("alertdialog").get_by_test_id("warnings")
        expect(warnings.get_by_role("listitem")).to_have_count(3)
        expect(warnings).to_contain_text("It is the last passkey of p_luis")
        expect(warnings).to_contain_text("Nobody else holds admin for the project with a passkey")
        last.get_by_role("button", name="Keep it").click()
        expect(last.get_by_role("alertdialog")).to_have_count(0)

        # Invitations on a local node: no form, the commands that add a person
        # (record 0179). The admin runs them; the two drafts are signed in order
        # with the security key.
        open_settings(second, "Invitations")
        terminal = second.get_by_test_id("add-from-terminal")
        expect(terminal).to_contain_text("agatha person add --person p_<name>")
        expect(terminal).to_contain_text("agatha role grant --person p_<name> --role dev")
        expect(second.get_by_test_id("add-person")).to_have_count(0)
        added, _ = cli.draft(
            "person", "add", "--person", "p_ana", "--name", "Ana", "--project", "tm_acme"
        )
        granted, _ = cli.draft(
            "role", "grant", "--person", "p_ana", "--role", "dev", "--project", "tm_acme"
        )
        second.goto(f"http://localhost:{port}/sign")
        cards = second.get_by_test_id("draft")
        expect(cards).to_have_count(2)
        expect(cards.nth(0)).to_have_attribute("data-type", "person.added")
        expect(cards.nth(1)).to_have_attribute("data-type", "role.granted")
        shorts = [cards.nth(i).get_attribute("data-short") for i in range(2)]
        assert shorts == [added, granted]
        for short in shorts:
            assert short is not None
            sign_on_page(second, short)
        open_settings(second, "Members")
        ana = second.locator('[data-testid="member"][data-person="p_ana"]')
        expect(ana.get_by_test_id("role")).to_contain_text("dev whole project")
        expect(ana).to_contain_text("No passkey yet: cannot sign")

        # Grant her another role from her card, folded under her line.
        ana.locator("summary").click()
        ana.get_by_label("Role").select_option("decider")
        ana.get_by_role("button", name="Grant role").click()
        signed_from_settings(second, port)
        expect(ana.get_by_test_id("role")).to_have_count(2)

        # Invite her through the node's invitation route, which Settings no longer
        # shows (record 0179), with the founder's session: on her own security key
        # she creates her passkey.
        invitation = second.evaluate(
            """async () => {
                const r = await fetch("/api/t/tm_acme/invitations", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ person: "p_ana" }),
                });
                if (!r.ok) throw new Error(await r.text());
                return (await r.json()).url;
            }"""
        )
        assert re.fullmatch(rf"http://localhost:{port}/invite#c=[A-Za-z0-9_-]+", invitation)
        hers = Device(browser, "usb")
        hers.page.goto(invitation)
        expect(
            hers.page.get_by_text("p_luis invited you as p_ana to project Acme.")
        ).to_be_visible()
        hers.page.get_by_role("button", name="Create passkey").click()
        done = hers.page.get_by_test_id("invited")
        expect(done).to_contain_text("p_luis now signs its registration;")
        ana_words = done.get_by_test_id("phrase").inner_text()
        assert len(hers.credentials()) == 1

        # The founder signs it with the security key; she has a passkey now.
        second.goto(f"http://localhost:{port}/sign")
        sign_on_page(second, registration_with(second, ana_words))
        open_settings(second, "Members")
        expect(ana.get_by_test_id("key")).to_have_count(1)
        expect(ana.get_by_test_id("key")).to_contain_text("signs on this computer · active")
    finally:
        browser.close()

    state = httpx2.get(f"{api}/state", timeout=5).json()
    assert state["invalid_by_authority"] == []
    with TeamNode(Home(cli.home), "tm_acme") as node:
        doc = node.state().doc
        revoked_by = doc["keys"][mac_key]["revoked_by"]
        stored = node.store.get(revoked_by)
        assert stored is not None and stored.event is not None
        revoking = stored.event
    assert revoking["id"].removeprefix("sha256:").startswith(revocation)
    assert revoking["signature"]["key"] == yubikey_key  # signed with the second passkey
    assert "revoked_by" not in doc["keys"][yubikey_key]
    assert doc["keys"][yubikey_key]["person"] == "p_luis"
    [ana_key] = [k for k, v in doc["keys"].items() if v["person"] == "p_ana"]
    assert doc["keys"][ana_key]["key_class"] == "presence"
    assert doc["persons"]["p_ana"]["name"] == "Ana"
    assert doc["roles"]["p_ana"] == {"team": ["decider", "dev"]}
    assert doc["roles"]["p_luis"]["team"] == ["admin", "decider", "dev"]
    full = Home(cli.home).load()
    assert sorted(c.person for c in full.credentials.values()) == ["p_ana", "p_luis", "p_luis"]
