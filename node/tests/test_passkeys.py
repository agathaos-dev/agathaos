"""Passkey routes: register the founder, found a team, sign drafts as the web page does."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import batch_challenge, event_path, webauthn_challenge
from agatha_core.validate import Status
from agatha_node import drafts, webauthn
from agatha_node.access import issue_code
from agatha_node.api import create_app
from agatha_node.config import Home
from agatha_node.team import TeamNode
from fastapi.testclient import TestClient
from nodekit import (
    FLAG_AT,
    FLAG_UP,
    FLAG_UV,
    ORIGIN,
    T0,
    Page,
    Person,
    bare_remote,
    cose_es256,
    credential_id,
    git,
    registration,
)

TEAM = "tm_new"


class Clock:
    def __init__(self) -> None:
        self.ms = T0

    def __call__(self) -> int:
        self.ms += 1000
        return self.ms


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def home(tmp_path: Path) -> Home:
    home = Home(tmp_path / "h")
    home.init("n_luis_mac")
    return home


@pytest.fixture
def remote(tmp_path: Path) -> str:
    return bare_remote(tmp_path / "log.git")


@pytest.fixture
def client(home: Home, clock: Clock) -> TestClient:
    return TestClient(create_app(home, now_ms=clock))


def start_team(home: Home, remote: str, clock: Clock) -> drafts.Draft:
    """What `agatha team create` leaves: a team creation waiting for a passkey."""
    return drafts.create_team(
        home, TEAM, "New team", "p_luis", remote, [ORIGIN], "n_luis_mac", clock()
    )


def founded(home: Home, remote: str, client: TestClient, clock: Clock) -> tuple[Page, Person]:
    start_team(home, remote, clock)
    page = Page(client, issue_code(home, clock()))
    luis = Person("p_luis")
    assert page.register(luis, TEAM).status_code == 200
    [creation] = page.drafts()
    assert page.sign(luis, creation["id"]).status_code == 201
    return page, luis


def test_register_found_and_sign_the_founder_drafts(
    home: Home, remote: str, client: TestClient, clock: Clock, tmp_path: Path
) -> None:
    assert client.get("/api").json()["teams"] == []
    start_team(home, remote, clock)
    page = Page(client, issue_code(home, clock()))
    [creation] = page.drafts()
    assert creation["type"] == "team.created" and not creation["ready"]
    assert creation["id"] is None and creation["log_remote"] == remote
    assert creation["origins"] == [ORIGIN]  # where a page may ask for its passkey

    response = client.post(
        "/api/webauthn/register/options", json={"team": TEAM}, headers=page.headers
    )
    options = response.json()["publicKey"]
    assert options["rp"] == {"id": "localhost", "name": "Agatha"}
    assert options["pubKeyCredParams"] == [{"type": "public-key", "alg": -7}]
    assert options["authenticatorSelection"] == {
        "residentKey": "required",
        "requireResidentKey": True,
        "userVerification": "required",
    }
    assert options["attestation"] == "none" and options["user"]["name"] == "p_luis"

    luis = Person("p_luis")
    verified = page.register(luis, TEAM)
    assert verified.status_code == 200, verified.text
    key = verified.json()["key"]
    cred = b64url_encode(credential_id(luis))
    assert home.load().credentials[cred].key == key
    [creation] = page.drafts()
    assert creation["ready"] and creation["data"]["initial_key"]["key"] == key
    assert creation["data"]["initial_key"]["public_key"] == luis.public_key()

    options = page.options(creation["id"]).json()["publicKey"]
    assert b64url_decode(options["challenge"]) == webauthn_challenge(creation["id"])
    assert options["rpId"] == "localhost" and options["userVerification"] == "required"
    assert options["allowCredentials"] == [{"type": "public-key", "id": cred}]

    signed = page.sign(luis, creation["id"])
    assert signed.status_code == 201, signed.text
    body = signed.json()
    assert body["status"] == "valid" and body["sync_error"] is None
    assert [d["type"] for d in body["drafts"]] == ["role.granted", "role.granted", "key.registered"]
    # The app was created before the team existed: config is reloaded.
    assert client.get("/api").json()["teams"] == [TEAM]
    assert client.get(f"/api/t/{TEAM}/state").json()["team"]["id"] == TEAM
    clone = tmp_path / "check"
    git(tmp_path, "clone", "-q", remote, "check")
    assert (clone / event_path(creation["id"])).exists()

    decider, dev, node_key = page.drafts()
    assert dev["blocked_by"] == [decider["short"]]
    assert [d["origins"] for d in (decider, dev, node_key)] == [[ORIGIN]] * 3
    refused = page.sign(luis, dev["id"])
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        f"sign or discard draft {decider['short']} first: this draft needs it"
    )
    for draft in (decider, dev, node_key):
        response = page.sign(luis, draft["id"])
        assert response.status_code == 201 and response.json()["status"] == "valid"
    assert page.drafts() == []
    with TeamNode(home, TEAM) as node:
        state = node.refresh().doc
        assert node.node_key_registered()
    assert state["roles"]["p_luis"]["team"] == ["admin", "decider", "dev"]
    assert state["invalid_by_authority"] == []


def test_a_signature_without_user_verification_is_stored_invalid(
    home: Home, remote: str, client: TestClient, clock: Clock
) -> None:
    page, luis = founded(home, remote, client, clock)
    decider = page.drafts()[0]
    response = page.sign(luis, decider["id"], flags=FLAG_UP)
    assert response.status_code == 422
    assert response.json()["reason"] == "webauthn_user_verified"
    with TeamNode(home, TEAM) as node:
        [row] = node.store.rows(Status.INVALID)
        assert row.id == decider["id"]  # stored and flagged, never dropped
    assert page.drafts()[0]["id"] == decider["id"]  # the draft waits for a good signature
    assert page.sign(luis, decider["id"]).status_code == 201


def test_codes_and_tokens(home: Home, remote: str, client: TestClient, clock: Clock) -> None:
    code = issue_code(home, clock())
    entered = client.post("/api/web/session", json={"code": code})
    assert entered.status_code == 200
    # An HttpOnly cookie, never a token a script can read (decision ec1fecee).
    cookie = entered.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "token" not in entered.json()
    client.cookies.clear()
    again = client.post("/api/web/session", json={"code": code})
    assert again.status_code == 401 and "run the agatha command again" in again.json()["detail"]
    assert client.get("/api/drafts").status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert client.get("/api/drafts", headers=bad).status_code == 401
    api_token = {"Authorization": f"Bearer {home.load().api_token}"}
    assert client.get("/api/drafts", headers=api_token).status_code == 200

    page, _ = founded(home, remote, client, clock)
    # A web session reaches only the draft and passkey routes.
    assert (
        client.post(f"/api/t/{TEAM}/events", content=b"{}", headers=page.headers).status_code == 401
    )
    agent = {"type": "signal.raised", "actor": {"kind": "agent", "tool": "claude-code"}, "data": {}}
    assert (
        client.post(f"/api/t/{TEAM}/agent/events", json=agent, headers=page.headers).status_code
        == 401
    )


def test_a_new_team_needs_an_empty_log_remote(
    home: Home, client: TestClient, clock: Clock, tmp_path: Path
) -> None:
    used = bare_remote(tmp_path / "used.git")
    git(tmp_path, "clone", "-q", used, "w")
    (tmp_path / "w" / "README").write_text("x")
    git(tmp_path / "w", "add", "README")
    git(tmp_path / "w", "commit", "-q", "-m", "init")
    git(tmp_path / "w", "push", "-q", "origin", "HEAD:refs/heads/main")
    start_team(home, used, clock)
    page = Page(client, issue_code(home, clock()))
    luis = Person("p_luis")
    page.register(luis, TEAM)
    [creation] = page.drafts()
    response = page.sign(luis, creation["id"])
    assert response.status_code == 409 and "already has a main branch" in response.json()["detail"]
    assert client.get("/api").json()["teams"] == []


def test_registration_refusals(home: Home, remote: str, client: TestClient, clock: Clock) -> None:
    start_team(home, remote, clock)
    page = Page(client, issue_code(home, clock()))
    luis = Person("p_luis")
    other = Person("p_other")
    cases: dict[str, dict[str, Any]] = {
        "origin": {"origin": "http://localhost:9999"},
        "verification": {"flags": FLAG_UP | FLAG_AT},
        "attested credential": {"flags": FLAG_UP | FLAG_UV},
        "credential id": {},
        "public key": {"cose": cose_es256(other.authenticator.public_key_raw())},
        "webauthn.create": {"type_": "webauthn.get"},
    }
    for expected, options in cases.items():
        if expected == "credential id":
            # The attested credential id differs from the one sent.
            response = client.post(
                "/api/webauthn/register/options", json={"team": TEAM}, headers=page.headers
            )
            challenge = b64url_decode(response.json()["publicKey"]["challenge"])
            body = {"team": TEAM, **registration(luis, challenge, cred=b"x" * 16)}
            body["credential_id"] = b64url_encode(b"y" * 16)
            response = client.post("/api/webauthn/register/verify", json=body, headers=page.headers)
        else:
            response = page.register(luis, TEAM, **options)
        assert response.status_code == 422, (expected, response.text)
        assert expected in response.json()["detail"], (expected, response.json())
    stale = {"team": TEAM, **registration(luis, b"0" * 32)}
    response = client.post("/api/webauthn/register/verify", json=stale, headers=page.headers)
    assert response.status_code == 409  # no registration in progress
    assert home.load().credentials == {}


def test_public_key_is_the_point_at_the_end_of_the_spki() -> None:
    luis = Person("p_luis")
    body = registration(luis, b"c" * 32)
    spki = b64url_decode(body["public_key"])
    point = webauthn.public_key_from_spki(spki)
    assert point == spki[-65:] == luis.authenticator.public_key_raw()
    with pytest.raises(webauthn.RegistrationError):
        webauthn.public_key_from_spki(b"\x30\x00")
    key = webauthn.key_id_for_credential("p_luis", body["credential_id"])
    digest = hashlib.sha256(body["credential_id"].encode()).hexdigest()[:8]
    assert key == f"k_luis_{digest}"


def test_a_second_passkey_for_an_existing_team(
    home: Home, remote: str, client: TestClient, clock: Clock
) -> None:
    page, luis = founded(home, remote, client, clock)
    for draft in page.drafts():
        assert page.sign(luis, draft["id"]).status_code == 201
    phone = Person("p_luis")
    phone.authenticator = type(luis.authenticator)("phone", ORIGIN)
    response = client.post(f"/api/t/{TEAM}/webauthn/register/options", headers=page.headers)
    challenge = b64url_decode(response.json()["publicKey"]["challenge"])
    body = registration(phone, challenge, cred=b"phone-credential")
    response = client.post(
        f"/api/t/{TEAM}/webauthn/register/verify", json=body, headers=page.headers
    )
    assert response.status_code == 200, response.text
    draft = response.json()["draft"]
    assert draft["type"] == "key.registered" and draft["data"]["key_class"] == "presence"
    options = page.options(draft["id"]).json()["publicKey"]
    # Only the registered passkey can sign until the new key is in the log.
    assert [c["id"] for c in options["allowCredentials"]] == [b64url_encode(credential_id(luis))]
    assert page.sign(luis, draft["id"]).status_code == 201
    with TeamNode(home, TEAM) as node:
        assert draft["data"]["key"] in node.refresh().doc["keys"]


def test_discard_and_team_routes(home: Home, remote: str, client: TestClient, clock: Clock) -> None:
    page, _ = founded(home, remote, client, clock)
    decider, dev, node_key = page.drafts()
    response = client.delete(f"/api/drafts/{decider['id']}", headers=page.headers)
    assert response.status_code == 200
    body = response.json()
    assert body["discarded"] == [decider["id"]]
    assert [r["from"] for r in body["rebuilt"]] == [dev["id"], node_key["id"]]
    assert [d["id"] for d in page.drafts()] == [r["to"] for r in body["rebuilt"]]
    first = body["rebuilt"][0]["to"]
    other_team = client.post(
        "/api/t/tm_other/webauthn/sign/options", json={"draft": first}, headers=page.headers
    )
    assert other_team.status_code == 404
    same_team = client.post(
        f"/api/t/{TEAM}/webauthn/sign/options", json={"draft": first}, headers=page.headers
    )
    assert same_team.status_code == 200
    assert client.delete("/api/drafts/sha256:" + "0" * 64, headers=page.headers).status_code == 404


def test_signing_needs_a_passkey_of_the_drafts_person(
    home: Home, remote: str, client: TestClient, clock: Clock
) -> None:
    page, luis = founded(home, remote, client, clock)
    decider = page.drafts()[0]
    auth, client_data, sig = luis.authenticator.assert_challenge(webauthn_challenge(decider["id"]))
    body = {
        "credential_id": b64url_encode(b"unknown"),
        "authenticator": b64url_encode(auth),
        "client": b64url_encode(client_data),
        "signature": b64url_encode(sig),
    }
    response = client.post(
        f"/api/drafts/{decider['id']}/signature", json=body, headers=page.headers
    )
    assert response.status_code == 403
    assert json.loads(response.text)["detail"].startswith("this passkey is not one of p_luis")


def test_a_compressed_public_key_is_refused_not_a_server_error() -> None:
    from cryptography.hazmat.primitives import serialization

    luis = Person("p_luis")
    compressed = luis.authenticator.private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.CompressedPoint
    )
    spki_prefix = bytes.fromhex("3039301306072a8648ce3d020106082a8648ce3d030107032200")
    with pytest.raises(webauthn.RegistrationError, match="uncompressed"):
        webauthn.public_key_from_spki(spki_prefix + compressed)


# -- batch signatures (decision 0113) ------------------------------------------------


def signed_founder(
    home: Home, remote: str, client: TestClient, clock: Clock
) -> tuple[Page, Person]:
    """A founded team whose founder drafts (roles and node key, each signed alone) are signed."""
    page, luis = founded(home, remote, client, clock)
    for draft in page.drafts():
        assert page.sign(luis, draft["id"]).status_code == 201
    return page, luis


def plan_drafts(home: Home, clock: Clock, tasks: int = 2) -> list[drafts.Draft]:
    """An initiative and its tasks, drafted as the CLI does: a chain of drafts."""
    with TeamNode(home, TEAM, now_ms=clock) as node:
        initiative = node.draft(
            "initiative.created",
            {"title": "Phase 6", "repos": ["github.com/acme/api"], "priority": 1},
        )
        assert initiative.id is not None
        made = [initiative]
        for i in range(tasks):
            made.append(node.draft("task.created", {"initiative": initiative.id, "title": f"T{i}"}))
    return made


def ids_of(made: list[drafts.Draft]) -> list[str]:
    return [d.id for d in made if d.id is not None]


def test_batch_options_challenge_is_that_of_the_sorted_ids(
    home: Home, remote: str, client: TestClient, clock: Clock
) -> None:
    page, luis = signed_founder(home, remote, client, clock)
    ids = ids_of(plan_drafts(home, clock))
    response = page.batch_options(TEAM, list(reversed(ids)))  # any order: a batch is a set
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["batch"] == sorted(ids)
    assert [d["id"] for d in body["drafts"]] == ids  # signing order: the order they were made
    options = body["publicKey"]
    assert b64url_decode(options["challenge"]) == batch_challenge(sorted(ids))
    assert (
        b64url_decode(options["challenge"])
        == hashlib.sha256(("agatha/v0:batch:" + ",".join(sorted(ids))).encode()).digest()
    )
    assert options["allowCredentials"] == [
        {"type": "public-key", "id": b64url_encode(credential_id(luis))}
    ]
    assert options["rpId"] == "localhost" and options["userVerification"] == "required"


def test_batch_refusals(
    home: Home, remote: str, client: TestClient, clock: Clock, tmp_path: Path
) -> None:
    page, luis = founded(home, remote, client, clock)
    decider, dev, _ = page.drafts()
    # Roles join a batch only beside the person.added of their person (decision e8b629c5).
    excluded = page.batch_options(TEAM, [decider["id"], dev["id"]])
    assert excluded.status_code == 422
    assert "exactly one person.added" in excluded.json()["detail"]
    for draft in page.drafts():
        assert page.sign(luis, draft["id"]).status_code == 201
    with TeamNode(home, TEAM, now_ms=clock) as node:
        ana = node.draft("person.added", {"person": "p_ana", "name": "Ana"})
        work = node.draft("initiative.created", {"title": "X", "repos": [], "priority": 1})
        luis_dev = node.draft("role.granted", {"person": "p_luis", "role": "dev", "scope": "team"})
    for ids, detail in (
        (ids_of([ana, work]), "initiative.created does not join an invitation batch"),
        (ids_of([ana, work, luis_dev]), "sign these drafts one by one"),
    ):
        response = page.batch_options(TEAM, ids)
        assert response.status_code == 422 and detail in response.json()["detail"], response.text
    for made_draft in (luis_dev, work, ana):
        assert made_draft.id is not None
        deleted = client.delete(f"/api/drafts/{made_draft.id}", headers=page.headers)
        assert deleted.status_code < 300

    made = ids_of(plan_drafts(home, clock, tasks=32))
    initiative, first, second = made[:3]
    cases: dict[str, tuple[list[str], int, str]] = {
        "one draft": ([initiative], 422, "2 to 32 drafts"),
        "33 drafts": (made, 422, "2 to 32 drafts"),
        "repeats": ([initiative, initiative, first], 422, "twice"),
        "unknown": ([initiative, "sha256:" + "0" * 64], 404, "no draft"),
        "needs": (
            [first, second],
            409,
            f"sign or discard draft {drafts.short_id(initiative)} first, or add it to the "
            f"batch: draft {drafts.short_id(first)} needs it",
        ),
    }
    for case, (ids, status, detail) in cases.items():
        response = page.batch_options(TEAM, ids)
        assert response.status_code == status, (case, response.text)
        assert detail in response.json()["detail"], (case, response.json())
        signature = luis.authenticator.batch_signature_for(sorted(ids), luis.key)
        signed = client.post(
            f"/api/t/{TEAM}/drafts/batch/signature",
            json={
                "drafts": ids,
                "credential_id": b64url_encode(credential_id(luis)),
                "authenticator": signature["authenticator"],
                "client": signature["client"],
                "signature": signature["value"],
            },
            headers=page.headers,
        )
        assert signed.status_code == status, (case, signed.text)
    assert page.batch_options(TEAM, made[:32]).status_code == 200  # the bound itself
    # Two tasks need their initiative, not each other: one can be left out.
    assert page.batch_options(TEAM, [initiative, second]).status_code == 200

    # A second team on this node: its drafts never join a batch of the first.
    two = bare_remote(tmp_path / "two.git")
    drafts.create_team(home, "tm_two", "Two", "p_luis", two, [ORIGIN], "n_luis_mac", clock())
    assert page.register(luis, "tm_two").status_code == 200
    [creation] = [d for d in page.drafts() if d["type"] == "team.created"]
    assert page.sign(luis, creation["id"]).status_code == 201
    other = next(d for d in page.drafts() if d["team"] == "tm_two")
    mixed = page.batch_options(TEAM, [initiative, other["id"]])
    assert mixed.status_code == 404 and f"in team {TEAM}" in mixed.json()["detail"]
    nowhere = page.batch_options("tm_none", [initiative, first])
    assert nowhere.status_code == 404
    with TeamNode(home, TEAM) as node:
        schemes = {r.event["signature"]["scheme"] for r in node.store.rows() if r.event}
    assert "webauthn-es256-batch" not in schemes  # every refusal stored nothing
    assert len([d for d in page.drafts() if d["team"] == TEAM]) == 33


def test_batch_signs_three_drafts_in_order_with_one_assertion(
    home: Home, remote: str, client: TestClient, clock: Clock
) -> None:
    page, luis = signed_founder(home, remote, client, clock)
    made = plan_drafts(home, clock)
    ids = ids_of(made)
    before = luis.authenticator.sign_count
    response = page.sign_batch(luis, TEAM, [ids[2], ids[0], ids[1]])
    assert response.status_code == 201, response.text
    assert luis.authenticator.sign_count == before + 1
    body = response.json()
    assert body["team"] == TEAM and body["batch"] == sorted(ids)
    assert [(r["id"], r["short"], r["status"]) for r in body["results"]] == [
        (d.id, d.short, "valid") for d in made
    ]
    assert page.drafts() == []
    with TeamNode(home, TEAM) as node:
        rows = [r for r in node.store.rows() if r.id in ids]
        state = node.state().doc
    assert [r.id for r in sorted(rows, key=lambda r: r.seq)] == ids  # submitted in seq order
    assert all(r.status is Status.VALID for r in rows)
    signatures = [r.event["signature"] for r in rows if r.event is not None]
    assert {s["scheme"] for s in signatures} == {"webauthn-es256-batch"}
    assert all(s == signatures[0] for s in signatures) and signatures[0]["batch"] == sorted(ids)
    [initiative] = state["initiatives"].values()
    assert initiative["title"] == "Phase 6" and len(initiative["tasks"]) == 2
    assert state["invalid_by_authority"] == []
    # The projection tables were refreshed: /state shows them.
    shown = client.get(f"/api/t/{TEAM}/state").json()
    assert list(shown["initiatives"]) == [ids[0]]


def test_an_assertion_over_another_list_stores_only_the_first_event_invalid(
    home: Home, remote: str, client: TestClient, clock: Clock
) -> None:
    page, luis = signed_founder(home, remote, client, clock)
    ids = ids_of(plan_drafts(home, clock))
    response = page.sign_batch(luis, TEAM, ids, signed=ids[:2])
    assert response.status_code == 422, response.text
    results = response.json()["results"]
    assert [(r["id"], r["status"]) for r in results] == [
        (ids[0], "invalid"),
        (ids[1], "not_submitted"),
        (ids[2], "not_submitted"),
    ]
    assert results[0]["reason"] == "webauthn_challenge"
    with TeamNode(home, TEAM) as node:
        [row] = [r for r in node.store.rows() if r.id in ids]  # stored and flagged, never dropped
        assert (row.id, row.status, row.reason) == (ids[0], Status.INVALID, "webauthn_challenge")
    assert [d["id"] for d in page.drafts()] == ids  # every draft waits for a good signature
    again = page.sign_batch(luis, TEAM, ids)
    assert again.status_code == 201, again.text
    assert {r["status"] for r in again.json()["results"]} == {"valid"}
    assert page.drafts() == []


def test_a_batch_needs_a_passkey_of_the_drafts_person(
    home: Home, remote: str, client: TestClient, clock: Clock
) -> None:
    page, luis = signed_founder(home, remote, client, clock)
    ids = ids_of(plan_drafts(home, clock))
    signature = luis.authenticator.batch_signature_for(sorted(ids), luis.key)
    body = {
        "drafts": ids,
        "credential_id": b64url_encode(b"unknown"),
        "authenticator": signature["authenticator"],
        "client": signature["client"],
        "signature": signature["value"],
    }
    response = client.post(f"/api/t/{TEAM}/drafts/batch/signature", json=body, headers=page.headers)
    assert response.status_code == 403
    assert response.json()["detail"].startswith("this passkey is not one of p_luis")
    assert len(page.drafts()) == 3


def test_a_recorded_registration_verifies_with_the_key_read_from_its_attestation() -> None:
    """web/src/fixtures/attestation-none.json: a recorded Chrome registration. When a
    passkey manager answers null to getPublicKey() (LastPass), the page sends the SPKI
    it builds from the COSE key in attestationObject (web/src/webauthn.ts); the node
    takes it as the key of the credential."""
    path = Path(__file__).resolve().parents[2] / "web/src/fixtures/attestation-none.json"
    recorded = json.loads(path.read_text())
    origin, point = webauthn.verify_registration(
        origins=[recorded["origin"]],
        challenge=b64url_decode(recorded["challenge"]),
        credential_id=recorded["rawId"],
        client=recorded["clientDataJSON"],
        authenticator=recorded["authData"],
        public_key=recorded["spki"],
    )
    assert origin == recorded["origin"] and len(point) == 65
