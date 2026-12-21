"""A person's first passkey from their own node, and passkeys learned from the log.

Pilot B1 (decisions 0129 and 0130). Three node homes share one log remote:
Luis's Mac founds the team; Ana's node joins it, creates her passkey through
a key request and prints the token, from which Luis drafts its
`key.registered`; Luis's second computer joins with an empty credential map
and signs with passkeys registered through the Mac, learning each one only
once core stores an event it signed as valid. Software passkeys (nodekit)
stand in for the browser.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.validate import Status
from agatha_node import drafts, keyrequest, webauthn
from agatha_node.access import Invitation, issue_code, issue_invitation
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.team import TeamNode, join
from fastapi.testclient import TestClient
from nodekit import InvitePage, Page, Person, bare_remote, credential_id
from test_passkeys import TEAM, Clock, founded


@dataclass
class Node:
    home: Home
    client: TestClient
    clock: Clock

    def page(self) -> Page:
        return Page(self.client, issue_code(self.home, self.clock()))

    def sync(self) -> None:
        with TeamNode(self.home, TEAM) as node:
            node.sync()

    def doc(self) -> dict[str, Any]:
        with TeamNode(self.home, TEAM) as node:
            return node.state().doc

    def drafts(self) -> list[drafts.Draft]:
        return drafts.team_drafts(self.home, TEAM)


def run(capsys: pytest.CaptureFixture[str], home: Home, *argv: str) -> tuple[int, str, str]:
    code = main(["--home", str(home.root), *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def assertion(person: Person, challenge: bytes, cred: bytes | None = None) -> dict[str, str]:
    """What the page posts after `navigator.credentials.get`, whatever was allowed."""
    auth, client, sig = person.authenticator.assert_challenge(challenge)
    return {
        "credential_id": b64url_encode(credential_id(person) if cred is None else cred),
        "authenticator": b64url_encode(auth),
        "client": b64url_encode(client),
        "signature": b64url_encode(sig),
    }


def sign_as(page: Page, person: Person, draft_id: str, cred: bytes | None = None) -> Any:
    response = page.options(draft_id)
    assert response.status_code == 200, response.text
    challenge = b64url_decode(response.json()["publicKey"]["challenge"])
    return page.client.post(
        f"/api/drafts/{draft_id}/signature",
        json=assertion(person, challenge, cred),
        headers=page.headers,
    )


def sign_batch_as(page: Page, person: Person, draft_ids: Sequence[str]) -> Any:
    response = page.batch_options(TEAM, draft_ids)
    assert response.status_code == 200, response.text
    challenge = b64url_decode(response.json()["publicKey"]["challenge"])
    return page.client.post(
        f"/api/t/{TEAM}/drafts/batch/signature",
        json={"drafts": list(draft_ids), **assertion(person, challenge)},
        headers=page.headers,
    )


def made(page: Page, type_: str, data: dict[str, Any]) -> str:
    """A Settings draft (`POST /api/t/{team}/drafts`); its id."""
    response = page.client.post(
        f"/api/t/{TEAM}/drafts", json={"type": type_, "data": data}, headers=page.headers
    )
    assert response.status_code == 201, response.text
    return str(response.json()["draft"]["id"])


def signed(page: Page, person: Person, draft_id: str) -> None:
    response = page.sign(person, draft_id)
    assert response.status_code == 201 and response.json()["status"] == "valid", response.text


@pytest.fixture
def mac(tmp_path: Path) -> tuple[Node, Person, str]:
    """Luis's Mac: the team founded, the founder's drafts signed and pushed."""
    clock = Clock()
    home = Home(tmp_path / "mac")
    home.init("n_luis_mac")
    remote = bare_remote(tmp_path / "log.git")
    client = TestClient(create_app(home, now_ms=clock))
    page, luis = founded(home, remote, client, clock)
    for draft in page.drafts():
        signed(page, luis, draft["id"])
    node = Node(home, client, clock)
    node.sync()
    return node, luis, remote


def joined(tmp_path: Path, remote: str, name: str, person: str) -> Node:
    clock = Clock()
    home = Home(tmp_path / name)
    home.init(name)
    join(home, remote, person)
    return Node(home, TestClient(create_app(home, now_ms=clock)), clock)


def requested(ana_node: Node, ana: Person) -> dict[str, Any]:
    """Ana's key request on her node: the passkey created, the request returned."""
    invitation = Invitation(TEAM, "p_ana", "p_ana", request=True)
    page = InvitePage(
        ana_node.client, issue_invitation(ana_node.home, ana_node.clock(), invitation)
    )
    assert page.invitation["request"] is True and page.invitation["person"] == "p_ana"
    options = page.options().json()["publicKey"]
    assert "authenticatorAttachment" not in options["authenticatorSelection"]  # her own machine
    response = page.register(ana)
    assert response.status_code == 200, response.text
    done: dict[str, Any] = response.json()
    return done


# -- the token -------------------------------------------------------------------


def test_a_request_token_round_trips_and_its_fingerprint_covers_every_field() -> None:
    ana = Person("p_ana")
    key = webauthn.key_id_for_credential("p_ana", b64url_encode(credential_id(ana)))
    request = keyrequest.KeyRequest(TEAM, "p_ana", key, ana.public_key())
    token = request.token
    assert token.startswith("agatha-key-request.v1.")
    assert keyrequest.parse(token) == request
    wrapped = "\n".join(token[i : i + 40] for i in range(0, len(token), 40))
    assert keyrequest.parse(f"  {wrapped}\n") == request  # as a chat window wraps it
    printed = request.fingerprint
    assert len(printed) == 24 and len(printed.split(" ")) == 5
    assert request.to_doc()["fingerprint"] == printed
    other = Person("p_ana", device="phone").public_key()
    for changed in (
        keyrequest.KeyRequest("tm_other", "p_ana", key, ana.public_key()),
        keyrequest.KeyRequest(TEAM, "p_ana", key[:-1] + "0", ana.public_key()),
        keyrequest.KeyRequest(TEAM, "p_ana", key, other),
    ):
        assert changed.fingerprint != printed


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"person": "Ana"}, "p_<name>"),
        ({"key": "k_luis_0123abcd"}, "not a passkey id of p_ana"),
        ({"key": "k_ana_mac"}, "not a passkey id of p_ana"),
        ({"public_key": "AAAA"}, "uncompressed P-256 point"),
        ({"team": ""}, "non-empty string"),
        ({"extra": "x"}, "exactly team, person, key, public_key"),
    ],
)
def test_a_damaged_or_forged_token_is_refused(fields: dict[str, str], message: str) -> None:
    from agatha_core.canonical import canonical_bytes

    good = {
        "team": TEAM,
        "person": "p_ana",
        "key": "k_ana_0123abcd",
        "public_key": Person("p_ana").public_key(),
    }
    token = keyrequest.PREFIX + b64url_encode(canonical_bytes({**good, **fields}))
    with pytest.raises(keyrequest.RequestError, match=message):
        keyrequest.parse(token)
    with pytest.raises(keyrequest.RequestError, match="starts with"):
        keyrequest.parse(token.removeprefix(keyrequest.PREFIX))
    with pytest.raises(keyrequest.RequestError, match="damaged"):
        keyrequest.parse(keyrequest.PREFIX + "!!")


# -- a remote first passkey -----------------------------------------------------------


def test_a_first_passkey_requested_on_ana_node_and_registered_by_an_admin(
    tmp_path: Path, mac: tuple[Node, Person, str], capsys: pytest.CaptureFixture[str]
) -> None:
    luis_mac, luis, remote = mac
    ana_node = joined(tmp_path, remote, "n_ana_mac", "p_ana")
    ana = Person("p_ana")

    # Ana's node prints the page that creates her passkey, which nobody can sign yet.
    code, out, _ = run(capsys, ana_node.home, "key", "request", "--presence", "--port", "1")
    assert code == 0 and "create the passkey of p_ana at http://localhost:1/invite#c=" in out
    done = requested(ana_node, ana)
    request = done["request"]
    cred = b64url_encode(credential_id(ana))
    key = webauthn.key_id_for_credential("p_ana", cred)
    assert done["key"] == key == request["key"] and "draft" not in done
    assert ana_node.home.load().credentials[cred].key == key
    assert ana_node.drafts() == []  # nothing drafted on her node
    assert keyrequest.parse(request["token"]) == keyrequest.KeyRequest(
        TEAM, "p_ana", key, ana.public_key()
    )
    # The CLI prints the waiting request again, with the same fingerprint.
    code, out, _ = run(capsys, ana_node.home, "key", "request", "--presence")
    assert code == 0 and request["token"] in out
    assert f"fingerprint: {request['phrase']}  ({request['fingerprint']})" in out
    assert len(request["phrase"].split()) == 8
    code, out, _ = run(
        capsys, ana_node.home, "key", "request", "--presence", "--new", "--port", "1"
    )
    assert code == 0 and "/invite#c=" in out

    # Luis adds her, then drafts her passkey's registration from the token.
    page = luis_mac.page()
    token = request["token"]
    register = ("key", "register", "--presence", "--port", "1", "--no-open")
    code, _, err = run(capsys, luis_mac.home, *register, "--person", "p_ana", "--request", token)
    assert code == 2 and "p_ana is not a member of team tm_new" in err
    added = made(page, "person.added", {"person": "p_ana", "name": "Ana"})
    granted = made(page, "role.granted", {"person": "p_ana", "role": "dev", "scope": "team"})
    code, _, err = run(capsys, luis_mac.home, *register, "--person", "p_bob", "--request", token)
    assert code == 2 and "the request is for p_ana, not p_bob" in err
    code, out, _ = run(capsys, luis_mac.home, *register, "--person", "p_ana", "--request", token)
    assert code == 0 and f"fingerprint: {request['phrase']}  ({request['fingerprint']})" in out
    assert "compare the words out loud with p_ana" in out and "/sign#s=" in out
    *_, registration = luis_mac.drafts()
    assert registration.person == "p_luis"
    assert registration.body["data"] == {
        "key": key,
        "key_class": "presence",
        "person": "p_ana",
        "public_key": ana.public_key(),
    }
    [summary] = [d for d in page.drafts() if d["id"] == registration.id]
    assert summary["context"]["fingerprint"] == request["fingerprint"]  # on the Sign page
    assert summary["context"]["fingerprint_phrase"] == request["phrase"]
    code, out, _ = run(capsys, luis_mac.home, *register, "--person", "p_ana", "--request", token)
    assert code == 0 and len(luis_mac.drafts()) == 3  # the same draft again
    assert registration.id is not None
    for draft_id in (added, granted, registration.id):
        signed(page, luis, draft_id)
    code, out, _ = run(capsys, luis_mac.home, *register, "--person", "p_ana", "--request", token)
    assert code == 0 and f"passkey {key} of p_ana is already registered" in out
    luis_mac.sync()

    # After sync, Ana's node signs with that passkey: her node and encryption keys.
    ana_node.sync()
    code, out, _ = run(capsys, ana_node.home, "key", "request", "--presence")
    assert code == 0 and f"p_ana has a passkey in team {TEAM} already ({key})" in out
    code, out, _ = run(
        capsys, ana_node.home, "key", "register", "--node", "--encryption", "--port", "1"
    )
    assert code == 0 and out.count("key.registered") == 2
    page = ana_node.page()
    for draft in page.drafts():
        signed(page, ana, draft["id"])
    doc = ana_node.doc()
    assert doc["keys"][key]["person"] == "p_ana"
    assert doc["keys"]["k_ana_mac"]["node"] == "n_ana_mac"
    assert doc["keys"]["k_ana_mac_x25519"]["key_class"] == "encryption"


def test_a_request_is_only_for_this_node_person_and_needs_the_team(
    tmp_path: Path, mac: tuple[Node, Person, str], capsys: pytest.CaptureFixture[str]
) -> None:
    luis_mac, luis, remote = mac
    ana_node = joined(tmp_path, remote, "n_ana_mac", "p_ana")
    someone_else = Invitation(TEAM, "p_bob", "p_bob", request=True)
    page = InvitePage(
        ana_node.client, issue_invitation(ana_node.home, ana_node.clock(), someone_else)
    )
    response = page.options()
    assert response.status_code == 403 and "acts for p_ana, not p_bob" in response.text
    mine = Invitation(TEAM, "p_ana", "p_ana", request=True)
    page = InvitePage(ana_node.client, issue_invitation(ana_node.home, ana_node.clock(), mine))
    response = page.register(Person("p_ana"))
    assert response.status_code == 200, response.text
    done = response.json()
    assert page.options().status_code == 401  # one passkey per request link
    # Luis cannot register it unless he may: a token for another team, a taken key id.
    token = done["request"]["token"]
    request = keyrequest.parse(token)
    other_team = keyrequest.KeyRequest("tm_other", "p_ana", request.key, request.public_key)
    register = ("key", "register", "--presence", "--person", "p_ana", "--port", "1")
    code, _, err = run(capsys, luis_mac.home, *register, "--request", other_team.token)
    assert code == 2 and "the request is for team tm_other, not tm_new" in err
    code, _, err = run(capsys, luis_mac.home, *register, "--request", "agatha-key-request.v1.x")
    assert code == 2 and "damaged" in err
    code, _, err = run(capsys, luis_mac.home, "key", "register", "--presence", "--node")
    assert code == 2 and "without the node options" in err
    code, _, err = run(capsys, luis_mac.home, "key", "register", "--person", "p_ana")
    assert code == 2 and "go with --presence" in err
    code, _, err = run(capsys, ana_node.home, "key", "request")
    assert code == 2 and "pass --presence" in err


# -- passkeys learned from the log -------------------------------------------------------


def test_a_second_computer_learns_the_passkeys_registered_through_the_mac(
    tmp_path: Path, mac: tuple[Node, Person, str], capsys: pytest.CaptureFixture[str]
) -> None:
    luis_mac, luis, remote = mac
    # A security key registered at the Mac, then the Mac's own passkey revoked.
    yubikey = Person("p_luis", device="yubikey")
    page = luis_mac.page()
    response = page.register_here(yubikey, TEAM)
    assert response.status_code == 200, response.text
    signed(page, luis, response.json()["draft"]["id"])
    mac_key = webauthn.key_id_for_credential("p_luis", b64url_encode(credential_id(luis)))
    revoked = made(page, "key.revoked", {"key": mac_key})
    signed(page, yubikey, revoked)
    luis_mac.sync()
    # On the Mac, its own revoked passkey, still in the map, is refused before anything
    # is stored: the browser may offer it among the discoverable ones.
    with TeamNode(luis_mac.home, TEAM) as node:
        draft = node.draft("initiative.created", {"title": "Later", "repos": [], "priority": 1})
        assert draft.id is not None
        response = sign_as(page, luis, draft.id)
        assert response.status_code == 403 and "not one of p_luis's" in response.text
        assert list(node.store.rows(Status.INVALID)) == []
    signed(page, yubikey, draft.id)

    air = joined(tmp_path, remote, "n_luis_air", "p_luis")
    assert air.home.load().credentials == {}
    code, out, _ = run(capsys, air.home, "key", "register", "--node", "--port", "1")
    assert code == 0
    [draft] = air.drafts()
    assert draft.id is not None
    page = air.page()
    options = page.options(draft.id).json()["publicKey"]
    assert options["allowCredentials"] == []  # the browser offers its discoverable passkeys

    # Refused before anything is stored: a revoked key, an unregistered one, another
    # person's passkey, a credential id that is not base64url.
    stranger = Person("p_luis", device="stranger")
    ana = Person("p_ana")
    for person, cred in (
        (luis, None),
        (stranger, None),
        (ana, None),
        (yubikey, b"\xff" * 1024),
    ):
        response = sign_as(page, person, draft.id, cred)
        assert response.status_code == 403, response.text
        assert "not one of p_luis's in this team" in response.text
    bad = assertion(yubikey, b"x") | {"credential_id": "not base64url!"}
    response = page.client.post(f"/api/drafts/{draft.id}/signature", json=bad, headers=page.headers)
    assert response.status_code == 403
    with TeamNode(air.home, TEAM) as node:
        assert list(node.store.rows(Status.INVALID)) == []
    assert air.home.load().credentials == {}

    # A wrong signature from a registered passkey is stored invalid, and not learned.
    response = page.client.post(
        f"/api/drafts/{draft.id}/signature",
        json=assertion(yubikey, b"another challenge"),
        headers=page.headers,
    )
    assert response.status_code == 422 and response.json()["status"] == "invalid"
    assert air.home.load().credentials == {}

    # The security key signs: the event is valid, and the map learns it.
    response = sign_as(page, yubikey, draft.id)
    assert response.status_code == 201 and response.json()["status"] == "valid", response.text
    yubikey_cred = b64url_encode(credential_id(yubikey))
    learned = air.home.load().credentials
    assert list(learned) == [yubikey_cred]
    key = webauthn.key_id_for_credential("p_luis", yubikey_cred)
    assert learned[yubikey_cred].key == key and learned[yubikey_cred].person == "p_luis"
    assert learned[yubikey_cred].public_key == yubikey.public_key()
    assert air.doc()["keys"]["k_luis_air"]["node"] == "n_luis_air"
    # From now on the node lists it, as a passkey registered here.
    code, _, _ = run(capsys, air.home, "key", "register", "--encryption", "--port", "1")
    [draft] = air.drafts()
    assert draft.id is not None
    options = page.options(draft.id).json()["publicKey"]
    assert options["allowCredentials"] == [{"type": "public-key", "id": yubikey_cred}]


def test_a_batch_signed_with_a_passkey_registered_elsewhere(
    tmp_path: Path, mac: tuple[Node, Person, str]
) -> None:
    luis_mac, luis, remote = mac
    air = joined(tmp_path, remote, "n_luis_air", "p_luis")
    with TeamNode(air.home, TEAM) as node:
        for title in ("Pilot", "Phase 7"):
            node.draft("initiative.created", {"title": title, "repos": [], "priority": 1})
    ids = [d.id for d in air.drafts() if d.id is not None]
    page = air.page()
    options = page.batch_options(TEAM, ids).json()["publicKey"]
    assert options["allowCredentials"] == []
    response = sign_batch_as(page, Person("p_luis", device="stranger"), ids)
    assert response.status_code == 403
    response = sign_batch_as(page, luis, ids)
    assert response.status_code == 201, response.text
    assert [r["status"] for r in response.json()["results"]] == ["valid", "valid"]
    assert list(air.home.load().credentials) == [b64url_encode(credential_id(luis))]


def test_no_passkey_anywhere_still_refuses_the_sign_options(
    tmp_path: Path, mac: tuple[Node, Person, str]
) -> None:
    _, _, remote = mac
    ana_node = joined(tmp_path, remote, "n_ana_mac", "p_ana")
    with TeamNode(ana_node.home, TEAM) as node:
        draft = node.draft("key.registered", node.key_draft()["data"])
    assert draft.id is not None
    response = ana_node.page().options(draft.id)
    assert response.status_code == 409 and "no passkey of p_ana" in response.text


# -- team join -------------------------------------------------------------------------


def test_team_join_says_what_the_person_lacks_and_what_comes_next(
    tmp_path: Path, mac: tuple[Node, Person, str], capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, remote = mac
    home = Home(tmp_path / "ana")
    home.init("n_ana_mac")
    join_argv = ("team", "join", "--log-remote", remote)
    code, out, err = run(capsys, home, *join_argv, "--person", "p_ana")
    assert code == 0 and "joined team tm_new" in out
    assert "warning: p_ana is not a member of the team yet" in err
    assert "warning: p_ana holds no role in the team" in err
    assert "warning: p_ana has no passkey in the team: run `agatha key request --presence`" in err
    assert "next: then `agatha key register --node --encryption`" in out

    luis_air = Home(tmp_path / "air")
    luis_air.init("n_luis_air")
    code, out, err = run(capsys, luis_air, *join_argv, "--person", "p_luis")
    assert code == 0 and "warning" not in err
    assert "next: `agatha key register --node --encryption` registers this node's keys" in out
