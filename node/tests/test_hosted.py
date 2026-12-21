"""Hosted mode (docs/decisions/0139): one node serves many persons, who sign in with a
passkey.

A team lists the local origin and the hosted one. The server's node belongs to a
service person (`p_server`, observer, decision C0.3). p_luis (admin) and p_ana
(admin) sign in on the same node, each in a client of their own: each reads
their own inbox, makes, lists, signs and discards only their own drafts, and
their drafts never block each other's. Without a login nothing is read, even
from loopback; the API token still acts for the node's person.
"""

from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.store import LogStore, SQLiteEventStore
from agatha_node import cli, drafts
from agatha_node.access import issue_code
from agatha_node.api import create_app
from agatha_node.config import ConfigError, Home, check_hosted_origin
from agatha_node.login import COOKIE
from agatha_node.team import TeamNode, join
from fastapi.testclient import TestClient
from nodekit import ORIGIN, T0, Person, Team, bare_remote, registration, seed_log

HOSTED = "https://app.example.com"
TEAM = "tm_test"


class HostedTeam(Team):
    """A team whose passkeys sign at the hosted origin, which team.created lists."""

    def __init__(self) -> None:
        super().__init__(TEAM, "p_luis", T0)
        self.people = {"p_luis": Person("p_luis", origin=HOSTED)}

    def person(self, name: str) -> Person:
        return self.people.setdefault(name, Person(name, origin=HOSTED))

    def create(self, store: LogStore, roles: tuple[str, ...] = ("decider", "dev")) -> None:
        founder = self.person(self.founder)
        self.wall += 1000
        event = founder.sign(
            self.team,
            "team.created",
            {
                "name": "Test team",
                "webauthn_origins": [ORIGIN, HOSTED],
                "initial_key": {"key": founder.key, "public_key": founder.public_key()},
            },
            [],
            self.wall,
        )
        store.append(event)
        for role in roles:
            self.grant(store, self.founder, role)


@pytest.fixture
def team() -> HostedTeam:
    return HostedTeam()


@pytest.fixture
def home(tmp_path: Path, team: HostedTeam) -> Home:
    """The server's node: p_server (observer) on a team with p_luis and p_ana (admins)
    and p_cruz (dev); hosted at HOSTED."""
    seed = SQLiteEventStore(":memory:")
    team.create(seed)
    team.add_person(seed, "p_ana", roles=("admin", "decider"))
    team.add_person(seed, "p_cruz", roles=("dev",))
    team.submit(seed, "person.added", {"person": "p_server", "name": "Server"})
    team.grant(seed, "p_server", "observer")
    remote = bare_remote(tmp_path / "log.git")
    seed_log(remote, seed.valid_events(), tmp_path)
    home = Home(tmp_path / "server")
    home.init("n_server")
    join(home, remote, "p_server")
    config = home.load()
    config.hosted = HOSTED
    home.save(config)
    return home


def client_of(home: Home) -> TestClient:
    client = TestClient(create_app(home), base_url="https://testserver")
    client.headers["origin"] = HOSTED
    return client


def login(client: TestClient, person: Person, team: str = TEAM, **options: Any) -> Any:
    response = client.post(f"/api/t/{team}/login/options")
    assert response.status_code == 200, response.text
    challenge = b64url_decode(response.json()["publicKey"]["challenge"])
    auth, client_data, sig = person.authenticator.assert_challenge(challenge, **options)
    return client.post(
        f"/api/t/{team}/login",
        json={
            "credential_id": b64url_encode(person.credential),
            "client": b64url_encode(client_data),
            "authenticator": b64url_encode(auth),
            "signature": b64url_encode(sig),
        },
    )


def signed_in(home: Home, person: Person) -> TestClient:
    client = client_of(home)
    response = login(client, person)
    assert response.status_code == 200, response.text
    return client


def draft(client: TestClient, type_: str, data: dict[str, Any]) -> dict[str, Any]:
    response = client.post(f"/api/t/{TEAM}/drafts", json={"type": type_, "data": data})
    assert response.status_code == 201, response.text
    found: dict[str, Any] = response.json()["draft"]
    return found


def sign(client: TestClient, person: Person, draft_id: str) -> Any:
    response = client.post("/api/webauthn/sign/options", json={"draft": draft_id})
    assert response.status_code == 200, response.text
    options = response.json()["publicKey"]
    assert options["rpId"] == "app.example.com"
    cred = b64url_encode(person.credential)
    assert cred in [c["id"] for c in options["allowCredentials"]]
    auth, client_data, sig = person.authenticator.assert_challenge(
        b64url_decode(options["challenge"])
    )
    return client.post(
        f"/api/drafts/{draft_id}/signature",
        json={
            "credential_id": cred,
            "client": b64url_encode(client_data),
            "authenticator": b64url_encode(auth),
            "signature": b64url_encode(sig),
        },
    )


def test_nothing_is_read_without_a_login_even_from_loopback(home: Home) -> None:
    client = client_of(home)
    info = client.get("/api").json()
    assert info["hosted"] == HOSTED and info["teams"] == [TEAM] and info["persons"] == {}
    assert info["kinds"] == {TEAM: "project"}
    for path in (f"/api/t/{TEAM}/state", f"/api/t/{TEAM}/board", f"/api/t/{TEAM}/members"):
        assert client.get(path).status_code == 401, path
    assert client.get(f"/api/t/{TEAM}/inbox/p_luis").status_code == 401
    assert client.get("/api/drafts").status_code == 401
    # The API token acts for the node's own person, as on a local node.
    token = {"Authorization": f"Bearer {home.load().api_token}"}
    assert client.get(f"/api/t/{TEAM}/state", headers=token).status_code == 200
    assert client.get("/api", headers=token).json()["persons"] == {TEAM: "p_server"}


def test_a_passkey_login_opens_a_cookie_session_for_its_person(
    home: Home, team: HostedTeam
) -> None:
    client = client_of(home)
    options = client.post(f"/api/t/{TEAM}/login/options").json()["publicKey"]
    assert options["rpId"] == "app.example.com"
    assert options["allowCredentials"] == [] and options["userVerification"] == "required"

    response = login(client, team.person("p_luis"))
    assert response.status_code == 200, response.text
    assert response.json() == {"team": TEAM, "person": "p_luis", "key": "k_luis_passkey"}
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}=")
    for attribute in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert attribute in cookie, cookie
    assert client.get("/api").json()["persons"] == {TEAM: "p_luis"}
    assert client.get(f"/api/t/{TEAM}/state").status_code == 200
    # The node learned the credential: p_luis's signatures list it.
    learned = home.load().credentials[b64url_encode(team.person("p_luis").credential)]
    assert (learned.key, learned.person) == ("k_luis_passkey", "p_luis")

    assert client.post("/api/logout").status_code == 200
    assert client.get(f"/api/t/{TEAM}/state").status_code == 401


def test_a_login_is_refused_unless_a_registered_passkey_signed_this_challenge_here(
    home: Home, team: HostedTeam
) -> None:
    client = client_of(home)
    stranger = Person("p_luis", origin=HOSTED, device="unregistered")
    assert login(client, stranger).status_code == 401
    # Signed at the local origin: the passkey of localhost does not sign in here.
    assert login(client, team.person("p_luis"), origin=ORIGIN).status_code == 401
    # Without user verification.
    assert login(client, team.person("p_luis"), flags=0x01).status_code == 401
    # A challenge is used once.
    options = client.post(f"/api/t/{TEAM}/login/options").json()["publicKey"]
    auth, data, sig = team.person("p_ana").authenticator.assert_challenge(
        b64url_decode(options["challenge"])
    )
    body = {
        "credential_id": b64url_encode(team.person("p_ana").credential),
        "client": b64url_encode(data),
        "authenticator": b64url_encode(auth),
        "signature": b64url_encode(sig),
    }
    assert client.post(f"/api/t/{TEAM}/login", json=body).status_code == 200
    assert client.post(f"/api/t/{TEAM}/login", json=body).status_code == 409
    # A credential id the node maps to another key is never remapped.
    luis = signed_in(home, team.person("p_luis"))
    assert luis.get("/api").json()["persons"] == {TEAM: "p_luis"}
    ana = team.person("p_ana")
    options = client.post(f"/api/t/{TEAM}/login/options").json()["publicKey"]
    auth, data, sig = ana.authenticator.assert_challenge(b64url_decode(options["challenge"]))
    body = {
        "credential_id": b64url_encode(team.person("p_luis").credential),
        "client": b64url_encode(data),
        "authenticator": b64url_encode(auth),
        "signature": b64url_encode(sig),
    }
    assert client.post(f"/api/t/{TEAM}/login", json=body).status_code == 401


def test_a_person_without_a_role_cannot_sign_in(home: Home, team: HostedTeam) -> None:
    with TeamNode(home, TEAM) as node:
        team.submit(
            node.store, "role.revoked", {"person": "p_cruz", "role": "dev", "scope": "team"}
        )
    response = login(client_of(home), team.person("p_cruz"))
    assert response.status_code == 403 and "holds no role" in response.json()["detail"]


def login_any(client: TestClient, person: Person, team: str | None = None) -> Any:
    """The one sign-in button (decision 438e6989); `team`: answer a team's ceremony."""
    path = "/api/login/options" if team is None else f"/api/t/{team}/login/options"
    challenge = b64url_decode(client.post(path).json()["publicKey"]["challenge"])
    auth, client_data, sig = person.authenticator.assert_challenge(challenge)
    return client.post(
        "/api/login",
        json={
            "credential_id": b64url_encode(person.credential),
            "client": b64url_encode(client_data),
            "authenticator": b64url_encode(auth),
            "signature": b64url_encode(sig),
        },
    )


def test_one_sign_in_button_finds_the_team_from_the_passkey(home: Home, team: HostedTeam) -> None:
    client = client_of(home)
    options = client.post("/api/login/options").json()["publicKey"]
    assert options["allowCredentials"] == [] and options["rpId"] == "app.example.com"
    response = login_any(client, team.person("p_ana"))
    assert response.status_code == 200, response.text
    assert response.json() == {
        "logins": [{"team": TEAM, "person": "p_ana", "key": team.person("p_ana").key}]
    }
    assert COOKIE in response.cookies
    assert client.get("/api").json()["persons"] == {TEAM: "p_ana"}
    assert client.get(f"/api/t/{TEAM}/inbox/p_ana").status_code == 200

    # A team's ceremony does not answer the one button, nor the reverse.
    assert login_any(client_of(home), team.person("p_ana"), TEAM).status_code == 409
    # Nobody's passkey, or a person without a role: refused, no cookie.
    stranger = Person("p_eve", origin=HOSTED)
    refused = login_any(client_of(home), stranger)
    assert refused.status_code == 401 and COOKIE not in refused.cookies
    with TeamNode(home, TEAM) as node:
        team.submit(
            node.store, "role.revoked", {"person": "p_cruz", "role": "dev", "scope": "team"}
        )
    assert login_any(client_of(home), team.person("p_cruz")).status_code == 403


def test_two_persons_on_one_node_each_act_for_themselves(home: Home, team: HostedTeam) -> None:
    luis, ana = team.person("p_luis"), team.person("p_ana")
    as_luis, as_ana = signed_in(home, luis), signed_in(home, ana)
    assert as_ana.get("/api").json()["persons"] == {TEAM: "p_ana"}

    # Each reads their own inbox, not the other's.
    assert as_luis.get(f"/api/t/{TEAM}/inbox/p_luis").status_code == 200
    assert as_luis.get(f"/api/t/{TEAM}/inbox/p_ana").status_code == 403
    assert as_ana.get(f"/api/t/{TEAM}/inbox/p_ana").status_code == 200

    # Drafts are made in the name of whoever is signed in, and each chain is its own.
    mine = draft(as_luis, "person.added", {"person": "p_dora", "name": "Dora"})
    theirs = draft(as_ana, "person.added", {"person": "p_eva", "name": "Eva"})
    assert mine["person"] == "p_luis" and theirs["person"] == "p_ana"
    assert theirs["blocked_by"] == []
    # Signed at the hosted origin only, not at the team's first one (ORIGIN).
    assert mine["origins"] == [HOSTED] and theirs["origins"] == [HOSTED]
    assert [d["id"] for d in as_luis.get("/api/drafts").json()["drafts"]] == [mine["id"]]
    assert [d["id"] for d in as_ana.get("/api/drafts").json()["drafts"]] == [theirs["id"]]

    # Nobody signs or discards another person's draft.
    response = as_ana.post("/api/webauthn/sign/options", json={"draft": mine["id"]})
    assert response.status_code == 404
    assert as_ana.delete(f"/api/drafts/{mine['id']}").status_code == 404

    signed = sign(as_ana, ana, theirs["id"])
    assert signed.status_code == 201, signed.text
    signed = sign(as_luis, luis, mine["id"])
    assert signed.status_code == 201, signed.text
    with TeamNode(home, TEAM) as node:
        doc = node.state().doc
        assert {"p_dora", "p_eva"} <= set(doc["persons"])
        stored = node.store.get(signed.json()["id"])
        assert stored is not None and stored.event is not None
        assert stored.event["actor"] == {"kind": "person", "person": "p_luis"}


def test_a_dev_signed_in_cannot_draft_an_admin_action(home: Home, team: HostedTeam) -> None:
    as_cruz = signed_in(home, team.person("p_cruz"))
    response = as_cruz.post(
        f"/api/t/{TEAM}/drafts",
        json={"type": "person.added", "data": {"person": "p_dora", "name": "Dora"}},
    )
    assert response.status_code == 403, response.text


def test_writes_with_the_cookie_come_from_the_hosted_origin_only(
    home: Home, team: HostedTeam
) -> None:
    client = signed_in(home, team.person("p_luis"))
    data = {"type": "person.added", "data": {"person": "p_dora", "name": "Dora"}}
    response = client.post(
        f"/api/t/{TEAM}/drafts", json=data, headers={"origin": "https://evil.example"}
    )
    assert response.status_code == 403
    del client.headers["origin"]
    assert client.post(f"/api/t/{TEAM}/drafts", json=data).status_code == 403
    assert client.get(f"/api/t/{TEAM}/state").status_code == 200  # reads need no Origin


def test_no_code_opens_a_web_session_on_a_hosted_node(home: Home) -> None:
    client = client_of(home)
    response = client.post("/api/web/session", json={"code": issue_code(home, T0)})
    assert response.status_code == 403


def test_a_local_node_has_no_login(home: Home) -> None:
    config = home.load()
    config.hosted = None
    home.save(config)
    client = TestClient(create_app(home))
    assert client.post(f"/api/t/{TEAM}/login/options").status_code == 404
    assert client.get(f"/api/t/{TEAM}/state").status_code == 200  # loopback, as before
    assert client.get("/api").json()["hosted"] is None


def test_the_hosted_origin_must_be_one_of_the_teams(tmp_path: Path) -> None:
    seed = SQLiteEventStore(":memory:")
    Team(TEAM).create(seed)  # localhost only
    remote = bare_remote(tmp_path / "log.git")
    seed_log(remote, seed.valid_events(), tmp_path)
    home = Home(tmp_path / "server")
    home.init("n_server")
    join(home, remote, "p_luis")
    config = home.load()
    config.hosted = HOSTED
    home.save(config)
    response = client_of(home).post(f"/api/t/{TEAM}/login/options")
    assert response.status_code == 409 and "origin" in response.json()["detail"]


def test_hosted_config_round_trips_and_checks_its_origin(home: Home) -> None:
    assert home.load().hosted == HOSTED
    assert '[hosted]\norigin = "https://app.example.com"' in home.config_path.read_text()
    for bad in ("http://app.example.com", "https://app.example.com/path", "app.example.com"):
        with pytest.raises(ConfigError):
            check_hosted_origin(bad)


def test_cli_turns_hosted_mode_on_and_off(home: Home, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--home", str(home.root), "hosted", "--off"]) == 0
    assert home.load().hosted is None
    assert cli.main(["--home", str(home.root), "hosted", "--origin", HOSTED]) == 0
    assert home.load().hosted == HOSTED
    assert "hosted mode is on at https://app.example.com" in capsys.readouterr().out
    assert cli.main(["--home", str(home.root), "hosted", "--origin", "http://x.example"]) != 0


def test_a_key_request_of_any_person_gets_a_passkey_for_the_hosted_origin(
    home: Home, team: HostedTeam, capsys: pytest.CaptureFixture[str]
) -> None:
    """How a person gets their first passkey at the hosted origin: the server prints
    an invitation link there; the passkey is registered from the request token by a
    passkey that already works (decision 0129)."""
    argv = ["--home", str(home.root), "key", "request", "--presence", "--person", "p_cruz"]
    assert cli.main([*argv, "--no-open"]) == 0
    out = capsys.readouterr().out
    url = next(w for w in out.split() if w.startswith(f"{HOSTED}/invite#c="))
    code = url.split("#c=", 1)[1]

    client = client_of(home)
    invitation = client.post("/api/web/invitation", json={"code": code}).json()
    assert invitation["person"] == "p_cruz" and invitation["request"] is True
    headers = {"Authorization": f"Bearer {invitation['token']}"}
    options = client.post("/api/invitation/register/options", headers=headers).json()
    assert options["publicKey"]["rp"]["id"] == "app.example.com"
    cruz_here = Person("p_cruz", origin=HOSTED, device="hosted")
    challenge = b64url_decode(options["publicKey"]["challenge"])
    response = client.post(
        "/api/invitation/register/verify",
        json=registration(cruz_here, challenge, origin=HOSTED),
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["request"]["person"] == "p_cruz"


def test_a_key_request_on_the_hosted_node_skips_passkeys_made_for_another_host(
    home: Home, team: HostedTeam, capsys: pytest.CaptureFixture[str]
) -> None:
    """A passkey is bound to the host it was created for: p_dora's passkey signed at
    localhost only, so the hosted node creates one at its origin without `--new`.
    p_luis's passkey signed at the hosted origin, so his request still needs `--new`."""
    team.people["p_dora"] = Person("p_dora", origin=ORIGIN)
    with TeamNode(home, TEAM) as node:
        team.add_person(node.store, "p_dora", roles=("dev",))
        reason = {"severity": 1, "reason": "local only", "anchors": []}
        team.submit(node.store, "signal.raised", reason, by="p_dora")
    argv = ["--home", str(home.root), "key", "request", "--presence", "--no-open"]
    assert cli.main([*argv, "--person", "p_dora"]) == 0
    out = capsys.readouterr().out
    dora_key = team.person("p_dora").key
    assert f"p_dora's passkeys ({dora_key}) never signed at {HOSTED}" in out
    assert f"create the passkey of p_dora at {HOSTED}/invite#c=" in out
    assert cli.main([*argv, "--person", "p_luis"]) == 0
    out = capsys.readouterr().out
    assert "p_luis has a passkey in team tm_test already" in out and "#c=" not in out


def test_a_local_node_requests_only_its_own_persons_passkey(home: Home) -> None:
    config = home.load()
    config.hosted = None
    home.save(config)
    args = ["--home", str(home.root), "key", "request", "--presence", "--person", "p_cruz"]
    assert cli.main([*args, "--no-open"]) == 2


def test_team_origin_drafts_team_origin_added(
    home: Home, capsys: pytest.CaptureFixture[str]
) -> None:
    config = home.load()
    config.teams[TEAM].person = "p_luis"
    home.save(config)
    argv = ["--home", str(home.root), "team", "origin", "--add", "https://agatha.example.com"]
    assert cli.main([*argv, "--no-open"]) == 0
    out = capsys.readouterr().out
    assert "sign with your passkey at https://app.example.com/sign\n" in out
    assert "sign in with your passkey there" in out and "#c=" not in out
    [made] = drafts.team_drafts(home, TEAM)
    assert made.body["type"] == "team.origin_added"
    assert made.body["data"] == {"origin": "https://agatha.example.com"}
    assert made.person == "p_luis"
    # `agatha sign` on a hosted node: the page at the domain, no one-use link.
    assert cli.main(["--home", str(home.root), "sign", "--no-open"]) == 0
    out = capsys.readouterr().out
    assert f"sign with your passkey at {HOSTED}/sign\n" in out and "#c=" not in out
