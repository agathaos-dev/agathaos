"""One RP ID for every origin of a team (decision fe6874c9; decision record 0159).

Everything here runs on spec/reference/fixtures/ror-chromium.json, recorded from
Chromium by spec/reference/record_ror.py: team tm_ror has the origins
https://sign.agatha.test (the RP ID's host) and https://app.related.test, and the
RP ID sign.agatha.test. p_ana's passkey was created at the RP ID's host and signed
an event at the related origin; p_cruz's passkey was created at the related
origin through a Related Origin Request.
"""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from agatha_core.encoding import b64url_decode
from agatha_core.validate import Status
from agatha_node import webauthn
from agatha_node.api import create_app
from agatha_node.config import Home
from agatha_node.team import TeamNode, fresh_state, join
from fastapi.testclient import TestClient
from nodekit import bare_remote, seed_log

FIXTURE = json.loads(
    (
        Path(__file__).resolve().parents[2]
        / "spec"
        / "reference"
        / "fixtures"
        / "ror-chromium.json"
    ).read_text()
)
RP_ID = FIXTURE["rp_id"]
RP_ORIGIN = FIXTURE["rp_origin"]
RELATED = FIXTURE["related_origin"]
TEAM = "tm_ror"


def hosted_node(tmp_path: Path, origin: str, person: str = "p_cruz") -> Home:
    """A hosted node at `origin` that joined the recorded log as `person`."""
    remote = bare_remote(tmp_path / "log.git")
    seed_log(remote, FIXTURE["events"], tmp_path)
    home = Home(tmp_path / "node")
    home.init("n_server")
    join(home, remote, person)
    config = home.load()
    config.hosted = origin
    home.save(config)
    return home


def test_the_recorded_events_are_stored_valid(tmp_path: Path) -> None:
    home = hosted_node(tmp_path, RELATED)
    with TeamNode(home, TEAM) as node:
        stored = {e["id"] for e in node.store.valid_events()}
        doc = fresh_state(node).doc
    assert FIXTURE["signed_at_related_origin"] in stored
    assert doc["team"]["webauthn_rp_ids"] == [RP_ID]
    assert doc["persons"]["p_cruz"]["added_by"] == FIXTURE["signed_at_related_origin"]


def test_a_registration_at_a_related_origin_names_the_team_rp_id() -> None:
    recorded = FIXTURE["registration_at_related_origin"]
    response = {k: recorded[k] for k in ("credential_id", "client", "authenticator", "public_key")}
    challenge = b64url_decode(recorded["challenge"])
    origin, point = webauthn.verify_registration(
        origins=[RELATED], challenge=challenge, rp_ids=[RP_ID], **response
    )
    assert origin == RELATED and len(point) == 65
    assert webauthn.registered_rp_id(recorded["authenticator"], RELATED, [RP_ID]) == RP_ID
    # Without the team's RP ID the rpIdHash names no host of the origin.
    with pytest.raises(webauthn.RegistrationError, match="rpIdHash"):
        webauthn.verify_registration(origins=[RELATED], challenge=challenge, **response)


def test_a_registration_at_the_rp_id_host_needs_no_rp_id() -> None:
    recorded = FIXTURE["registration_at_rp_host"]
    client = json.loads(b64url_decode(recorded["client"]))
    origin, _ = webauthn.verify_registration(
        origins=[RP_ORIGIN],
        challenge=b64url_decode(client["challenge"]),
        **{k: recorded[k] for k in ("credential_id", "client", "authenticator", "public_key")},
    )
    assert origin == RP_ORIGIN


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        (RELATED, RP_ID),
        (RP_ORIGIN, RP_ID),
        ("http://localhost:7340", "localhost"),
        ("http://127.0.0.1:7340", "127.0.0.1"),
        ("http://agatha.localhost:7340", "agatha.localhost"),
    ],
)
def test_the_ceremony_rp_id(origin: str, expected: str) -> None:
    """Browsers let only origins with a registrable domain use another host's RP ID
    (WebAuthn L3, 5.11.1): the recording shows Chromium refusing http://localhost."""
    assert webauthn.ceremony_rp_id(origin, [RP_ID]) == expected
    assert webauthn.ceremony_rp_id(origin, []) == webauthn.rp_id(origin)
    assert "no listed origin matched the caller" in FIXTURE["refused_caller"]["error"]


def test_the_rp_id_host_serves_its_related_origins(tmp_path: Path) -> None:
    client = TestClient(create_app(hosted_node(tmp_path, RP_ORIGIN)))
    response = client.get("/.well-known/webauthn")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"origins": [RELATED]}


def test_a_node_at_another_host_serves_no_well_known(tmp_path: Path) -> None:
    client = TestClient(create_app(hosted_node(tmp_path, RELATED)))
    assert client.get("/.well-known/webauthn").status_code == 404


def test_a_hosted_node_at_a_related_origin_registers_with_the_team_rp_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The recorded registration made at the related origin, through the node's
    routes: options name the team RP ID, the response verifies, the credential
    remembers the RP ID, and the key.registered of p_ana (an admin with a passkey,
    the node's person here) is drafted."""
    recorded = FIXTURE["registration_at_related_origin"]
    home = hosted_node(tmp_path, RELATED, "p_ana")
    # The ceremony's challenge is the recorded one.
    monkeypatch.setattr(
        "agatha_node.passkeys.secrets.token_bytes", lambda n: b64url_decode(recorded["challenge"])
    )
    client = TestClient(create_app(home), base_url=RELATED)
    headers = {"Authorization": f"Bearer {home.load().api_token}"}
    options = client.post(f"/api/t/{TEAM}/webauthn/register/options", headers=headers)
    assert options.status_code == 200, options.text
    assert options.json()["publicKey"]["rp"]["id"] == RP_ID
    body: dict[str, Any] = {
        k: recorded[k] for k in ("credential_id", "client", "authenticator", "public_key")
    }
    verified = client.post(f"/api/t/{TEAM}/webauthn/register/verify", json=body, headers=headers)
    assert verified.status_code == 200, verified.text
    assert verified.json()["draft"]["type"] == "key.registered"
    assert home.load().credentials[recorded["credential_id"]].rp_id == RP_ID


def test_old_per_host_passkeys_keep_verifying(tmp_path: Path) -> None:
    """The founder's passkey of the RP ID's host signed the first events at that
    host, before and after the RP ID was added: all stay valid."""
    home = hosted_node(tmp_path, RELATED)
    with TeamNode(home, TEAM) as node:
        statuses = {r.event["id"]: r.status for r in node.store.rows() if r.event is not None}
    founder = [e["id"] for e in FIXTURE["events"] if e["actor"].get("person") == "p_luis"]
    assert founder and all(statuses[i] is Status.VALID for i in founder)


def test_a_hosted_node_at_a_related_origin_signs_in_with_the_team_rp_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Login reuses the recorded assertion p_ana made at the related origin with her
    passkey of the RP ID's host: the ceremony's challenge is the one Chromium signed."""
    event = next(e for e in FIXTURE["events"] if e["id"] == FIXTURE["signed_at_related_origin"])
    signed = event["signature"]
    challenge = b64url_decode(json.loads(b64url_decode(signed["client"]))["challenge"])
    # Only the ceremony's challenge: account session tokens stay random.
    monkeypatch.setattr(
        "agatha_node.login.secrets", SimpleNamespace(token_bytes=lambda n: challenge)
    )
    client = TestClient(
        create_app(hosted_node(tmp_path, RELATED, "p_ana")),
        base_url=RELATED,
        headers={"Origin": RELATED},
    )
    body = {
        "credential_id": FIXTURE["registration_at_rp_host"]["credential_id"],
        "client": signed["client"],
        "authenticator": signed["authenticator"],
        "signature": signed["value"],
    }
    for options_path, login_path in (
        (f"/api/t/{TEAM}/login/options", f"/api/t/{TEAM}/login"),
        ("/api/login/options", "/api/login"),
    ):
        options = client.post(options_path)
        assert options.status_code == 200, options.text
        assert options.json()["publicKey"]["rpId"] == RP_ID
        signed_in = client.post(login_path, json=body)
        assert signed_in.status_code == 200, signed_in.text
        assert "p_ana" in signed_in.text


def test_login_refuses_an_rp_id_that_is_not_the_team_s() -> None:
    event = next(e for e in FIXTURE["events"] if e["id"] == FIXTURE["signed_at_related_origin"])
    signed = event["signature"]
    client = json.loads(b64url_decode(signed["client"]))
    with pytest.raises(webauthn.LoginError, match="rpIdHash"):
        webauthn.verify_login(
            origin=RELATED,
            challenge=b64url_decode(client["challenge"]),
            client=signed["client"],
            authenticator=signed["authenticator"],
            signature=signed["value"],
            public_keys={},
        )
