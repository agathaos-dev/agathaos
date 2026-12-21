"""Invitations and sign-in links on a hosted node (decisions 9fbbca7d and a1be013a,
docs/decisions/0161 and 0179).

p_luis (admin) invites p_dora by email. The admin signs her person and role, one
passkey prompt each (SPEC section 3), she opens the mailed link and reads her
inbox with no passkey, creates her passkey when she first signs, p_luis approves
it with one assertion, and she signs a decision. The admin may copy the link
instead of mailing it, issue a new one (the old one is revoked), and copy a
sign-in link for a member's new device. Nobody asks for a link by email. Mail
goes through a recording mailer; the messages match a recorded fixture.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.store import SQLiteEventStore
from agatha_node.api import create_app
from agatha_node.config import Home
from agatha_node.invites import Message, OutboxMailer
from agatha_node.team import TeamNode, join
from fastapi.testclient import TestClient
from nodekit import Person, bare_remote, registration, seed_log
from test_hosted import HOSTED, TEAM, HostedTeam, login, sign

FIXTURES = Path(__file__).parent / "fixtures" / "email"
SUBJECT = "Where drafts live"


class Recorder:
    def __init__(self) -> None:
        self.sent: list[Message] = []

    def send(self, message: Message) -> None:
        self.sent.append(message)

    def link(self, kind: str) -> str:
        found = re.search(rf"{re.escape(HOSTED)}/join#{kind}=([A-Za-z0-9_-]+)", self.sent[-1].text)
        assert found is not None, self.sent[-1].text
        return found.group(1)


class Clock:
    def __init__(self) -> None:
        self.ms = 1_800_000_000_000

    def __call__(self) -> int:
        return self.ms


@pytest.fixture
def team() -> HostedTeam:
    return HostedTeam()


@pytest.fixture
def home(tmp_path: Path, team: HostedTeam) -> Home:
    """p_luis (admin, decider) and p_server (observer) on a hosted node; a decision
    waits for its deciders."""
    seed = SQLiteEventStore(":memory:")
    team.create(seed, roles=("admin", "decider"))
    team.submit(seed, "person.added", {"person": "p_server", "name": "Server"})
    team.grant(seed, "p_server", "observer")
    team.submit(
        seed,
        "decision.proposed",
        {
            "subject": SUBJECT,
            "alternatives": [{"id": "a", "title": "Files"}, {"id": "b", "title": "SQLite"}],
            "recommended": "a",
            "scope": "team",
            "anchors": [],
        },
    )
    remote = bare_remote(tmp_path / "log.git")
    seed_log(remote, seed.valid_events(), tmp_path)
    home = Home(tmp_path / "server")
    home.init("n_server")
    join(home, remote, "p_server")
    config = home.load()
    config.hosted = HOSTED
    home.save(config)
    return home


@pytest.fixture
def mail() -> Recorder:
    return Recorder()


class Server:
    def __init__(self, home: Home, mail: Recorder) -> None:
        from agatha_node.access import AccountSessions

        self.clock = Clock()
        self.home = home
        self.app = create_app(
            home, logins=AccountSessions.open(home, now_ms=self.clock), mailer=mail
        )

    def client(self) -> TestClient:
        client = TestClient(self.app, base_url="https://testserver")
        client.headers["origin"] = HOSTED
        return client

    def signed_in(self, person: Person) -> TestClient:
        client = self.client()
        assert login(client, person).status_code == 200
        return client


@pytest.fixture
def server(home: Home, mail: Recorder) -> Server:
    return Server(home, mail)


def invite(client: TestClient, **fields: Any) -> Any:
    body = {"person": "p_dora", "name": "Dora", "role": "decider", "email": "Dora@Example.com "}
    return client.post(f"/api/t/{TEAM}/email-invitations", json={**body, **fields})


def approve(client: TestClient, person: Person, draft_ids: list[str]) -> Any:
    """Sign drafts with one batch assertion, as the Sign page does: the challenge of the
    node's batch options, one prompt of the person's authenticator."""
    response = client.post(f"/api/t/{TEAM}/webauthn/sign/batch/options", json={"drafts": draft_ids})
    assert response.status_code == 200, response.text
    options = response.json()["publicKey"]
    auth, client_data, sig = person.authenticator.assert_challenge(
        b64url_decode(options["challenge"])
    )
    return client.post(
        f"/api/t/{TEAM}/drafts/batch/signature",
        json={
            "drafts": draft_ids,
            "credential_id": b64url_encode(person.credential),
            "client": b64url_encode(client_data),
            "authenticator": b64url_encode(auth),
            "signature": b64url_encode(sig),
        },
    )


def state(home: Home) -> dict[str, Any]:
    with TeamNode(home, TEAM) as node:
        return node.refresh().doc


def test_invite_join_read_create_passkey_approve_and_sign(
    server: Server, team: HostedTeam, mail: Recorder
) -> None:
    luis, dora = team.person("p_luis"), Person("p_dora", origin=HOSTED)
    as_luis = server.signed_in(luis)

    # The admin invites: the person and role drafts, and the mail with its link.
    response = invite(as_luis)
    assert response.status_code == 201, response.text
    made = response.json()
    assert [d["type"] for d in made["drafts"]] == ["person.added", "role.granted"]
    assert made["invitation"]["email"] == "dora@example.com"
    assert made["invitation"]["state"] == "sent"
    [message] = mail.sent
    assert message.to == "dora@example.com"
    code = mail.link("i")
    assert made["url"] == f"{HOSTED}/join#i={code}"  # the same link, to copy

    # The link opens nothing before both are signed, and stays usable.
    as_dora = server.client()
    early = as_dora.post("/api/web/join", json={"code": code})
    assert early.status_code == 409 and "p_luis" in early.json()["detail"]
    # The admin approves both with one passkey prompt: an invitation batch.
    ids = [d["id"] for d in made["drafts"]]
    prompts = luis.authenticator.sign_count
    approved = approve(as_luis, luis, ids)
    assert approved.status_code == 201, approved.text
    assert [r["status"] for r in approved.json()["results"]] == ["valid", "valid"]
    assert luis.authenticator.sign_count == prompts + 1
    with TeamNode(server.home, TEAM) as node:
        rows = [node.store.get(i) for i in ids]
    signatures = [r.event["signature"] for r in rows if r is not None and r.event is not None]
    assert len(signatures) == 2 and signatures[0] == signatures[1]
    assert signatures[0]["scheme"] == "webauthn-es256-batch" and signatures[0]["batch"] == sorted(
        ids
    )
    doc = state(server.home)
    assert doc["persons"]["p_dora"]["added_by"] == ids[0]
    assert "decider" in doc["roles"]["p_dora"]["team"]
    assert not {i["event"] for i in doc["invalid_by_authority"]} & set(ids)

    # She opens the link: an account session, with no passkey, once.
    joined = as_dora.post("/api/web/join", json={"code": code})
    assert joined.status_code == 200, joined.text
    assert joined.json()["person"] == "p_dora" and joined.json()["invited_by"] == "p_luis"
    assert as_dora.post("/api/web/join", json={"code": code}).status_code == 401
    assert as_dora.get("/api").json()["persons"] == {TEAM: "p_dora"}
    inbox = as_dora.get(f"/api/t/{TEAM}/inbox/p_dora")
    assert inbox.status_code == 200, inbox.text
    [item] = [i for i in inbox.json()["items"] if i["entity"].get("subject") == SUBJECT]
    assert as_dora.get(f"/api/t/{TEAM}/passkey").json() == {
        "person": "p_dora",
        "state": "none",
        "approver": "p_luis",
    }
    listed = as_luis.get(f"/api/t/{TEAM}/email-invitations").json()["invitations"]
    assert [(i["person"], i["state"]) for i in listed] == [("p_dora", "used")]

    # She drafts her signature, then creates her passkey at the first signature.
    proposal = item["subject"]
    drafted = as_dora.post(
        f"/api/t/{TEAM}/drafts",
        json={"type": "decision.signed", "data": {"proposal": proposal, "choice": "a"}},
    )
    assert drafted.status_code == 201, drafted.text
    signature = drafted.json()["draft"]
    options = as_dora.post(f"/api/t/{TEAM}/webauthn/register/options")
    assert options.status_code == 200, options.text
    assert options.json()["person"] == "p_dora"
    challenge = b64url_decode(options.json()["publicKey"]["challenge"])
    created = as_dora.post(
        f"/api/t/{TEAM}/webauthn/register/verify",
        json=registration(dora, challenge, origin=HOSTED) | {"name": "Chrome on macOS"},
    )
    assert created.status_code == 200, created.text
    registered = created.json()["draft"]
    # The admin signs it, not her new passkey.
    assert registered["person"] == "p_luis" and registered["type"] == "key.registered"
    status = as_dora.get(f"/api/t/{TEAM}/passkey").json()
    assert status["state"] == "waiting" and status["approver"] == "p_luis"
    again = as_dora.post(f"/api/t/{TEAM}/webauthn/register/options")
    assert again.status_code == 409
    assert (
        as_dora.post("/api/webauthn/sign/options", json={"draft": registered["id"]}).status_code
        == 404
    )

    # One inbox item for the admin, with the device and the fingerprint.
    [waiting] = as_luis.get(f"/api/t/{TEAM}/inbox/p_luis").json()["registrations"]
    assert waiting["person"] == "p_dora" and waiting["device"] == "Chrome on macOS"
    assert re.fullmatch(r"[0-9a-f]{4}( [0-9a-f]{4}){4}", waiting["fingerprint"])
    # P15.23: the words she and the admin can compare, the same on both sides.
    assert re.fullmatch(r"[a-z]+( [a-z]+){7}", waiting["fingerprint_phrase"])
    assert waiting["fingerprint_phrase"] == registered["context"]["fingerprint_phrase"]
    assert waiting["phrase"] == registered["phrase"]
    assert waiting["draft"] == registered["id"]
    approved = sign(as_luis, luis, registered["id"])  # one assertion
    assert approved.status_code == 201, approved.text
    assert as_dora.get(f"/api/t/{TEAM}/passkey").json()["state"] == "active"

    # Her draft was rebuilt on top of the registration; her session still stands,
    # and she signs the decision with her passkey.
    [rebuilt] = as_dora.get("/api/drafts").json()["drafts"]
    assert rebuilt["id"] != signature["id"] and rebuilt["data"] == signature["data"]
    signed = sign(as_dora, dora, rebuilt["id"])
    assert signed.status_code == 201, signed.text
    doc = state(server.home)
    key = registered["data"]["key"]
    assert doc["keys"][key]["person"] == "p_dora"
    with TeamNode(server.home, TEAM) as node:
        stored = node.store.get(signed.json()["id"])
        registration_event = node.store.get(doc["keys"][key]["registered_by"])
    assert stored is not None and stored.event is not None
    assert stored.event["actor"] == {"kind": "person", "person": "p_dora"}
    assert stored.event["signature"]["key"] == key
    assert registration_event is not None and registration_event.event is not None
    assert registration_event.event["actor"]["person"] == "p_luis"


def test_the_admin_copies_an_invitation_link_with_no_address(
    server: Server, team: HostedTeam, mail: Recorder
) -> None:
    luis = team.person("p_luis")
    as_luis = server.signed_in(luis)
    made = invite(as_luis, email=None).json()
    assert mail.sent == [] and made["invitation"]["email"] == ""
    for draft in made["drafts"]:
        assert sign(as_luis, luis, draft["id"]).status_code == 201
    code = made["url"].removeprefix(f"{HOSTED}/join#i=")
    joined = server.client().post("/api/web/join", json={"code": code})
    assert joined.status_code == 200, joined.text
    assert joined.json()["person"] == "p_dora"


def test_a_new_link_revokes_the_old_code(server: Server, team: HostedTeam, mail: Recorder) -> None:
    luis = team.person("p_luis")
    as_luis = server.signed_in(luis)
    made = invite(as_luis).json()
    for draft in made["drafts"]:
        assert sign(as_luis, luis, draft["id"]).status_code == 201
    old = made["url"].removeprefix(f"{HOSTED}/join#i=")

    server.clock.ms += 1000
    renewed = as_luis.post(f"/api/t/{TEAM}/email-invitations/p_dora/link")
    assert renewed.status_code == 201, renewed.text
    fresh = renewed.json()["url"].removeprefix(f"{HOSTED}/join#i=")
    assert fresh != old and renewed.json()["invitation"]["email"] == "dora@example.com"
    assert len(mail.sent) == 2 and mail.link("i") == fresh  # a provider is configured
    # The old code opens nothing; the new one opens a session once.
    assert server.client().post("/api/web/join", json={"code": old}).status_code == 401
    assert server.client().post("/api/web/join", json={"code": fresh}).status_code == 200
    assert server.client().post("/api/web/join", json={"code": fresh}).status_code == 401
    listed = as_luis.get(f"/api/t/{TEAM}/email-invitations").json()
    assert [(i["person"], i["state"]) for i in listed["invitations"]] == [("p_dora", "used")]
    assert listed["email"] is True
    # A used invitation gets no new link: the member gets a sign-in link instead.
    again = as_luis.post(f"/api/t/{TEAM}/email-invitations/p_dora/link")
    assert again.status_code == 409
    assert as_luis.post(f"/api/t/{TEAM}/email-invitations/p_eva/link").status_code == 404


def test_a_member_sign_in_link_signs_in_once_and_expires(
    server: Server, team: HostedTeam, mail: Recorder
) -> None:
    luis = team.person("p_luis")
    as_luis = server.signed_in(luis)
    for draft in invite(as_luis).json()["drafts"]:
        assert sign(as_luis, luis, draft["id"]).status_code == 201

    made = as_luis.post(f"/api/t/{TEAM}/sign-in-links", json={"person": "p_dora"})
    assert made.status_code == 201, made.text
    assert made.json()["expires_ms"] == server.clock.ms + 15 * 60 * 1000
    code = made.json()["url"].removeprefix(f"{HOSTED}/join#e=")
    assert len(mail.sent) == 1  # copied, not mailed
    anyone = server.client()
    signed_in = anyone.post("/api/login/email/redeem", json={"code": code})
    assert signed_in.status_code == 200, signed_in.text
    assert signed_in.json()["logins"] == [{"team": TEAM, "person": "p_dora"}]
    assert anyone.get(f"/api/t/{TEAM}/inbox/p_dora").status_code == 200
    # It decides nothing: an admin action is refused, as for any non-admin.
    refused = anyone.post(
        f"/api/t/{TEAM}/drafts",
        json={"type": "person.added", "data": {"person": "p_eva", "name": "Eva"}},
    )
    assert refused.status_code == 403
    # Once only.
    assert server.client().post("/api/login/email/redeem", json={"code": code}).status_code == 401

    # Expired after 15 minutes.
    late = as_luis.post(f"/api/t/{TEAM}/sign-in-links", json={"person": "p_dora"}).json()
    server.clock.ms += 15 * 60 * 1000
    late_code = late["url"].removeprefix(f"{HOSTED}/join#e=")
    assert (
        server.client().post("/api/login/email/redeem", json={"code": late_code}).status_code == 401
    )

    # Only an admin issues one, and only for a member with a role.
    assert anyone.post(f"/api/t/{TEAM}/sign-in-links", json={"person": "p_dora"}).status_code == 403
    assert as_luis.post(f"/api/t/{TEAM}/sign-in-links", json={"person": "p_eva"}).status_code == 404


def test_nobody_asks_for_a_sign_in_link_by_email(
    server: Server, team: HostedTeam, mail: Recorder
) -> None:
    """Decision a1be013a: the route is gone, with a reason, and mails nothing."""
    luis = team.person("p_luis")
    as_luis = server.signed_in(luis)
    for draft in invite(as_luis).json()["drafts"]:
        assert sign(as_luis, luis, draft["id"]).status_code == 201
    response = server.client().post("/api/login/email", json={"email": "dora@example.com"})
    assert response.status_code == 410
    assert "ask an admin" in response.json()["detail"]
    assert len(mail.sent) == 1


def test_a_role_revoked_ends_an_email_session(
    server: Server, team: HostedTeam, mail: Recorder
) -> None:
    luis = team.person("p_luis")
    as_luis = server.signed_in(luis)
    for draft in invite(as_luis).json()["drafts"]:
        assert sign(as_luis, luis, draft["id"]).status_code == 201
    as_dora = server.client()
    assert as_dora.post("/api/web/join", json={"code": mail.link("i")}).status_code == 200
    revoke = as_luis.post(
        f"/api/t/{TEAM}/drafts",
        json={
            "type": "role.revoked",
            "data": {"person": "p_dora", "role": "decider", "scope": "team"},
        },
    )
    assert sign(as_luis, luis, revoke.json()["draft"]["id"]).status_code == 201
    assert as_dora.get(f"/api/t/{TEAM}/inbox/p_dora").status_code == 401
    # Nor does a sign-in link reach a person with no role.
    assert (
        as_luis.post(f"/api/t/{TEAM}/sign-in-links", json={"person": "p_dora"}).status_code == 404
    )


def test_only_an_admin_invites_and_reads_invitations(server: Server, team: HostedTeam) -> None:
    luis = team.person("p_luis")
    as_luis = server.signed_in(luis)
    assert invite(as_luis, email="nope").status_code == 422
    assert invite(as_luis, name="").status_code == 422
    assert invite(as_luis, person="dora").status_code == 422
    assert (
        server.client()
        .post(
            f"/api/t/{TEAM}/email-invitations",
            json={"person": "p_dora", "name": "Dora", "role": "dev", "email": "d@example.com"},
        )
        .status_code
        == 401
    )
    # Sending again keeps the waiting drafts and issues a new link.
    first = invite(as_luis).json()
    server.clock.ms += 1000
    second = invite(as_luis).json()
    assert len(first["drafts"]) == 2 and second["drafts"] == []
    assert first["invitation"]["id"] != second["invitation"]["id"]
    assert first["url"] != second["url"]


def test_without_an_email_provider_settings_offers_no_email(home: Home) -> None:
    """A node with no mailer passed in writes mail to outbox/ only: it says so."""
    from agatha_node.access import AccountSessions

    app = create_app(home, logins=AccountSessions.open(home))
    client = TestClient(app, base_url="https://testserver")
    client.headers["origin"] = HOSTED
    assert login(client, HostedTeam().person("p_luis")).status_code == 200
    assert client.get(f"/api/t/{TEAM}/email-invitations").json()["email"] is False


def test_a_local_node_has_no_email_routes(tmp_path: Path) -> None:
    home = Home(tmp_path / "local")
    home.init("n_local")
    client = TestClient(create_app(home))
    assert client.post("/api/login/email", json={"email": "a@example.com"}).status_code == 404
    assert client.post("/api/web/join", json={"code": "x"}).status_code == 404


def test_messages_match_the_recorded_fixture(
    server: Server, team: HostedTeam, mail: Recorder
) -> None:
    """What reaches the provider: the recorded messages, links masked."""
    luis = team.person("p_luis")
    as_luis = server.signed_in(luis)
    for draft in invite(as_luis).json()["drafts"]:
        assert sign(as_luis, luis, draft["id"]).status_code == 201
    masked = [
        {
            "to": m.to,
            "subject": m.subject,
            "text": re.sub(r"#([ie])=[A-Za-z0-9_-]+", r"#\1=<code>", m.text),
        }
        for m in mail.sent
    ]
    recorded = json.loads((FIXTURES / "messages.json").read_text(encoding="utf-8"))
    assert masked == recorded


def test_the_outbox_mailer_keeps_messages_for_the_owner_only(tmp_path: Path) -> None:
    home = Home(tmp_path / "h")
    home.init("n_h")
    OutboxMailer(home).send(Message("a@example.com", "Hi", "Body"))
    [path] = (home.root / "outbox").glob("*.json")
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text()) == {"to": "a@example.com", "subject": "Hi", "text": "Body"}
