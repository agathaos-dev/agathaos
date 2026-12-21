"""Creating organizations and projects through the CLI and the API (spec 08;
docs/decisions/0147). Never the log builder: every event here is drafted by the
node and signed on the page's routes with a software passkey.

The end-to-end test: Luis has a team log (`tm_legacy`, with Bea). He creates the
organization `org_acme` with the same passkey, imports Bea into it, links
`tm_legacy` as a project, creates a new project `tm_payments`, adds Ana to the
organization and replicates her into `tm_payments` only, with one batch
assertion. `agatha verify` passes on every log.
"""

import json
import os
import re
from pathlib import Path
from typing import Any

import pytest
from agatha_core.validate import Status
from agatha_node import replicas
from agatha_node.api import create_app
from agatha_node.cli import main
from agatha_node.config import Home
from agatha_node.team import TeamNode, fresh_state
from fastapi.testclient import TestClient
from nodekit import InvitePage, Page, Person, bare_remote, seed_log

ORG = "org_acme"
ORIGIN = "http://localhost:7340"
PORT = "1"  # nothing listens there: the CLI warns that serve is not running


class Cli:
    def __init__(self, home: Path, capsys: pytest.CaptureFixture[str]) -> None:
        self.home = home
        self.capsys = capsys

    def __call__(self, *argv: str) -> tuple[int, str, str]:
        code = main(["--home", str(self.home), *argv])
        captured = self.capsys.readouterr()
        return code, captured.out, captured.err

    def ok(self, *argv: str) -> str:
        code, out, err = self(*argv, "--port", PORT) if _web(argv) else self(*argv)
        assert code == 0, err
        return out


def _web(argv: tuple[str, ...]) -> bool:
    return argv[:2] in {
        ("team", "create"),
        ("org", "create"),
        ("org", "import"),
        ("org", "replicate"),
        ("project", "create"),
        ("role", "grant"),
        ("person", "add"),
    }


def code_of(out: str) -> str:
    found = re.search(r"/(sign|register)#s=([A-Za-z0-9_-]+)", out)
    assert found is not None, out
    return found.group(2)


def sign_all(page: Page, person: Person) -> list[dict[str, Any]]:
    """Sign every waiting draft, one assertion each, in an order the page allows."""
    signed: list[dict[str, Any]] = []
    while True:
        ready = [d for d in page.drafts() if d["ready"] and not d["blocked_by"]]
        if not ready:
            return signed
        for draft in ready:
            response = page.sign(person, draft["id"])
            assert response.status_code == 201, response.text
            signed.append(draft)


def doc_of(home: Home, team: str) -> dict[str, Any]:
    with TeamNode(home, team) as node:
        doc: dict[str, Any] = fresh_state(node).doc
    return doc


def draft(page: Page, team: str, type_: str, data: dict[str, Any]) -> None:
    response = page.client.post(
        f"/api/t/{team}/drafts", json={"type": type_, "data": data}, headers=page.headers
    )
    assert response.status_code == 201, response.text


def invite(page: Page, team: str, person: Person) -> None:
    """An admin invites `person` to create their passkey, then signs its registration."""
    response = page.client.post(
        f"/api/t/{team}/invitations", json={"person": person.person}, headers=page.headers
    )
    assert response.status_code == 201, response.text
    code = response.json()["url"].split("#c=")[1]
    assert InvitePage(page.client, code).register(person).status_code == 200


@pytest.fixture
def luis_node(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> tuple[Cli, Home, Page]:
    """Luis's node with a team log of his own, `tm_legacy`, where Bea is a member with a
    passkey: made through `team create` and the page's routes."""
    cli = Cli(tmp_path / "h", capsys)
    cli("init", "--node", "n_luis_mac")
    remote = bare_remote(tmp_path / "legacy.git")
    out = cli.ok(
        "team", "create", "--name", "Legacy", "--project", "tm_legacy", "--log-remote", remote,
        "--person", "p_luis", "--origin", ORIGIN,
    )  # fmt: skip
    home = Home(tmp_path / "h")
    page = Page(TestClient(create_app(home)), code_of(out))
    luis = Person("p_luis")
    assert page.register(luis, "tm_legacy").status_code == 200
    sign_all(page, luis)
    draft(page, "tm_legacy", "person.added", {"person": "p_bea", "name": "Bea"})
    draft(page, "tm_legacy", "role.granted", {"person": "p_bea", "role": "dev", "scope": "team"})
    sign_all(page, luis)
    invite(page, "tm_legacy", Person("p_bea"))
    sign_all(page, luis)
    return cli, home, page


def passkey_of(home: Home, person: str) -> str:
    [key] = {c.key for c in home.load().credentials.values() if c.person == person}
    return key


def test_an_organization_with_a_linked_and_a_new_project_through_cli_and_api(
    luis_node: tuple[Cli, Home, Page], tmp_path: Path
) -> None:
    cli, home, page = luis_node
    luis, ana = Person("p_luis"), Person("p_ana")
    key = passkey_of(home, "p_luis")

    # 1. The organization, signed with the passkey Luis already has.
    out = cli.ok(
        "org", "create", "--name", "Acme", "--org", ORG, "--person", "p_luis",
        "--log-remote", bare_remote(tmp_path / "org.git"), "--passkey", key, "--origin", ORIGIN,
        "--adopt-keys",
    )  # fmt: skip
    assert "sign organization.created" in out and "/sign#s=" in out
    signed = sign_all(page, luis)
    assert [d["type"] for d in signed] == ["organization.created", "key.registered"]
    org = doc_of(home, ORG)
    assert org["organization"]["id"] == ORG
    assert org["roles"]["p_luis"] == {"organization": ["admin"]}
    assert org["keys"][key]["key_class"] == "presence"
    assert home.load().teams[ORG].organization == ORG

    # 2. The people of tm_legacy into the organization log: Bea and her passkey.
    out = cli.ok("org", "import", "--from", "tm_legacy")
    assert "each is signed alone" in out
    signed = sign_all(page, luis)
    assert [(d["type"], d["data"]["person"]) for d in signed] == [
        ("person.added", "p_bea"),
        ("key.registered", "p_bea"),
    ]
    assert cli.ok("org", "import", "--from", "tm_legacy").startswith("every person")

    # 3. tm_legacy becomes a project of org_acme: project.created and team.organization_set.
    out = cli.ok(
        "project", "create", "--name", "Legacy", "--repo", "github.com/acme/legacy",
        "--team", "tm_legacy",
    )  # fmt: skip
    signed = sign_all(page, luis)
    assert sorted(d["type"] for d in signed) == ["project.created", "team.organization_set"]
    [created] = [d for d in signed if d["type"] == "project.created"]
    legacy = doc_of(home, "tm_legacy")
    assert legacy["team"]["organization"] == ORG
    assert legacy["team"]["project_event"] == created["id"]
    assert "team upgrade" in out
    upgraded = cli.ok("team", "upgrade", "--project", "tm_legacy")
    assert f"tm_legacy is in {ORG} on this node" in upgraded

    # 4. A new project, whose log starts with Luis's passkey of the organization.
    out = cli.ok(
        "project", "create", "--name", "Payments",
        "--repo", "github.com/acme/pay,github.com/acme/web",
        "--log-remote", bare_remote(tmp_path / "pay.git"),
    )  # fmt: skip
    assert "project tm_payments of org_acme" in out
    signed = sign_all(page, luis)
    types = [d["type"] for d in signed]
    assert sorted(types[:2]) == ["project.created", "team.created"]
    assert sorted(types[2:]) == ["key.registered", "role.granted", "role.granted"]
    payments = doc_of(home, "tm_payments")
    assert payments["team"]["organization"] == ORG
    assert payments["keys"][key]["key_class"] == "presence"
    node_key = home.load().key
    # The node key Luis registered in the organization log is replicated, not new.
    assert (
        payments["replicas"][payments["keys"][node_key]["registered_by"]]["event"]
        == (org["keys"][node_key]["registered_by"])
    )
    org = doc_of(home, ORG)
    assert sorted(org["projects"]) == ["tm_legacy", "tm_payments"]
    assert org["projects"]["tm_payments"]["repos"] == ["github.com/acme/pay", "github.com/acme/web"]
    assert org["projects"]["tm_payments"]["log"] == f"{tmp_path.name}/pay"

    # 5. Ana joins the organization, with a passkey, and is replicated into tm_payments only.
    draft(page, ORG, "person.added", {"person": "p_ana", "name": "Ana"})
    sign_all(page, luis)
    invite(page, ORG, ana)
    sign_all(page, luis)
    out = cli.ok("org", "replicate", "--person", "p_ana", "--project", "tm_payments")
    assert "(replica, tm_payments)" in out
    waiting = [d["id"] for d in page.drafts()]
    assert len(waiting) == 2
    response = page.sign_batch(luis, "tm_payments", waiting)  # decision 840c1d0e, alt 1
    assert response.status_code == 201, response.text
    cli.ok("role", "grant", "--person", "p_ana", "--role", "dev", "--project", "tm_payments")
    sign_all(page, luis)
    payments = doc_of(home, "tm_payments")
    assert payments["roles"]["p_ana"] == {"team": ["dev"]}
    assert "p_ana" not in doc_of(home, "tm_legacy")["persons"]

    # Nothing left to replicate: tm_legacy's own events are in effect, not replicas.
    status = replicas.status(home, home.load(), ORG)
    assert {p: s["missing"] for p, s in status["projects"].items()} == {
        "tm_legacy": [],
        "tm_payments": [],
    }

    # Every log verifies, before and after its sync.
    for log in (ORG, "tm_legacy", "tm_payments"):
        assert "ok" in cli.ok("verify", "--project", log)
        cli.ok("sync", "--project", log)
        assert "ok" in cli.ok("verify", "--project", log)
        with TeamNode(home, log) as node:
            assert not list(node.store.rows(Status.INVALID))

    # Another node with a key registered in tm_legacy (a CI node) joins it after the
    # link: it keeps that key for org_acme instead of making a new one.
    ci = Cli(tmp_path / "ci", cli.capsys)
    key_file = home.key_path("n_luis_mac", ORG)
    ci.ok("init", "--node", "n_luis_mac", "--key-file", str(key_file))
    ci.ok("team", "join", "--log-remote", home.load().teams["tm_legacy"].log_remote,
          "--person", "p_luis")  # fmt: skip
    ci_home = Home(tmp_path / "ci")
    ci_config = ci_home.load()
    assert ci_config.teams["tm_legacy"].organization == ORG
    assert ci_home.public_key(ci_config, ORG) == home.public_key(home.load(), ORG)


def test_a_project_needs_an_admin_of_the_organization(
    luis_node: tuple[Cli, Home, Page], tmp_path: Path
) -> None:
    cli, home, page = luis_node
    remote = bare_remote(tmp_path / "org.git")
    cli.ok(
        "org", "create", "--name", "Acme", "--person", "p_luis", "--log-remote", remote,
        "--passkey", passkey_of(home, "p_luis"), "--origin", ORIGIN,
    )  # fmt: skip
    # Not signed yet: the organization log is not on this node.
    code, _, err = cli(
        "project", "create", "--name", "Pay", "--repo", "github.com/acme/pay", "--team", "tm_legacy"
    )
    assert code == 2 and "organization" in err
    sign_all(page, Person("p_luis"))
    with pytest.raises(SystemExit):  # argparse: --log-remote or --team
        cli("project", "create", "--name", "Pay", "--repo", "github.com/acme/pay")
    response = page.client.post(
        f"/api/o/{ORG}/projects",
        json={"name": "Pay", "repos": ["github.com/acme/pay"], "team": "tm_nope"},
        headers=page.headers,
    )
    assert response.status_code == 404
    # Bea is no admin of the organization: the CLI acts for the node's person, so ask core.
    from agatha_node.organizations import OrganizationError, create_project

    with pytest.raises(OrganizationError, match="not an admin"):
        create_project(home, ORG, "p_bea", "Pay", ["github.com/acme/pay"], team="tm_legacy")


def test_upgrade_refuses_an_organization_with_another_node_key(
    luis_node: tuple[Cli, Home, Page], tmp_path: Path
) -> None:
    """Without --adopt-keys the organization has a new node key on this node: tm_legacy,
    whose log registers k_luis_mac with the old one, is not moved onto it."""
    cli, home, page = luis_node
    luis = Person("p_luis")
    cli.ok(
        "org", "create", "--name", "Acme", "--org", ORG, "--person", "p_luis",
        "--log-remote", bare_remote(tmp_path / "org.git"),
        "--passkey", passkey_of(home, "p_luis"), "--origin", ORIGIN,
    )  # fmt: skip
    sign_all(page, luis)
    config = home.load()
    assert home.public_key(config, ORG) != home.public_key(config)
    cli.ok("project", "create", "--name", "Legacy", "--repo", "github.com/acme/legacy",
           "--team", "tm_legacy")  # fmt: skip
    sign_all(page, luis)
    code, _, err = cli("team", "upgrade", "--project", "tm_legacy")
    assert code == 2 and "would sign with a key it does not know" in err
    assert home.load().teams["tm_legacy"].organization is None
    assert home.key_path("n_luis_mac").exists()


def test_the_web_creates_an_organization_and_a_project(
    luis_node: tuple[Cli, Home, Page], tmp_path: Path
) -> None:
    _, home, page = luis_node
    client, headers = page.client, page.headers
    body = {
        "organization": ORG,
        "name": "Acme",
        "person": "p_luis",
        "log_remote": bare_remote(tmp_path / "org.git"),
        "origins": [ORIGIN],
    }
    response = client.post("/api/organizations", json=body, headers=headers)
    assert response.status_code == 201, response.text
    assert response.json()["page"] == "register"
    assert response.json()["draft"]["type"] == "organization.created"
    # A second passkey of Luis, created for the organization on the Register page.
    luis2 = Person("p_luis", device="org")
    assert page.register(luis2, ORG).status_code == 200
    sign_all(page, luis2)
    assert doc_of(home, ORG)["roles"]["p_luis"] == {"organization": ["admin"]}

    project = {
        "name": "Payments",
        "repos": ["github.com/acme/pay"],
        "log_remote": bare_remote(tmp_path / "pay.git"),
    }
    response = client.post(f"/api/o/{ORG}/projects", json=project, headers=headers)
    assert response.status_code == 201, response.text
    made = response.json()["drafts"]
    assert [d["type"] for d in made] == ["project.created", "team.created"]
    assert made[1]["data"]["project_event"] == made[0]["id"]
    assert made[1]["ready"]
    sign_all(page, luis2)
    assert doc_of(home, "tm_payments")["team"]["organization"] == ORG
    # Without a web session nothing is drafted.
    assert client.post(f"/api/o/{ORG}/projects", json=project).status_code == 401
    assert client.post("/api/organizations", json=body).status_code == 401


# The migration of tm_example (spec 08, docs/dogfood/migrate-to-org-example.md), as a
# dry run: AGATHA_MIGRATION_LOG=<a copy of the log clone>/events. The organization log is
# new, so a test passkey founds it; `team.organization_set` must be signed in tm_example
# by its admin, whose passkey is not here, so it reuses the signature of the log's last
# event by that admin and is projected without the store (core/tests/test_organizations.py
# does the same). Test-only: the real logs are never touched.
LIVE_LOG = os.environ.get("AGATHA_MIGRATION_LOG")


def without_organization(doc: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in doc.items() if k not in ("at", "events")}
    out["team"] = {
        k: v for k, v in doc["team"].items() if k not in ("organization", "project_event")
    }
    return out


@pytest.mark.skipif(LIVE_LOG is None, reason="AGATHA_MIGRATION_LOG not set")
def test_dry_run_of_the_migration_of_the_live_log(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert LIVE_LOG is not None
    events = [json.loads(p.read_text()) for p in sorted(Path(LIVE_LOG).glob("*/*.json"))]
    remote = bare_remote(tmp_path / "agatha-log.git")
    seed_log(remote, events, tmp_path)
    cli = Cli(tmp_path / "h", capsys)
    cli("init", "--node", "n_luis_mac")
    cli.ok("team", "join", "--log-remote", remote, "--person", "p_luis")
    home = Home(tmp_path / "h")
    before = doc_of(home, "tm_example")
    admin = before["team"]["created_by"]
    org_id = "org_example"

    # Steps 1-2: the organization log, its founder, the people of tm_example.
    out = cli.ok(
        "org", "create", "--name", "Example", "--org", org_id, "--person", admin,
        "--log-remote", bare_remote(tmp_path / "agatha-org-log.git"), "--origin", ORIGIN,
        "--adopt-keys",
    )  # fmt: skip
    page = Page(TestClient(create_app(home)), code_of(out))
    founder = Person(admin, device="dry-run")
    assert page.register(founder, org_id).status_code == 200
    sign_all(page, founder)
    cli.ok("org", "import", "--from", "tm_example")
    sign_all(page, founder)
    out = cli.ok(
        "project", "create", "--name", before["team"]["name"],
        "--repo", "github.com/agathaos-dev/agathaos", "--team", "tm_example",
    )  # fmt: skip
    [link] = [d for d in page.drafts() if d["type"] == "team.organization_set"]
    [created] = [d for d in page.drafts() if d["type"] == "project.created"]
    assert page.sign(founder, created["id"]).status_code == 201
    org = doc_of(home, org_id)
    assert sorted(org["persons"]) == sorted(before["persons"])
    assert org["projects"]["tm_example"]["repos"] == ["github.com/agathaos-dev/agathaos"]
    assert "ok" in cli.ok("verify", "--project", org_id)
    # The organization adopted the node key tm_example uses, so it stays the same there.
    config = home.load()
    assert home.public_key(config, org_id) == home.public_key(config)
    node_key = org["keys"][config.key]
    assert node_key["key_class"] == "node" and node_key["person"] == admin

    # Step 3: team.organization_set, as drafted, with a borrowed signature.
    from agatha_core.projection import project
    from agatha_node import drafts as node_drafts

    found = node_drafts.find(home, link["id"])
    assert found is not None
    signed = [
        e
        for e in events
        if e["actor"] == {"kind": "person", "person": admin}
        and e["signature"]["scheme"] == "webauthn-es256"
    ]
    last = max(signed, key=lambda e: (e["clock"]["ms"], e["clock"]["c"]))
    migration = {**found.body, "id": link["id"], "signature": last["signature"]}
    assert migration["data"] == {"organization": org_id, "project_event": created["id"]}
    with TeamNode(home, "tm_example") as node:
        valid = node.store.valid_events()
    after = project([*valid, migration]).as_dict()
    assert link["id"] not in {i["event"] for i in after["invalid_by_authority"]}
    assert after["team"]["organization"] == org_id
    assert after["team"]["project_event"] == created["id"]
    assert without_organization(after) == without_organization(before)
    # Nothing to replicate afterwards: tm_example's own access events are in effect.
    with TeamNode(home, org_id) as org_node:
        originals = replicas.originals(org_node)
    assert replicas.missing_in(after, originals, after["persons"]) == []


def test_settings_reads_an_organization_log_next_to_a_project_log(
    luis_node: tuple[Cli, Home, Page], tmp_path: Path
) -> None:
    """A node holding an organization log and a project log: the members view of each
    answers 200, the organization's with its roles at scope `organization`, and
    `agatha person add` drafts `person.added` in either without the web."""
    cli, home, page = luis_node
    luis = Person("p_luis")
    cli.ok(
        "org", "create", "--name", "Acme", "--org", ORG, "--person", "p_luis",
        "--log-remote", bare_remote(tmp_path / "org.git"), "--passkey", passkey_of(home, "p_luis"),
        "--origin", ORIGIN, "--adopt-keys",
    )  # fmt: skip
    sign_all(page, luis)

    response = page.client.get(f"/api/t/{ORG}/members")
    assert response.status_code == 200, response.text
    view = response.json()
    assert (view["team"], view["kind"], view["name"]) == (ORG, "organization", "Acme")
    assert view["actions"] == ["person.added"]
    assert view["role_scopes"] == [{"scope": "organization", "title": None}]
    [member] = view["members"]
    assert member["person"] == "p_luis"
    assert {(r["scope"], r["role"]) for r in member["roles"]} == {("organization", "admin")}
    assert "no_admin_left" in member["roles"][0]["warnings"]
    assert page.client.get(f"/api/t/{ORG}/gates").status_code == 200  # the page reads it too
    project = page.client.get("/api/t/tm_legacy/members")
    assert project.status_code == 200, project.text
    assert project.json()["kind"] == "team"
    assert {m["person"] for m in project.json()["members"]} == {"p_bea", "p_luis"}

    # `person add`, in the organization log and in the project log.
    out = cli.ok("person", "add", "--person", "p_ana", "--name", "Ana", "--project", ORG)
    assert "person.added  p_ana (Ana)" in out and "/sign#s=" in out
    out = cli.ok("person", "add", "--person", "p_cai", "--name", "Cai", "--project", "tm_legacy")
    assert "person.added  p_cai (Cai)" in out
    cli.ok("role", "grant", "--person", "p_ana", "--role", "dev", "--project", ORG)
    sign_all(page, luis)
    assert doc_of(home, ORG)["persons"]["p_ana"]["name"] == "Ana"
    assert doc_of(home, ORG)["roles"]["p_ana"] == {"organization": ["dev"]}
    assert doc_of(home, "tm_legacy")["persons"]["p_cai"]["name"] == "Cai"
    with TeamNode(home, ORG) as node:
        assert not list(node.store.rows(Status.INVALID))

    # Refused as the Settings page refuses it: a member already, a malformed id.
    code, _, err = cli("person", "add", "--person", "p_bea", "--name", "B", "--team", "tm_legacy")
    assert code == 2 and "p_bea is a member already" in err
    code, _, err = cli("person", "add", "--person", "ana", "--name", "Ana", "--project", ORG)
    assert code == 2 and "p_<name>" in err
