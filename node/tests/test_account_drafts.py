"""Drafts follow the person (decision bc23c925, docs/decisions/0162).

p_luis's laptop (`n_luis_mac`) and the hosted server (`n_server`, p_server
observer) share a team log whose passkeys sign at the hosted origin. The laptop
names the server as p_luis's account: its drafts are pushed there, signed on the
hosted page one by one or in a batch, and the signed events reach the laptop
through the log. Drafts never enter the log unsigned.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.store import LogStore, SQLiteEventStore
from agatha_core.validate import Status
from agatha_node import account, cli, drafts
from agatha_node.api import create_app
from agatha_node.config import ConfigError, Home
from agatha_node.team import TeamNode, join, node_key_draft
from fastapi.testclient import TestClient
from nodekit import ORIGIN, T0, Person, Team, bare_remote, seed_log

HOSTED = "https://app.example.com"
TEAM = "tm_test"


class HostedTeam(Team):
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


class Setup:
    def __init__(self, tmp_path: Path) -> None:
        self.team = HostedTeam()
        seed = SQLiteEventStore(":memory:")
        self.team.create(seed, roles=("admin", "decider", "dev"))
        self.team.add_person(seed, "p_ana", roles=("dev",))
        self.team.submit(seed, "person.added", {"person": "p_server", "name": "Server"})
        self.team.grant(seed, "p_server", "observer")
        self.laptop = Home(tmp_path / "laptop")
        self.server = Home(tmp_path / "server")
        self.ana = Home(tmp_path / "ana")
        for home, node, person in (
            (self.laptop, "n_luis_mac", "p_luis"),
            (self.server, "n_server", "p_server"),
            (self.ana, "n_ana_mac", "p_ana"),
        ):
            config = home.init(node)
            if person != "p_server":  # the service person has no passkey to register it
                self.team.register_node(seed, node_key_draft(home, config, TEAM, person))
        self.initiative = self.team.initiative(seed, ["github.com/acme/api"])
        self.remote = bare_remote(tmp_path / "log.git")
        seed_log(self.remote, seed.valid_events(), tmp_path)
        join(self.laptop, self.remote, "p_luis")
        join(self.server, self.remote, "p_server")
        join(self.ana, self.remote, "p_ana")
        config = self.server.load()
        config.hosted = HOSTED
        self.server.save(config)
        self.app = create_app(self.server)
        self.wire = TestClient(self.app, base_url="https://testserver")

    def send(self, method: str, url: str, headers: Mapping[str, str], body: bytes) -> Any:
        assert url.startswith(HOSTED + "/api/t/")
        response = self.wire.request(method, urlsplit(url).path, headers=headers, content=body)
        return response.status_code, response.json()

    def laptop_node(self) -> TeamNode:
        return TeamNode(self.laptop, TEAM)

    def follow(self, home: Home | None = None) -> None:
        home = home or self.laptop
        config = home.load()
        config.teams[TEAM].account = HOSTED
        home.save(config)

    def page(self, person: str = "p_luis") -> TestClient:
        """The hosted page, signed in as `person`."""
        client = TestClient(self.app, base_url="https://testserver")
        client.headers["origin"] = HOSTED
        signer = self.team.person(person)
        challenge = client.post(f"/api/t/{TEAM}/login/options").json()["publicKey"]["challenge"]
        auth, data, sig = signer.authenticator.assert_challenge(b64url_decode(challenge))
        response = client.post(
            f"/api/t/{TEAM}/login",
            json={
                "credential_id": b64url_encode(signer.credential),
                "client": b64url_encode(data),
                "authenticator": b64url_encode(auth),
                "signature": b64url_encode(sig),
            },
        )
        assert response.status_code == 200, response.text
        return client

    def sign(self, page: TestClient, draft_id: str, person: str = "p_luis") -> Any:
        signer = self.team.person(person)
        options = page.post("/api/webauthn/sign/options", json={"draft": draft_id})
        assert options.status_code == 200, options.text
        challenge = options.json()["publicKey"]["challenge"]
        auth, data, sig = signer.authenticator.assert_challenge(b64url_decode(challenge))
        return page.post(
            f"/api/drafts/{draft_id}/signature",
            json={
                "credential_id": b64url_encode(signer.credential),
                "client": b64url_encode(data),
                "authenticator": b64url_encode(auth),
                "signature": b64url_encode(sig),
            },
        )

    def sign_batch(self, page: TestClient, ids: list[str], person: str = "p_luis") -> Any:
        signer = self.team.person(person)
        options = page.post(f"/api/t/{TEAM}/webauthn/sign/batch/options", json={"drafts": ids})
        assert options.status_code == 200, options.text
        signature = signer.authenticator.batch_signature_for(sorted(ids), signer.key)
        return page.post(
            f"/api/t/{TEAM}/drafts/batch/signature",
            json={
                "drafts": ids,
                "credential_id": b64url_encode(signer.credential),
                "authenticator": signature["authenticator"],
                "client": signature["client"],
                "signature": signature["value"],
            },
        )

    def server_sync(self) -> None:
        with TeamNode(self.server, TEAM) as node:
            node.sync()


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    return Setup(tmp_path)


def new_task(node: TeamNode, initiative: str, title: str) -> drafts.Draft:
    return node.draft("task.created", {"initiative": initiative, "title": title})


def edit_task(
    node: TeamNode, task: str | None, title: str, person: str | None = None
) -> drafts.Draft:
    """A retitle of `task`: it needs the task's draft and earlier edits of it."""
    return node.draft("task.updated", {"task": task, "changes": {"title": title}}, None, person)


def listed(page: TestClient) -> list[dict[str, Any]]:
    response = page.get("/api/drafts")
    assert response.status_code == 200, response.text
    found: list[dict[str, Any]] = response.json()["drafts"]
    return found


def test_a_draft_made_on_the_laptop_is_signed_on_the_hosted_page_and_syncs_back(
    setup: Setup,
) -> None:
    setup.follow()
    with setup.laptop_node() as laptop:
        made = new_task(laptop, setup.initiative, "From the laptop")
        synced = account.sync(laptop, setup.send)
        assert synced.pushed == [made.id] and synced.kept == 1
        # The laptop's copy is kept by the account now, with the same id.
        [mirrored] = drafts.person_drafts(setup.laptop, TEAM, "p_luis")
        assert (mirrored.id, mirrored.kept_by) == (made.id, HOSTED)
        assert laptop.store.get(made.id or "") is None  # never in the log unsigned

    page = setup.page()
    [shown] = listed(page)
    assert shown["id"] == made.id and shown["short"] == made.short
    assert shown["data"]["title"] == "From the laptop"
    # Another person signed in to the same server does not see it.
    assert listed(setup.page("p_ana")) == []

    response = setup.sign(page, made.id or "")
    assert response.status_code in (201, 202), response.text
    assert listed(page) == []
    setup.server_sync()

    with setup.laptop_node() as laptop:
        laptop.sync()
        stored = laptop.store.get(made.id or "")
        assert stored is not None and stored.status is Status.VALID
        assert laptop.state().doc["tasks"][made.id]["title"] == "From the laptop"
        synced = account.sync(laptop, setup.send)
        assert synced.kept == 0
        assert drafts.person_drafts(setup.laptop, TEAM, "p_luis") == []


def test_a_batch_signs_on_the_hosted_page_drafts_made_on_two_devices(setup: Setup) -> None:
    setup.follow()
    with setup.laptop_node() as laptop:
        first = new_task(laptop, setup.initiative, "First")
        second = new_task(laptop, setup.initiative, "Second")
        assert second.body["parents"] == first.body["parents"]  # neither needs the other
        account.sync(laptop, setup.send)
    # A draft made at the account (the hosted page) that needs one of the laptop's.
    with TeamNode(setup.server, TEAM) as server:
        third = edit_task(server, second.id, "Third", "p_luis")
    assert third.body["parents"] == [second.id]
    page = setup.page()
    shown = [d["id"] for d in listed(page)]
    assert shown == [first.id, second.id, third.id]

    response = setup.sign_batch(page, shown)
    assert response.status_code in (201, 202), response.text
    assert [r["status"] for r in response.json()["results"]] == ["valid"] * 3
    setup.server_sync()
    with setup.laptop_node() as laptop:
        laptop.sync()
        titles = {t["title"] for t in laptop.state().doc["tasks"].values()}
        assert {"First", "Third"} <= titles
        account.sync(laptop, setup.send)
        assert drafts.person_drafts(setup.laptop, TEAM, "p_luis") == []


def test_the_laptop_mirrors_the_account_chain_and_chains_new_drafts_after_it(
    setup: Setup,
) -> None:
    """A draft made on another device arrives on the laptop; the laptop's next draft
    that needs it has it among its parents, so a batch on any device signs them in
    order."""
    setup.follow()
    setup.follow(setup.ana)  # p_ana's node keeps hers in her own account on the same server
    with setup.laptop_node() as laptop:
        first = new_task(laptop, setup.initiative, "On the laptop")
        account.sync(laptop, setup.send)
    with TeamNode(setup.ana, TEAM) as ana:
        theirs = new_task(ana, setup.initiative, "Ana's")
        account.sync(ana, setup.send)
    page = setup.page()
    assert [d["id"] for d in listed(page)] == [first.id]
    assert [d["id"] for d in listed(setup.page("p_ana"))] == [theirs.id]

    # A draft p_luis makes at the account (the hosted page, his phone).
    with TeamNode(setup.server, TEAM) as server:
        server_made = edit_task(server, first.id, "On the phone", "p_luis")
    assert server_made.body["parents"] == [first.id]
    with setup.laptop_node() as laptop:
        synced = account.sync(laptop, setup.send)
        assert synced.arrived == [server_made.id]
        chain = drafts.person_drafts(setup.laptop, TEAM, "p_luis")
        assert [d.id for d in chain] == [first.id, server_made.id]
        assert {d.kept_by for d in chain} == {HOSTED}
        later = edit_task(laptop, first.id, "Later on the laptop")
        assert later.body["parents"] == [server_made.id]
        account.sync(laptop, setup.send)
    assert [d["id"] for d in listed(page)] == [first.id, server_made.id, later.id]


def test_discarding_a_kept_draft_on_the_laptop_discards_it_at_the_account(
    setup: Setup,
) -> None:
    setup.follow()
    with setup.laptop_node() as laptop:
        first = new_task(laptop, setup.initiative, "Keep")
        doomed = edit_task(laptop, first.id, "Drop")
        last = edit_task(laptop, first.id, "Rebuilt")
        account.sync(laptop, setup.send)
        doomed_kept = drafts.find(setup.laptop, doomed.id or "")
        assert doomed_kept is not None and doomed_kept.kept_by == HOSTED
        result = account.discard(laptop, doomed_kept, setup.send)
        assert doomed.id in [d.id for d in result.discarded]
        chain = drafts.person_drafts(setup.laptop, TEAM, "p_luis")
        # The account rebuilt the later draft on what was left: a new id.
        assert [d.id for d in chain][0] == first.id and len(chain) == 2
        assert chain[1].id != last.id
        assert chain[1].body["data"]["changes"]["title"] == "Rebuilt"
        assert chain[1].body["parents"] != last.body["parents"]
    assert [d["id"] for d in listed(setup.page())] == [d.id for d in chain]


def test_the_web_discard_route_of_the_laptop_forwards_a_kept_draft(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.follow()
    with setup.laptop_node() as laptop:
        made = new_task(laptop, setup.initiative, "Drop me")
    local = TestClient(create_app(setup.laptop))
    token = {"Authorization": f"Bearer {setup.laptop.load().api_token}"}
    with setup.laptop_node() as laptop:
        account.sync(laptop, setup.send)
    [shown] = local.get("/api/drafts", headers=token).json()["drafts"]
    assert shown["kept_by"] == HOSTED

    # Without the account reachable, the laptop's discard says so and keeps the draft.
    def unreachable(*_: Any) -> Any:
        raise account.AccountError("the account cannot be reached")

    monkeypatch.setattr(account, "http_send", unreachable)
    response = local.delete(f"/api/drafts/{made.id}", headers=token)
    assert response.status_code == 502
    assert drafts.find(setup.laptop, made.id or "") is not None
    # Reachable, the account discards it and the laptop mirrors that.
    monkeypatch.setattr(account, "http_send", setup.send)
    response = local.delete(f"/api/drafts/{made.id}", headers=token)
    assert response.status_code == 200, response.text
    assert response.json()["discarded"] == [made.id]
    assert drafts.find(setup.laptop, made.id or "") is None
    assert listed(setup.page()) == []


def test_drafts_are_sealed_at_rest_for_their_person_on_the_hosted_node(setup: Setup) -> None:
    setup.follow()
    with setup.laptop_node() as laptop:
        made = new_task(laptop, setup.initiative, "A secret title")
        account.sync(laptop, setup.send)
    files = list(setup.server.drafts_dir(TEAM).glob("*.json"))
    assert len(files) == 1
    raw = files[0].read_text()
    assert "A secret title" not in raw and "sealed" in json.loads(raw)
    assert oct(files[0].stat().st_mode & 0o777) == "0o600"
    assert oct(setup.server.drafts_key_path.stat().st_mode & 0o777) == "0o600"
    found = drafts.find(setup.server, made.id or "")
    assert found is not None and found.body["data"]["title"] == "A secret title"
    # The laptop keeps plain files, as before.
    assert "A secret title" in next(setup.laptop.drafts_dir(TEAM).glob("*.json")).read_text()


def test_a_push_must_be_signed_by_an_active_node_key_of_the_drafts_person(
    setup: Setup,
) -> None:
    with setup.laptop_node() as laptop:
        made = new_task(laptop, setup.initiative, "Mine")
    path = f"/api/t/{TEAM}/account/drafts"
    body = json.dumps({"drafts": [made.body]}).encode()
    assert setup.wire.post(path, content=body).status_code == 401
    # p_ana's node cannot push p_luis's drafts.
    with TeamNode(setup.ana, TEAM) as ana, pytest.raises(account.AccountError, match="422"):
        account._request(ana, HOSTED, "POST", path, {"drafts": [made.body]}, setup.send)
    # A signed body cannot be pushed: drafts never enter the log this way.
    with setup.laptop_node() as laptop, pytest.raises(account.AccountError, match="unsigned"):
        signed = {**made.body, "id": made.id, "signature": {"scheme": "ed25519"}}
        account._request(laptop, HOSTED, "POST", path, {"drafts": [signed]}, setup.send)
    # A body changed after it was signed does not verify.
    with setup.laptop_node() as laptop:
        header = account.auth_header(
            TEAM,
            "POST",
            path,
            laptop.config.key,
            setup.laptop.private_key(laptop.config),
            laptop.now_ms(),
            b'{"drafts": []}',
        )
    response = setup.wire.post(path, content=body, headers={"authorization": header})
    assert response.status_code == 401
    assert list(setup.server.drafts_dir(TEAM).glob("*.json")) == []


def test_a_local_node_answers_no_account_routes(setup: Setup) -> None:
    local = TestClient(create_app(setup.laptop))
    assert local.post(f"/api/t/{TEAM}/account/drafts", content=b"{}").status_code == 404
    # Without an account, `agatha serve` pushes nothing and drafts stay as they are.
    assert account.sync_all(setup.laptop, setup.send) == {}
    with setup.laptop_node() as laptop:
        made = new_task(laptop, setup.initiative, "Local only")
    assert account.sync_all(setup.laptop, setup.send) == {}
    [kept] = drafts.person_drafts(setup.laptop, TEAM, "p_luis")
    assert (kept.id, kept.kept_by) == (made.id, None)


def test_agatha_account_set_checks_the_origin_and_off_keeps_drafts_here(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(account, "http_send", setup.send)
    monkeypatch.setenv("AGATHA_HOME", str(setup.laptop.root))
    with pytest.raises(ConfigError, match="not a WebAuthn origin"):
        cli.cmd_account_set(setup.laptop, _args(origin="https://elsewhere.example.com"))
    with setup.laptop_node() as laptop:
        new_task(laptop, setup.initiative, "Pushed by set")
    assert cli.main(["account", "set", HOSTED]) == 0
    assert setup.laptop.load().teams[TEAM].account == HOSTED
    assert "1 draft(s) kept by your account" in capsys.readouterr().out
    assert cli.main(["account", "off"]) == 0
    assert setup.laptop.load().teams[TEAM].account is None
    [kept] = drafts.person_drafts(setup.laptop, TEAM, "p_luis")
    assert kept.kept_by is None


def _args(**values: Any) -> Any:
    import argparse

    return argparse.Namespace(team=None, **values)


def test_a_chain_mirrored_already_is_not_written_again(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The loop syncs every minute (docs/decisions/0186): an unchanged chain rewrites
    # no draft file, and a draft made while the account answers stays for the next push.
    setup.follow()
    with setup.laptop_node() as laptop:
        made = new_task(laptop, setup.initiative, "Kept")
        account.sync(laptop, setup.send)
        writes: list[str] = []
        monkeypatch.setattr(drafts, "adopt", lambda *a, **k: writes.append("adopt"))
        monkeypatch.setattr(drafts, "remove", lambda *a, **k: writes.append("remove"))
        synced = account.sync(laptop, setup.send)
        assert writes == [] and synced.kept == 1 and synced.pushed == []
        monkeypatch.undo()

        def send_while_drafting(*args: Any) -> Any:
            answer = setup.send(*args)
            new_task(laptop, setup.initiative, "Made meanwhile")
            return answer

        setup.follow()
        account.sync(laptop, send_while_drafting)
        mine = drafts.person_drafts(setup.laptop, TEAM, "p_luis")
        assert [d.kept_by for d in mine if d.id == made.id] == [HOSTED]
        assert [d.body["data"]["title"] for d in mine if d.kept_by is None] == ["Made meanwhile"]
