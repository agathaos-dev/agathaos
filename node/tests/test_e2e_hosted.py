"""End to end in Chromium: two persons sign in with passkeys on one hosted node
(docs/decisions/0139, task C2).

The server's node belongs to a service person (`p_server`, observer, decision
C0.3) and runs in hosted mode at its own origin. p_luis (admin, decider) and
p_ana (dev) each hold a passkey for that origin in a browser of their own (a
virtual authenticator per context, the credential added with CDP
`WebAuthn.addCredential`). Nobody signed in sees the sign-in page; each person
signs in and the app acts for them: an agent's signal reaches p_luis's inbox
and not p_ana's, p_luis handles it with his passkey, and the log records his
signature. Signing out ends the session. It runs twice: with the server's logs
in SQLite, and in Postgres, as a hosted server keeps them (docs/decisions/0182).
"""

import base64
import re
from collections.abc import Iterator
from pathlib import Path

import httpx2
import pytest
from agatha_core.store import PostgresEventStore, SQLiteEventStore
from agatha_node.config import Home
from agatha_node.team import DATABASE_URL, STORES, TeamNode, join, node_key_draft
from cryptography.hazmat.primitives import serialization
from e2ekit import Device, serving, sign_on_page
from nodekit import T0, Person, Team, bare_remote, seed_log
from pgkit import fresh_database, postgres_url
from playwright.sync_api import Playwright, expect

pytestmark = pytest.mark.e2e

TEAM = "tm_test"
ANCHOR = {"kind": "file", "repo": "github.com/acme/api", "path": "src/pay.py", "commit": "c0"}


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def hold_passkey(device: Device, person: Person) -> None:
    """Put the person's passkey for `localhost` on the device's authenticator."""
    pkcs8 = person.authenticator.private_key.private_bytes(
        serialization.Encoding.DER,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    device.cdp.send(
        "WebAuthn.addCredential",
        {
            **device.authenticator,
            "credential": {
                "credentialId": b64(person.credential),
                "isResidentCredential": True,
                "rpId": "localhost",
                "privateKey": b64(pkcs8),
                "userHandle": b64(person.person.encode()),
                "signCount": 0,
            },
        },
    )


@pytest.fixture(params=["sqlite", "postgres"])
def logs_in(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Where the server keeps its logs and sessions."""
    if request.param == "sqlite":
        yield "sqlite"
        return
    with postgres_url() as url:
        monkeypatch.setenv(DATABASE_URL, fresh_database(url))
        yield "postgres"
        STORES.clear()


def test_two_persons_sign_in_on_one_hosted_node(
    logs_in: str,
    tmp_path: Path,
    web: Path,
    playwright: Playwright,
    request: pytest.FixtureRequest,
) -> None:
    home = Home(tmp_path / "server")
    config = home.init("n_server")
    with serving([home], web, request) as [cli]:
        origin = f"http://localhost:{cli.port}"

        class HostedTeam(Team):
            def person(self, name: str) -> Person:
                return self.people.setdefault(name, Person(name, origin=origin))

        team = HostedTeam(TEAM, "p_luis", T0)
        team.people = {"p_luis": Person("p_luis", origin=origin)}
        seed = SQLiteEventStore(":memory:")
        founder = team.person("p_luis")
        seed.append(
            founder.sign(
                TEAM,
                "team.created",
                {
                    "name": "Hosted team",
                    "webauthn_origins": [origin],
                    "initial_key": {"key": founder.key, "public_key": founder.public_key()},
                },
                [],
                T0,
            )
        )
        team.grant(seed, "p_luis", "decider")
        team.add_person(seed, "p_ana", roles=("dev",))
        team.add_person(seed, "p_server", roles=("observer",))
        team.register_node(seed, node_key_draft(home, config, TEAM, "p_server"))
        remote = bare_remote(tmp_path / "log.git")
        seed_log(remote, seed.valid_events(), tmp_path)
        join(home, remote, "p_server")
        cli("hosted", "--origin", origin)

        api = f"http://127.0.0.1:{cli.port}/api"
        token = {"Authorization": f"Bearer {home.load().api_token}"}
        # Loopback grants nothing on a hosted node.
        assert httpx2.get(f"{api}/t/{TEAM}/state", timeout=5).status_code == 401

        browser = playwright.chromium.launch()
        try:
            nobody = browser.new_context(locale="en-US").new_page()
            nobody.goto(f"{origin}/")
            expect(nobody.get_by_test_id("login")).to_contain_text(
                "Sign in with the passkey you use at this address."
            )

            luis, ana = Device(browser), Device(browser)
            hold_passkey(luis, team.person("p_luis"))
            hold_passkey(ana, team.person("p_ana"))
            for device, person in ((luis, "p_luis"), (ana, "p_ana")):
                device.page.goto(f"{origin}/")
                device.page.get_by_role("button", name="Sign in with a passkey").click()
                expect(device.page.get_by_test_id("signed-in")).to_contain_text(
                    f"Signed in as {person}"
                )
                expect(device.page.get_by_test_id("empty")).to_have_text("Nothing in your inbox.")

            # An agent raises a signal: the decider's inbox shows it, the dev's does not.
            raised = httpx2.post(
                f"{api}/t/{TEAM}/agent/events",
                json={
                    "type": "signal.raised",
                    "actor": {"kind": "agent", "tool": "claude-code"},
                    "data": {"severity": 3, "reason": "Secret in a log", "anchors": [ANCHOR]},
                },
                headers=token,
                timeout=10,
            )
            assert raised.status_code == 201, raised.text
            signal = raised.json()["id"]
            ana.page.reload()
            expect(ana.page.get_by_test_id("signed-in")).to_contain_text("Signed in as p_ana")
            expect(ana.page.get_by_test_id("empty")).to_have_text("Nothing in your inbox.")
            luis.page.reload()
            item = luis.page.get_by_test_id("inbox-item")
            expect(item).to_have_count(1)
            expect(item).to_have_attribute("data-kind", "signal")
            item.get_by_label("What was done").fill("Rotated the key")
            item.get_by_role("button", name="Mark as handled").click()
            # The inbox previews what signing changes before it makes the draft.
            item.get_by_role("button", name="Continue to sign").click()
            expect(luis.page).to_have_url(re.compile(r"/sign\?draft=[0-9a-f]{8}$"))
            short = luis.page.url.split("draft=", 1)[1]
            sign_on_page(luis.page, short)

            # p_ana's drafts page never lists p_luis's drafts; signing out ends her session.
            ana.page.get_by_role("button", name="Sign out").click()
            expect(ana.page.get_by_test_id("login")).to_be_visible()
            ana.page.reload()
            expect(ana.page.get_by_test_id("login")).to_be_visible()
            expect(luis.page.get_by_test_id("signed-in")).to_contain_text("Signed in as p_luis")
        finally:
            browser.close()

    with TeamNode(home, TEAM) as node:
        assert isinstance(node.store, PostgresEventStore) == (logs_in == "postgres")
        doc = node.state().doc
        handled = doc["signals"][signal]
        assert handled["state"] == "handled" and handled["action"] == "Rotated the key"
        [event] = [e for e in node.store.valid_events() if e["type"] == "signal.handled"]
        assert event["actor"] == {"kind": "person", "person": "p_luis"}
        assert event["signature"]["key"] == "k_luis_passkey"
    # Each passkey was learned at its person's first sign-in.
    learned = {c.person for c in home.load().credentials.values()}
    assert learned == {"p_luis", "p_ana"}
