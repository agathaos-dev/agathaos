"""Members, passkeys and invitations from the web's Settings page (decision 0066).

The node serves the team's members, roles and keys as core reads them, with
what this node's person may sign on them and the warnings of a revocation
(`GET /api/t/{team}/members`). Every change is a person draft signed on the
Sign page with a passkey (CLAUDE.md, invariant 4): a second passkey of the
person, signed by one already registered; a person added, roles granted or
revoked, a key revoked; and an invitation, a one-use link through which
another person creates their passkey, whose `key.registered` an admin signs.
"""

import re
from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_encode
from agatha_node.access import issue_code
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.team import TeamNode
from fastapi.testclient import TestClient
from nodekit import InvitePage, Page, Person, bare_remote, credential_id

TEAM = "tm_acme"
PORT = "1"  # nothing listens there: the CLI warns that serve is not running


class World:
    """Acme founded by p_luis through the CLI and the page, with one initiative."""

    def __init__(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.home = Home(tmp_path / "h")
        self.capsys = capsys
        self.cli("init", "--node", "n_luis_mac")
        remote = bare_remote(tmp_path / "log.git")
        out = self.cli(
            "team", "create", "--name", "Acme", "--log-remote", remote, "--person", "p_luis",
            "--port", PORT, "--origin", "http://localhost:7340",
        )  # fmt: skip
        url = re.search(r"/register#s=([A-Za-z0-9_-]+)", out)
        assert url is not None
        self.client = TestClient(create_app(self.home))
        self.page = Page(self.client, url.group(1))
        self.luis = Person("p_luis")
        assert self.page.register(self.luis, TEAM).status_code == 200
        self.sign_all(self.luis)  # team.created, then roles and node key
        self.sign_all(self.luis)
        self.cli("initiative", "create", "--title", "Phase 4", "--port", PORT, "--no-open")
        [initiative] = self.page.drafts()
        self.sign_all(self.luis)
        self.initiative = str(initiative["id"])

    def cli(self, *argv: str) -> str:
        code = main(["--home", str(self.home.root), *argv])
        captured = self.capsys.readouterr()
        assert code == 0, captured.err
        return captured.out

    def sign_all(self, person: Person) -> None:
        for draft in self.page.drafts():
            response = self.page.sign(person, draft["id"])
            assert response.status_code == 201, response.text

    def members(self) -> dict[str, Any]:
        response = self.client.get(f"/api/t/{TEAM}/members")
        assert response.status_code == 200, response.text
        found: dict[str, Any] = response.json()
        return found

    def member(self, person: str) -> dict[str, Any]:
        found: dict[str, Any] = next(m for m in self.members()["members"] if m["person"] == person)
        return found

    def draft(self, type_: str, data: dict[str, Any]) -> Any:
        return self.client.post(
            f"/api/t/{TEAM}/drafts", json={"type": type_, "data": data}, headers=self.page.headers
        )

    def invite(self, person: str) -> Any:
        return self.client.post(
            f"/api/t/{TEAM}/invitations", json={"person": person}, headers=self.page.headers
        )

    def doc(self) -> dict[str, Any]:
        with TeamNode(self.home, TEAM) as node:
            doc: dict[str, Any] = node.refresh().doc
        assert doc["invalid_by_authority"] == []
        return doc


@pytest.fixture
def world(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> World:
    return World(tmp_path, capsys)


def key_of(member: dict[str, Any], key_class: str = "presence") -> list[dict[str, Any]]:
    return [k for k in member["keys"] if k["key_class"] == key_class]


def test_the_members_view_reads_core(world: World) -> None:
    view = world.members()
    assert view["team"] == TEAM and view["name"] == "Acme"
    assert view["person"] == "p_luis" and view["node"] == "n_luis_mac"
    assert view["actions"] == ["person.added"]
    assert view["roles"] == ["admin", "decider", "dev", "observer", "client"]
    assert view["role_scopes"] == [
        {"scope": "team", "title": None},
        {"scope": world.initiative, "title": "Phase 4"},
    ]
    assert view["drafts"] == []
    [luis] = view["members"]
    assert luis["person"] == "p_luis" and luis["actions"] == ["key.registered"]
    assert luis["roles"] == [
        {"scope": "team", "title": None, "role": "admin", "warnings": ["no_admin_left"]},
        {"scope": "team", "title": None, "role": "decider", "warnings": ["no_decider_left"]},
        {"scope": "team", "title": None, "role": "dev", "warnings": []},
    ]
    [passkey] = key_of(luis)
    assert passkey["active"] and passkey["on_this_node"] and not passkey["this_node"]
    assert passkey["actions"] == ["key.revoked"]
    assert passkey["warnings"] == ["last_presence_key", "no_admin_left", "no_decider_left"]
    [node_key] = key_of(luis, "node")
    assert node_key["key"] == "k_luis_mac" and node_key["node"] == "n_luis_mac"
    assert node_key["this_node"] and not node_key["on_this_node"]
    assert node_key["warnings"] == []
    assert world.client.get("/api/t/tm_other/members").status_code == 404


def test_a_second_passkey_signed_by_the_first_signs_too(world: World) -> None:
    response = world.client.post(
        f"/api/t/{TEAM}/webauthn/register/options", headers=world.page.headers
    )
    options = response.json()["publicKey"]
    # The authenticator that holds the first passkey makes no second one (WebAuthn L3, 5.4).
    assert options["excludeCredentials"] == [
        {"type": "public-key", "id": b64url_encode(credential_id(world.luis))}
    ]
    assert "authenticatorAttachment" not in options["authenticatorSelection"]

    yubikey = Person("p_luis", device="yubikey")
    response = world.page.register_here(yubikey, TEAM)
    assert response.status_code == 200, response.text
    draft = response.json()["draft"]
    assert draft["type"] == "key.registered" and draft["person"] == "p_luis"
    assert draft["data"]["person"] == "p_luis" and draft["data"]["key_class"] == "presence"
    assert [d["type"] for d in world.members()["drafts"]] == ["key.registered"]
    # Only the passkey in the log signs its registration.
    allowed = world.page.options(draft["id"]).json()["publicKey"]["allowCredentials"]
    assert allowed == [{"type": "public-key", "id": b64url_encode(credential_id(world.luis))}]
    assert world.page.sign(world.luis, draft["id"]).status_code == 201

    keys = {k["key"]: k for k in key_of(world.member("p_luis"))}
    second = keys.pop(draft["data"]["key"])
    [first] = keys.values()
    assert second["on_this_node"] and second["active"]
    assert first["warnings"] == [] and second["warnings"] == []

    # Lost the first device: the second passkey signs its revocation.
    response = world.draft("key.revoked", {"key": first["key"]})
    assert response.status_code == 201, response.text
    revocation = response.json()["draft"]
    assert revocation["context"]["key_person"] == "p_luis"
    assert revocation["context"]["warnings"] == []
    allowed = world.page.options(revocation["id"]).json()["publicKey"]["allowCredentials"]
    assert len(allowed) == 2
    assert world.page.sign(yubikey, revocation["id"]).status_code == 201
    doc = world.doc()
    assert doc["keys"][first["key"]]["revoked_by"] == revocation["id"]
    [left] = [k for k in key_of(world.member("p_luis")) if k["active"]]
    assert left["key"] == second["key"]
    assert left["warnings"] == ["last_presence_key", "no_admin_left", "no_decider_left"]
    # The revoked passkey is no longer offered for signing.
    node_key = world.draft("key.revoked", {"key": "k_luis_mac"}).json()["draft"]
    allowed = world.page.options(node_key["id"]).json()["publicKey"]["allowCredentials"]
    assert allowed == [{"type": "public-key", "id": b64url_encode(credential_id(yubikey))}]


def test_settings_shows_a_passkeys_name_domain_and_date_added(world: World) -> None:
    yubikey = Person("p_luis", device="yubikey")
    response = world.page.register_here(yubikey, TEAM, name="  YubiKey 5C  ")
    assert response.status_code == 200, response.text
    draft = response.json()["draft"]
    # The Sign page names the passkey in its sentence (decision 0153).
    assert draft["context"]["passkey_name"] == "YubiKey 5C"
    assert world.page.sign(world.luis, draft["id"]).status_code == 201
    keys = {k["key"]: k for k in key_of(world.member("p_luis"))}
    second = keys.pop(draft["data"]["key"])
    assert second["name"] == "YubiKey 5C" and second["rp_id"] == "localhost"
    assert isinstance(second["added_ms"], int) and second["added_ms"] > 0
    [first] = keys.values()
    # Made before names existed: the date comes from the log, the name is unknown.
    assert "name" not in first and isinstance(first["added_ms"], int)
    # A name longer than 64 characters is refused before any ceremony is used up.
    long = world.page.register_here(Person("p_luis", device="phone"), TEAM, name="x" * 65)
    assert long.status_code == 422


def test_persons_and_roles_from_settings(world: World) -> None:
    added = world.draft("person.added", {"person": "p_ana", "name": "Ana"})
    assert added.status_code == 201, added.text
    # A role for the person being added: drafts are signed in order.
    granted = world.draft("role.granted", {"person": "p_ana", "role": "dev", "scope": "team"})
    assert granted.status_code == 201, granted.text
    assert granted.json()["draft"]["blocked_by"] == [added.json()["draft"]["short"]]
    assert [d["type"] for d in world.members()["drafts"]] == ["person.added", "role.granted"]
    refusals = {
        "again": world.draft("person.added", {"person": "p_ana", "name": "Ana"}),
        "bad id": world.draft("person.added", {"person": "Ana Gómez", "name": "Ana"}),
        "unknown": world.draft("role.granted", {"person": "p_x", "role": "dev", "scope": "team"}),
        "same": world.draft("role.granted", {"person": "p_ana", "role": "dev", "scope": "team"}),
        "held": world.draft("role.granted", {"person": "p_luis", "role": "dev", "scope": "team"}),
        "not held": world.draft(
            "role.revoked", {"person": "p_luis", "role": "observer", "scope": "team"}
        ),
        "scope": world.draft(
            "role.granted", {"person": "p_luis", "role": "dev", "scope": "sha256:" + "0" * 64}
        ),
        "key": world.draft(
            "key.registered",
            {"key": "k_x", "key_class": "presence", "person": "p_luis", "public_key": "AA"},
        ),
        "no key": world.draft("key.revoked", {"key": "k_unknown"}),
    }
    assert {name: r.status_code for name, r in refusals.items()} == {
        "again": 409,
        "bad id": 422,
        "unknown": 409,
        "same": 409,
        "held": 409,
        "not held": 409,
        "scope": 403,
        "key": 403,
        "no key": 409,
    }
    world.sign_all(world.luis)
    ana = world.member("p_ana")
    assert ana["name"] == "Ana" and ana["keys"] == [] and ana["actions"] == ["key.registered"]
    assert ana["roles"] == [{"scope": "team", "title": None, "role": "dev", "warnings": []}]

    scoped = world.draft(
        "role.granted", {"person": "p_ana", "role": "decider", "scope": world.initiative}
    )
    assert scoped.status_code == 201, scoped.text
    assert scoped.json()["draft"]["context"]["initiative_title"] == "Phase 4"
    revoked = world.draft("role.revoked", {"person": "p_luis", "role": "admin", "scope": "team"})
    assert revoked.status_code == 201
    assert revoked.json()["draft"]["context"]["warnings"] == ["no_admin_left"]
    world.client.delete(f"/api/drafts/{revoked.json()['draft']['id']}", headers=world.page.headers)
    world.sign_all(world.luis)
    assert world.doc()["roles"]["p_ana"] == {world.initiative: ["decider"], "team": ["dev"]}


def test_an_invitation_lets_another_person_create_a_passkey(world: World) -> None:
    assert world.invite("p_ana").status_code == 404  # not a member yet
    assert world.draft("person.added", {"person": "p_ana", "name": "Ana"}).status_code == 201
    world.sign_all(world.luis)
    response = world.invite("p_ana")
    assert response.status_code == 201, response.text
    invitation = response.json()
    assert invitation["person"] == "p_ana"
    found = re.fullmatch(r"http://localhost:7340/invite#c=([A-Za-z0-9_-]+)", invitation["url"])
    assert found is not None
    code = found.group(1)

    # An invitation opens neither the drafts nor a full web session, nor the other way round.
    assert world.client.post("/api/web/session", json={"code": code}).status_code == 401
    plain = issue_code(world.home, 1792569600000)
    assert world.client.post("/api/web/invitation", json={"code": plain}).status_code == 401
    page = InvitePage(world.client, code)
    assert page.invitation["team"] == TEAM and page.invitation["person"] == "p_ana"
    assert page.invitation["invited_by"] == "p_luis" and page.invitation["name"] == "Acme"
    assert world.client.get("/api/drafts", headers=page.headers).status_code == 401
    assert world.client.post("/api/web/invitation", json={"code": code}).status_code == 401

    options = page.options().json()
    assert options["person"] == "p_ana"
    public_key = options["publicKey"]
    assert public_key["user"]["name"] == "p_ana" and public_key["excludeCredentials"] == []
    # Another person's passkey should not land in this computer's own keychain.
    assert public_key["authenticatorSelection"]["authenticatorAttachment"] == "cross-platform"
    # The admin's own ceremony runs meanwhile.
    own = world.client.post(f"/api/t/{TEAM}/webauthn/register/options", headers=world.page.headers)
    assert own.status_code == 200

    ana = Person("p_ana")
    response = page.register(ana)
    assert response.status_code == 200, response.text
    draft = response.json()["draft"]
    assert draft["person"] == "p_luis"  # the admin signs the first passkey of a person
    assert draft["data"]["person"] == "p_ana" and draft["data"]["key_class"] == "presence"
    assert page.options().status_code == 401  # one passkey per invitation
    credential = world.home.load().credentials[b64url_encode(credential_id(ana))]
    assert credential.person == "p_ana" and credential.key == draft["data"]["key"]

    assert world.page.sign(world.luis, draft["id"]).status_code == 201
    [key] = key_of(world.member("p_ana"))
    assert key["key"] == draft["data"]["key"] and key["on_this_node"]
    assert key["warnings"] == ["last_presence_key"]


def test_an_invitation_for_oneself_registers_as_owner(world: World) -> None:
    response = world.invite("p_luis")
    assert response.status_code == 201
    code = response.json()["url"].split("#c=")[1]
    page = InvitePage(world.client, code)
    selection = page.options().json()["publicKey"]["authenticatorSelection"]
    assert "authenticatorAttachment" not in selection
    phone = Person("p_luis", device="phone")
    draft = page.register(phone).json()["draft"]
    assert draft["person"] == "p_luis" and draft["data"]["person"] == "p_luis"
    assert world.page.sign(world.luis, draft["id"]).status_code == 201
    assert len(key_of(world.member("p_luis"))) == 2


def test_invitations_need_a_session_and_expire(world: World) -> None:
    unauthenticated = world.client.post(f"/api/t/{TEAM}/invitations", json={"person": "p_luis"})
    assert unauthenticated.status_code == 401
    assert world.client.post("/api/invitation/register/options").status_code == 401
    code = world.invite("p_luis").json()["url"].split("#c=")[1]
    late = TestClient(create_app(world.home, now_ms=lambda: 4_000_000_000_000))
    assert late.post("/api/web/invitation", json={"code": code}).status_code == 401


def test_settings_command_prints_a_one_use_link(world: World) -> None:
    out = world.cli("settings", "--port", PORT, "--no-open")
    found = re.search(r"http://localhost:1/settings#s=([A-Za-z0-9_-]+)", out)
    assert found is not None, out
    assert world.client.post("/api/web/session", json={"code": found.group(1)}).status_code == 200
