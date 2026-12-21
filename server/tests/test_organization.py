"""The open server hosts one organization with N projects (phase 10, docs/decisions/0146).

One node holds the organization log `org_acme` and two project logs,
`tm_payments` and `tm_ledger`, as the server's service person `p_server`. p_luis
founded all three and is an organization admin; p_ana is a person of the
organization only. The admin replicates p_ana into the projects with one
passkey assertion, grants her a role in one of them, and she then reads only
that one. A passkey revoked in the organization log is refused in every project
before its replica lands.
"""

from pathlib import Path
from typing import Any

import pytest
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.store import SQLiteEventStore
from agatha_core.validate import Status
from agatha_node import drafts
from agatha_node.config import ConfigError, Home
from agatha_node.team import TeamNode, join
from agatha_server.bootstrap import Preparer, ensure_home
from agatha_server.main import create_server_app
from agatha_server.settings import Settings
from fastapi.testclient import TestClient
from nodekit import ORIGIN, T0, Person, bare_remote, heads_of, seed_log

HOSTED = "https://app.example.com"
ORG = "org_acme"
PAYMENTS, LEDGER = "tm_payments", "tm_ledger"
TITLES = {PAYMENTS: "Payments", LEDGER: "Ledger"}


class Logs:
    """Signs the person events of the organization and its projects (test-only)."""

    def __init__(self) -> None:
        self.people: dict[str, Person] = {}
        self.wall = T0
        self.stores = {ORG: SQLiteEventStore(":memory:")}
        self.project_events: dict[str, str] = {}

    def person(self, name: str) -> Person:
        return self.people.setdefault(name, Person(name, origin=HOSTED))

    def submit(
        self, log: str, type_: str, data: dict[str, Any], by: str = "p_luis"
    ) -> dict[str, Any]:
        store = self.stores[log]
        self.wall += 1000
        event = self.person(by).sign(log, type_, data, heads_of(store), self.wall)
        result = store.append(event)
        assert result.status is Status.VALID, (type_, result)
        return event

    def genesis(self, log: str, type_: str, data: dict[str, Any]) -> None:
        luis = self.person("p_luis")
        self.wall += 1000
        initial = {"key": luis.key, "public_key": luis.public_key()}
        event = luis.sign(
            log,
            type_,
            {"webauthn_origins": [ORIGIN, HOSTED], "initial_key": initial, **data},
            [],
            self.wall,
        )
        assert self.stores[log].append(event).status is Status.VALID

    def add(
        self, log: str, person: str, roles: tuple[str, ...], scope: str = "team"
    ) -> dict[str, Any]:
        added = self.person(person)
        self.submit(log, "person.added", {"person": person, "name": person.title()})
        key = self.submit(
            log,
            "key.registered",
            {
                "key": added.key,
                "key_class": "presence",
                "person": person,
                "public_key": added.public_key(),
            },
        )
        for role in roles:
            self.submit(log, "role.granted", {"person": person, "role": role, "scope": scope})
        return key

    def build(self) -> None:
        self.genesis(ORG, "organization.created", {"name": "Acme"})
        self.add(ORG, "p_server", ("observer",), scope="organization")
        self.add(ORG, "p_ana", ())
        for project, title in TITLES.items():
            created = self.submit(
                ORG,
                "project.created",
                {
                    "project": project,
                    "name": title,
                    "repos": [f"github.com/acme/{project.removeprefix('tm_')}"],
                    "log": project,
                },
            )
            self.stores[project] = SQLiteEventStore(":memory:")
            self.genesis(
                project,
                "team.created",
                {"name": title, "organization": ORG, "project_event": created["id"]},
            )
            for role in ("decider", "dev"):
                self.submit(
                    project, "role.granted", {"person": "p_luis", "role": role, "scope": "team"}
                )
            self.add(project, "p_server", ("observer",))
            self.submit(
                project,
                "task.created",
                {"initiative": self.initiative(project), "title": f"{title} secret task"},
            )

    def initiative(self, project: str) -> str:
        repo = f"github.com/acme/{project.removeprefix('tm_')}"
        event = self.submit(
            project,
            "initiative.created",
            {"title": f"{TITLES[project]} initiative", "repos": [repo], "priority": 1},
        )
        return str(event["id"])


@pytest.fixture
def logs() -> Logs:
    built = Logs()
    built.build()
    return built


@pytest.fixture
def remotes(tmp_path: Path, logs: Logs) -> dict[str, str]:
    """A git remote per log."""
    found = {}
    for log, store in logs.stores.items():
        found[log] = bare_remote(tmp_path / f"{log}.git")
        (tmp_path / log).mkdir()
        seed_log(found[log], store.valid_events(), tmp_path / log)
    return found


@pytest.fixture
def home(tmp_path: Path, remotes: dict[str, str]) -> Home:
    """The server's node: the organization log and both project logs, as p_server."""
    home = Home(tmp_path / "server")
    home.init("n_server")
    for remote in remotes.values():
        join(home, remote, "p_server")
    config = home.load()
    config.hosted = HOSTED
    home.save(config)
    return home


def client_of(home: Home) -> TestClient:
    client = TestClient(create_server_app(home, None), base_url="https://testserver")
    client.headers["origin"] = HOSTED
    return client


def login(client: TestClient, person: Person, team: str) -> Any:
    options = client.post(f"/api/t/{team}/login/options")
    assert options.status_code == 200, options.text
    challenge = b64url_decode(options.json()["publicKey"]["challenge"])
    auth, client_data, sig = person.authenticator.assert_challenge(challenge)
    return client.post(
        f"/api/t/{team}/login",
        json={
            "credential_id": b64url_encode(person.credential),
            "client": b64url_encode(client_data),
            "authenticator": b64url_encode(auth),
            "signature": b64url_encode(sig),
        },
    )


def signed_in(home: Home, person: Person, team: str) -> TestClient:
    client = client_of(home)
    response = login(client, person, team)
    assert response.status_code == 200, response.text
    return client


def sign_batch(client: TestClient, person: Person, draft_ids: list[str]) -> Any:
    options = client.post(f"/api/o/{ORG}/admin/sign/batch/options", json={"drafts": draft_ids})
    assert options.status_code == 200, options.text
    challenge = b64url_decode(options.json()["publicKey"]["challenge"])
    auth, client_data, sig = person.authenticator.assert_challenge(challenge)
    return client.post(
        f"/api/o/{ORG}/admin/drafts/batch/signature",
        json={
            "drafts": draft_ids,
            "credential_id": b64url_encode(person.credential),
            "client": b64url_encode(client_data),
            "authenticator": b64url_encode(auth),
            "signature": b64url_encode(sig),
        },
    )


def replicate(client: TestClient, person: str, projects: list[str]) -> list[str]:
    response = client.post(
        f"/api/o/{ORG}/admin/replicas", json={"person": person, "projects": projects}
    )
    assert response.status_code == 201, response.text
    ids: list[str] = response.json()["batch"]
    return ids


def store_of(home: Home, team: str) -> TeamNode:
    return TeamNode(home, team, home.load())


def test_an_admin_reads_the_organization_its_projects_and_people(home: Home, logs: Logs) -> None:
    admin = signed_in(home, logs.person("p_luis"), ORG)
    found = admin.get(f"/api/o/{ORG}/admin").json()
    assert found["name"] == "Acme"
    assert {p: v["name"] for p, v in found["projects"].items()} == TITLES
    assert all(v["on_server"] for v in found["projects"].values())
    assert found["people"]["p_luis"]["roles"] == {"organization": ["admin"]}
    assert [k["key_class"] for k in found["people"]["p_ana"]["keys"]] == ["presence"]
    status = admin.get(f"/api/o/{ORG}/admin/replication").json()["projects"]
    # p_server, an organization observer, is in every project already by events of its
    # own, so nothing is missing (docs/decisions/0147); p_ana is in no project.
    assert {o["person"] for p in status.values() for o in p["missing"]} == set()
    assert all(p["revocations_missing"] == 0 for p in status.values())

    # A person of the organization without an organization role reads none of this.
    ana_org = client_of(home)
    assert login(ana_org, logs.person("p_ana"), ORG).status_code == 403
    assert ana_org.get(f"/api/o/{ORG}/admin").status_code == 401
    assert client_of(home).get(f"/api/o/{ORG}/admin/replication").status_code == 401


def test_one_sign_in_opens_every_project_the_passkey_belongs_to(home: Home, logs: Logs) -> None:
    # Decision 438e6989: one button, no team to pick; p_luis founded all three logs.
    client = client_of(home)
    options = client.post("/api/login/options")
    assert options.status_code == 200, options.text
    luis = logs.person("p_luis")
    challenge = b64url_decode(options.json()["publicKey"]["challenge"])
    auth, client_data, sig = luis.authenticator.assert_challenge(challenge)
    response = client.post(
        "/api/login",
        json={
            "credential_id": b64url_encode(luis.credential),
            "client": b64url_encode(client_data),
            "authenticator": b64url_encode(auth),
            "signature": b64url_encode(sig),
        },
    )
    assert response.status_code == 200, response.text
    assert [x["team"] for x in response.json()["logins"]] == sorted([ORG, PAYMENTS, LEDGER])
    assert client.get("/api").json()["persons"] == {t: "p_luis" for t in (ORG, PAYMENTS, LEDGER)}
    for project in (PAYMENTS, LEDGER):
        assert client.get(f"/api/t/{project}/board").status_code == 200
    assert client.get(f"/api/o/{ORG}/admin").status_code == 200
    assert client.get("/api/login/providers").json()["providers"][0]["options"] == (
        "/api/login/options"
    )


def test_replicating_a_person_into_two_projects_takes_one_assertion(home: Home, logs: Logs) -> None:
    luis = logs.person("p_luis")
    admin = signed_in(home, luis, ORG)
    ids = replicate(admin, "p_ana", [PAYMENTS, LEDGER])
    assert len(ids) == 4  # person.added and key.registered, in each project
    assert replicate(admin, "p_ana", [PAYMENTS, LEDGER]) == []  # drafted once

    signs = luis.authenticator.sign_count
    response = sign_batch(admin, luis, ids)
    assert response.status_code == 201, response.text
    assert luis.authenticator.sign_count == signs + 1  # one passkey assertion
    results = response.json()["results"]
    assert {r["team"] for r in results} == {PAYMENTS, LEDGER}
    assert {r["status"] for r in results} == {"valid"}
    for project in (PAYMENTS, LEDGER):
        with store_of(home, project) as node:
            doc = node.refresh().doc
        assert "p_ana" in doc["persons"]
        assert {r["type"] for r in doc["replicas"].values()} >= {
            "person.added",
            "key.registered",
        }
        assert doc["invalid_by_authority"] == []
    status = admin.get(f"/api/o/{ORG}/admin/replication").json()["projects"]
    assert all(o["person"] != "p_ana" for p in status.values() for o in p["missing"])


def test_a_batch_refuses_an_original_and_another_persons_drafts(home: Home, logs: Logs) -> None:
    admin = signed_in(home, logs.person("p_luis"), ORG)
    ids = replicate(admin, "p_ana", [PAYMENTS, LEDGER])
    other = client_of(home)
    assert (
        other.post(f"/api/o/{ORG}/admin/sign/batch/options", json={"drafts": ids}).status_code
        == 401
    )
    assert (
        admin.post(f"/api/o/{ORG}/admin/sign/batch/options", json={"drafts": ids[:1]}).status_code
        == 422
    )


def grant_in(home: Home, logs: Logs, project: str, person: str, role: str) -> None:
    """The admin grants a project role, one gesture in that project's log."""
    luis = logs.person("p_luis")
    client = signed_in(home, luis, project)
    response = client.post(
        f"/api/t/{project}/drafts",
        json={"type": "role.granted", "data": {"person": person, "role": role, "scope": "team"}},
    )
    assert response.status_code == 201, response.text
    draft_id = response.json()["draft"]["id"]
    options = client.post("/api/webauthn/sign/options", json={"draft": draft_id}).json()
    auth, client_data, sig = luis.authenticator.assert_challenge(
        b64url_decode(options["publicKey"]["challenge"])
    )
    signed = client.post(
        f"/api/drafts/{draft_id}/signature",
        json={
            "credential_id": b64url_encode(luis.credential),
            "client": b64url_encode(client_data),
            "authenticator": b64url_encode(auth),
            "signature": b64url_encode(sig),
        },
    )
    assert signed.status_code == 201, signed.text


def test_a_person_added_to_one_project_reads_only_that_project(home: Home, logs: Logs) -> None:
    luis = logs.person("p_luis")
    admin = signed_in(home, luis, ORG)
    assert sign_batch(admin, luis, replicate(admin, "p_ana", [PAYMENTS, LEDGER])).status_code == 201
    grant_in(home, logs, PAYMENTS, "p_ana", "dev")

    ana = signed_in(home, logs.person("p_ana"), PAYMENTS)
    # In the ledger she is a replicated person with no role: no sign-in, no reads.
    assert login(client_of(home), logs.person("p_ana"), LEDGER).status_code == 403
    for path in ("state", "board", "members", "invalid", "inbox/p_ana"):
        assert ana.get(f"/api/t/{LEDGER}/{path}").status_code == 401, path
    assert ana.get(f"/api/o/{ORG}/admin").status_code == 401
    answers = [
        ana.get("/api"),
        ana.get("/api/drafts"),
        *(ana.get(f"/api/t/{PAYMENTS}/{path}") for path in ("state", "board", "members")),
        ana.get(f"/api/t/{PAYMENTS}/inbox/p_ana"),
    ]
    assert all(a.status_code == 200 for a in answers), [a.text for a in answers]
    assert ana.get("/api").json()["teams"] == [PAYMENTS]
    text = " ".join(a.text for a in answers)
    assert "Payments secret task" in text
    assert "Ledger" not in text and LEDGER not in text


def test_a_key_revoked_in_the_organization_is_refused_before_its_replica_lands(
    home: Home, logs: Logs
) -> None:
    luis, ana = logs.person("p_luis"), logs.person("p_ana")
    admin = signed_in(home, luis, ORG)
    assert sign_batch(admin, luis, replicate(admin, "p_ana", [PAYMENTS, LEDGER])).status_code == 201
    grant_in(home, logs, PAYMENTS, "p_ana", "dev")
    grant_in(home, logs, LEDGER, "p_ana", "dev")
    signed_in(home, ana, PAYMENTS)

    with store_of(home, ORG) as org:  # the admin revokes her passkey in the organization log
        luis_event = luis.sign(
            ORG, "key.revoked", {"key": ana.key}, heads_of(org.store), T0 + 10**7
        )
        assert org.store.append(luis_event).status is Status.VALID

    for project in (PAYMENTS, LEDGER):
        with store_of(home, project) as node:
            assert ana.key not in {
                k for k, e in node.refresh().doc["keys"].items() if "revoked_by" in e
            }  # no replica yet
        assert login(client_of(home), ana, project).status_code == 401, project
    status = admin.get(f"/api/o/{ORG}/admin/replication").json()["projects"]
    assert all(status[p]["revocations_missing"] == 1 for p in (PAYMENTS, LEDGER))

    # The admin replicates the revocation into both projects with one assertion.
    ids = replicate(admin, "p_ana", [PAYMENTS, LEDGER])
    assert len(ids) == 2  # key.revoked, in each project
    assert sign_batch(admin, luis, ids).status_code == 201
    status = admin.get(f"/api/o/{ORG}/admin/replication").json()["projects"]
    assert all(status[p]["revocations_missing"] == 0 for p in (PAYMENTS, LEDGER))


def test_the_login_providers_are_listed(home: Home) -> None:
    found = client_of(home).get("/api/login/providers").json()
    assert [p["name"] for p in found["providers"]] == ["passkey", "password"]


def test_a_password_set_with_a_passkey_reads_every_project_of_the_person(
    home: Home, logs: Logs
) -> None:
    """Decision a61640f5: a password opens the projects its passkey opens."""
    admin = signed_in(home, logs.person("p_luis"), ORG)
    put = admin.put(
        "/api/account/password",
        json={"username": "luis", "password": "correct horse battery staple"},
    )
    assert put.status_code == 200, put.text
    browser = client_of(home)
    response = browser.post(
        "/api/login/password",
        json={"username": "luis", "password": "correct horse battery staple"},
    )
    assert response.status_code == 200, response.text
    found = {x["team"] for x in response.json()["logins"]}
    assert found == {ORG, PAYMENTS, LEDGER}
    assert browser.get(f"/api/o/{ORG}/admin").status_code == 200


def test_replica_drafts_are_the_signers_own(home: Home, logs: Logs) -> None:
    admin = signed_in(home, logs.person("p_luis"), ORG)
    replicate(admin, "p_ana", [PAYMENTS])
    made = drafts.team_drafts(home, PAYMENTS)
    assert {d.person for d in made} == {"p_luis"}
    assert all("replicates" in d.body["data"] for d in made)


def test_the_server_joins_every_log_of_its_organization(
    tmp_path: Path, remotes: dict[str, str]
) -> None:
    s = Settings.from_env(
        {
            "AGATHA_ORIGIN": HOSTED,
            "AGATHA_DATA": str(tmp_path / "data"),
            "AGATHA_LOG_REMOTE": remotes[PAYMENTS],
            "AGATHA_LOG_REMOTES": f"{remotes[ORG]} {remotes[LEDGER]}",
            "AGATHA_PERSON": "p_server",
        }
    )
    preparer = Preparer(s, ensure_home(s))
    assert preparer.ensure_team() == PAYMENTS
    assert preparer.ensure_team() == PAYMENTS  # joined once
    assert sorted(Home(s.home).load().teams) == sorted([ORG, PAYMENTS, LEDGER])
    with pytest.raises(ConfigError, match="AGATHA_LOG_REMOTES"):
        Settings.from_env({"AGATHA_ORIGIN": HOSTED, "AGATHA_LOG_REMOTES": remotes[ORG]})


def test_the_organization_routes_answer_before_the_web_app(home: Home, tmp_path: Path) -> None:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>Agatha</title>")
    client = TestClient(create_server_app(home, web), base_url="https://testserver")
    assert client.get(f"/api/o/{ORG}/admin").status_code == 401
    assert client.get("/api/login/providers").status_code == 200
    assert client.get("/health").status_code == 200
