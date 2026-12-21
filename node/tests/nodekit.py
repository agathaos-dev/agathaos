"""Test-only helpers for node tests: people with software passkeys.

Person events need a presence key (CLAUDE.md, invariant 4). Node tests sign
them here with the software authenticator of spec/reference (through
core/tests/testkit.py), either directly (`Team`) or through the node's draft
and passkey routes as the web page does (`Page`). Nothing in agatha_node
imports this module.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import threading
import time
from collections.abc import Iterator, Mapping, MutableMapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
from agatha_core.clock import next_clock
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import FORMAT, compute_id
from agatha_core.store import LogStore, SQLiteEventStore
from agatha_core.validate import Status
from agatha_node.config import Home
from agatha_node.github import GitHubClient, api_base
from agatha_node.serve import make_server
from agatha_node.team import TeamNode, encryption_key_draft, join, node_key_draft
from testkit import soft_webauthn

ORIGIN = "http://localhost:7340"
T0 = 1792569600000  # 2026-10-21T00:00:00Z, as in spec/reference/log_builder.py
FLAG_UP, FLAG_UV, FLAG_AT = 0x01, 0x04, 0x40


class Person:
    """A person with a software passkey (test-only)."""

    def __init__(self, person: str, origin: str = ORIGIN, device: str | None = None) -> None:
        self.person = person
        self.key = f"k_{person.removeprefix('p_')}_{device or 'passkey'}"
        self.authenticator = soft_webauthn.SoftAuthenticator(self.key, origin)
        self.clock_node = "n_" + person.removeprefix("p_") + "_web"
        # Another device of the same person holds another credential.
        name = "credential:" + person + (f":{device}" if device else "")
        self.credential = hashlib.sha256(name.encode()).digest()[:16]

    def public_key(self) -> str:
        key: str = self.authenticator.public_key_b64url()
        return key

    def sign(
        self,
        team: str,
        type_: str,
        data: Mapping[str, Any],
        parents: Sequence[Mapping[str, Any]],
        wall_ms: int,
    ) -> dict[str, Any]:
        event: dict[str, Any] = {
            "format": FORMAT,
            "team": team,
            "type": type_,
            "actor": {"kind": "person", "person": self.person},
            "clock": dict(next_clock(wall_ms, [p["clock"] for p in parents], self.clock_node)),
            "parents": sorted(p["id"] for p in parents),
            "data": dict(data),
        }
        event["id"] = compute_id(event)
        event["signature"] = self.authenticator.signature_for(event["id"], self.key)
        return event


def cose_es256(point: bytes) -> bytes:
    """COSE_Key of a P-256 point in CTAP2 canonical CBOR: {1: 2, 3: -7, -1: 1, -2: x, -3: y}."""
    return (
        bytes.fromhex("a5010203262001215820") + point[1:33] + bytes.fromhex("225820") + point[33:]
    )


def credential_id(person: Person) -> bytes:
    return person.credential


def registration(
    person: Person,
    challenge: bytes,
    *,
    origin: str = ORIGIN,
    flags: int = FLAG_UP | FLAG_UV | FLAG_AT,
    cred: bytes | None = None,
    cose: bytes | None = None,
    type_: str = "webauthn.create",
) -> dict[str, str]:
    """A registration response as the page sends it, made by the software passkey.

    authenticatorData per WebAuthn L3 section 6.1 with attested credential data
    (zero AAGUID); `public_key` is the SPKI that `getPublicKey()` returns.
    """
    from cryptography.hazmat.primitives import serialization

    cred = credential_id(person) if cred is None else cred
    point = person.authenticator.public_key_raw()
    client = {"type": type_, "challenge": b64url_encode(challenge), "origin": origin}
    client_data = json.dumps({**client, "crossOrigin": False}, separators=(",", ":")).encode()
    host = origin.split("//", 1)[1].split(":", 1)[0]
    auth = (
        hashlib.sha256(host.encode()).digest()
        + bytes([flags])
        + (0).to_bytes(4, "big")
        + bytes(16)
        + len(cred).to_bytes(2, "big")
        + cred
        + (cose_es256(point) if cose is None else cose)
    )
    spki = person.authenticator.private_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return {
        "credential_id": b64url_encode(cred),
        "client": b64url_encode(client_data),
        "authenticator": b64url_encode(auth),
        "public_key": b64url_encode(spki),
    }


COOKIE = "agatha_login"  # agatha_node.login.COOKIE


class Page:
    """Drives the node's draft and passkey routes as the web page does (test-only)."""

    def __init__(self, client: Any, code: str) -> None:
        # The entry code of `agatha open` opens a local account session, carried by
        # its cookie (decision ec1fecee); kept in `headers`, so the client's other
        # requests stay anonymous.
        response = client.post("/api/web/session", json={"code": code})
        assert response.status_code == 200, response.text
        token = response.cookies[COOKIE]
        client.cookies.clear()
        # A client of its own: a renewed cookie never reaches the caller's client.
        self.client = type(client)(client.app, base_url=str(client.base_url))
        self.headers = {"cookie": f"{COOKIE}={token}"}

    def drafts(self) -> list[dict[str, Any]]:
        response = self.client.get("/api/drafts", headers=self.headers)
        assert response.status_code == 200, response.text
        found: list[dict[str, Any]] = response.json()["drafts"]
        return found

    def register(self, person: Person, team: str, **options: Any) -> Any:
        response = self.client.post(
            "/api/webauthn/register/options", json={"team": team}, headers=self.headers
        )
        assert response.status_code == 200, response.text
        challenge = b64url_decode(response.json()["publicKey"]["challenge"])
        body = {"team": team, **registration(person, challenge, **options)}
        return self.client.post("/api/webauthn/register/verify", json=body, headers=self.headers)

    def register_here(self, person: Person, team: str, name: str | None = None) -> Any:
        """A passkey added from the Settings page, through the team's registration routes."""
        response = self.client.post(
            f"/api/t/{team}/webauthn/register/options", headers=self.headers
        )
        assert response.status_code == 200, response.text
        challenge = b64url_decode(response.json()["publicKey"]["challenge"])
        return self.client.post(
            f"/api/t/{team}/webauthn/register/verify",
            json=registration(person, challenge) | ({} if name is None else {"name": name}),
            headers=self.headers,
        )

    def options(self, draft_id: str) -> Any:
        return self.client.post(
            "/api/webauthn/sign/options", json={"draft": draft_id}, headers=self.headers
        )

    def sign(self, person: Person, draft_id: str, flags: int = FLAG_UP | FLAG_UV) -> Any:
        response = self.options(draft_id)
        if response.status_code != 200:
            return response
        options = response.json()["publicKey"]
        allowed = [c["id"] for c in options["allowCredentials"]]
        cred = b64url_encode(credential_id(person))
        assert cred in allowed, (cred, allowed)
        auth, client, sig = person.authenticator.assert_challenge(
            b64url_decode(options["challenge"]), flags=flags
        )
        body = {
            "credential_id": cred,
            "authenticator": b64url_encode(auth),
            "client": b64url_encode(client),
            "signature": b64url_encode(sig),
        }
        return self.client.post(
            f"/api/drafts/{draft_id}/signature", json=body, headers=self.headers
        )

    def batch_options(self, team: str, draft_ids: Sequence[str]) -> Any:
        return self.client.post(
            f"/api/t/{team}/webauthn/sign/batch/options",
            json={"drafts": list(draft_ids)},
            headers=self.headers,
        )

    def sign_batch(
        self,
        person: Person,
        team: str,
        draft_ids: Sequence[str],
        signed: Sequence[str] | None = None,
    ) -> Any:
        """Sign drafts with one assertion of the reference batch signer, as the page
        does; `signed` makes the assertion over another list of ids."""
        response = self.batch_options(team, draft_ids)
        if response.status_code != 200:
            return response
        options = response.json()["publicKey"]
        cred = b64url_encode(credential_id(person))
        assert cred in [c["id"] for c in options["allowCredentials"]]
        listed = sorted(draft_ids if signed is None else signed)
        signature = person.authenticator.batch_signature_for(listed, person.key)
        body = {
            "drafts": list(draft_ids),
            "credential_id": cred,
            "authenticator": signature["authenticator"],
            "client": signature["client"],
            "signature": signature["value"],
        }
        return self.client.post(
            f"/api/t/{team}/drafts/batch/signature", json=body, headers=self.headers
        )


class InvitePage:
    """Drives the invitation routes as the /invite page does (test-only)."""

    def __init__(self, client: Any, code: str) -> None:
        self.client = client
        response = client.post("/api/web/invitation", json={"code": code})
        assert response.status_code == 200, response.text
        self.invitation: dict[str, Any] = response.json()
        self.headers = {"Authorization": f"Bearer {self.invitation['token']}"}

    def options(self) -> Any:
        return self.client.post("/api/invitation/register/options", headers=self.headers)

    def register(self, person: Person) -> Any:
        response = self.options()
        assert response.status_code == 200, response.text
        challenge = b64url_decode(response.json()["publicKey"]["challenge"])
        return self.client.post(
            "/api/invitation/register/verify",
            json=registration(person, challenge),
            headers=self.headers,
        )


def heads_of(store: LogStore) -> list[dict[str, Any]]:
    events = []
    for head in store.heads():
        stored = store.get(head)
        assert stored is not None and stored.event is not None
        events.append(stored.event)
    return events


class Team:
    """Signs the person events of one team against a store's current heads."""

    def __init__(self, team: str = "tm_test", founder: str = "p_luis", wall: int = T0) -> None:
        self.team = team
        self.people: dict[str, Person] = {founder: Person(founder)}
        self.founder = founder
        self.wall = wall

    def person(self, name: str) -> Person:
        return self.people.setdefault(name, Person(name))

    def sign(
        self, store: LogStore, type_: str, data: Mapping[str, Any], by: str | None = None
    ) -> dict[str, Any]:
        self.wall += 1000
        person = self.person(by or self.founder)
        return person.sign(self.team, type_, data, heads_of(store), self.wall)

    def submit(
        self, store: LogStore, type_: str, data: Mapping[str, Any], by: str | None = None
    ) -> dict[str, Any]:
        event = self.sign(store, type_, data, by)
        result = store.append(event)
        assert result.status is Status.VALID, (type_, result)
        return event

    # -- common sequences ----------------------------------------------------

    def create(self, store: LogStore, roles: tuple[str, ...] = ("decider", "dev")) -> None:
        """team.created by the founder, who then grants itself `roles`."""
        founder = self.people[self.founder]
        self.wall += 1000
        event = founder.sign(
            self.team,
            "team.created",
            {
                "name": "Test team",
                "webauthn_origins": [ORIGIN],
                "initial_key": {"key": founder.key, "public_key": founder.public_key()},
            },
            [],
            self.wall,
        )
        assert store.append(event).status is Status.VALID
        for role in roles:
            self.grant(store, self.founder, role)

    def grant(self, store: LogStore, person: str, role: str) -> dict[str, Any]:
        return self.submit(store, "role.granted", {"person": person, "role": role, "scope": "team"})

    def add_person(self, store: LogStore, person: str, roles: tuple[str, ...] = ()) -> None:
        added = self.person(person)
        self.submit(store, "person.added", {"person": person, "name": person.title()})
        self.submit(
            store,
            "key.registered",
            {
                "key": added.key,
                "key_class": "presence",
                "person": person,
                "public_key": added.public_key(),
            },
        )
        for role in roles:
            self.grant(store, person, role)

    def register_node(
        self,
        store: LogStore,
        key_draft: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Sign the `key.registered` draft printed by `agatha key register --node`."""
        data = key_draft["data"]
        return self.submit(store, "key.registered", data, by=data["person"])

    def initiative(self, store: LogStore, repos: list[str]) -> str:
        event = self.submit(
            store, "initiative.created", {"title": "Initiative", "repos": repos, "priority": 1}
        )
        return str(event["id"])

    def task(self, store: LogStore, initiative: str, title: str = "Task") -> str:
        event = self.submit(store, "task.created", {"initiative": initiative, "title": title})
        return str(event["id"])


# -- git helpers -------------------------------------------------------------

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Test Author",
    "GIT_AUTHOR_EMAIL": "author@example.com",
    "GIT_COMMITTER_NAME": "Test Author",
    "GIT_COMMITTER_EMAIL": "author@example.com",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
}


def git(cwd: Path, *args: str, env: Mapping[str, str] | None = None) -> str:
    import os

    full_env = {**os.environ, **GIT_ENV, **(env or {})}
    result = subprocess.run(
        ["git", *args], cwd=cwd, env=full_env, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def bare_remote(path: Path) -> str:
    path.mkdir(parents=True)
    git(path, "init", "--bare", "--initial-branch=main", "-q")
    return str(path)


def seed_log(remote: str, events: Sequence[Mapping[str, Any]], workdir: Path) -> None:
    """Push event files to a log remote as a person's tool would (test setup)."""
    from agatha_core.ids import event_file_bytes, event_path

    clone = workdir / "seed"
    git(workdir, "clone", "-q", remote, "seed")
    git(clone, "symbolic-ref", "HEAD", "refs/heads/main")
    for event in events:
        target = clone / event_path(event["id"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(event_file_bytes(event))
    git(clone, "add", "events")
    git(clone, "commit", "-q", "-m", f"seed: {len(events)} events")
    git(clone, "push", "-q", "origin", "HEAD:refs/heads/main")


# -- a team with nodes -------------------------------------------------------

REPOS = ["github.com/acme/api", "github.com/acme/web"]


@dataclass
class Fleet:
    """A team log remote with one node home per (node, person), all joined."""

    remote: str
    team: Team
    homes: dict[str, Home]
    initiative: str
    task: str

    def node(self, name: str) -> TeamNode:
        return TeamNode(self.homes[name], self.team.team)


def found_team(
    tmp_path: Path,
    nodes: Mapping[str, str] | None = None,
    repos: Sequence[str] = tuple(REPOS),
    encryption: bool = False,
) -> Fleet:
    """Create a team (founder p_luis), register each node's key, one task; join all.

    With `encryption`, each node's encryption key is registered too.
    """
    nodes = nodes or {"n_luis_mac": "p_luis", "n_ana_mac": "p_ana"}
    remote = bare_remote(tmp_path / "log.git")
    seed = SQLiteEventStore(":memory:")
    team = Team()
    team.create(seed)
    homes: dict[str, Home] = {}
    for node, person in nodes.items():
        home = Home(tmp_path / node)
        config = home.init(node)
        homes[node] = home
        if person not in team.people:
            team.add_person(seed, person, roles=("dev",))
        team.register_node(seed, node_key_draft(home, config, team.team, person))
        if encryption:
            team.register_node(seed, encryption_key_draft(home, config, team.team, person))
    initiative = team.initiative(seed, list(repos))
    task = team.task(seed, initiative)
    seed_log(remote, seed.valid_events(), tmp_path)
    for node, person in nodes.items():
        joined, _ = join(homes[node], remote, person)
        assert joined == team.team
    return Fleet(remote, team, homes, initiative, task)


@contextmanager
def running_daemon(home: Home) -> Iterator[str]:
    """`agatha serve` for `home` on a free port, in a thread; yields its base URL."""
    server = make_server(home, port=0)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(timeout=10)


# -- recorded GitHub interactions --------------------------------------------

FIXTURES = Path(__file__).parent / "fixtures"


class Cassette:
    """Answers GitHub requests from a recorded fixture (fixtures/github/README.md)."""

    def __init__(self, name: str, values: Mapping[str, str] | None = None) -> None:
        text = (FIXTURES / "github" / name).read_text(encoding="utf-8")
        for key, value in (values or {}).items():
            text = text.replace("{{" + key + "}}", value)
        self.doc = json.loads(text)
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        page = int(request.url.params.get("page", "1"))
        head_sha = request.url.params.get("head_sha")
        for interaction in self.doc["interactions"]:
            recorded = interaction["request"]
            if (
                recorded["method"] == request.method
                and recorded["path"] == request.url.path
                and recorded.get("page", 1) == page
                # A listing by commit is answered only by an interaction recorded for it.
                and recorded.get("params", {}).get("head_sha") == head_sha
            ):
                response = interaction["response"]
                etag = response["headers"].get("etag")
                if etag is not None and request.headers.get("if-none-match") == etag:
                    return httpx2.Response(304, headers={"etag": etag})
                body = response["body"]
                created = request.url.params.get("created", "")
                if created.startswith(">=") and isinstance(body, dict) and "workflow_runs" in body:
                    # `created=>=DATE`: only the runs created at or after DATE, as GitHub does.
                    runs = [r for r in body["workflow_runs"] if r["created_at"] >= created[2:]]
                    body = {**body, "total_count": len(runs), "workflow_runs": runs}
                return httpx2.Response(response["status"], headers=response["headers"], json=body)
        raise AssertionError(f"unexpected request {request.method} {request.url}")

    def client(self, host: str, etags: MutableMapping[str, str]) -> GitHubClient:
        transport = httpx2.MockTransport(self.handle)
        return GitHubClient(api_base(host), "test-token", transport=transport, etags=etags)


class RunsListing:
    """GitHub's workflow runs listing over many runs (fixtures/github/README.md, "More
    than 1,000 runs"): newest first, `per_page` and `page` with a `Link` header, and
    `created` as `>=A` or `A..B` (both ends included). A filtered listing stops at
    `cap` runs; `total_count` is the full count, or the cap when `capped_count`."""

    def __init__(
        self, runs: list[dict[str, Any]], cap: int = 1000, capped_count: bool = False
    ) -> None:
        self.runs = sorted(runs, key=lambda r: (r["created_at"], r["id"]), reverse=True)
        self.cap = cap
        self.capped_count = capped_count
        self.requests: list[httpx2.Request] = []

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.method != "GET" or not request.url.path.endswith("/actions/runs"):
            raise AssertionError(f"unexpected request {request.method} {request.url}")
        params = request.url.params
        runs, created = self.runs, params.get("created")
        if created is not None:
            if created.startswith(">="):
                low, high = created[2:], "9999"
            else:
                low, high = created.split("..")
            runs = [r for r in runs if low <= r["created_at"] <= high]
        total = len(runs)
        if created is not None and total > self.cap:
            runs = runs[: self.cap]
            if self.capped_count:
                total = self.cap
        per_page, page = int(params.get("per_page", "30")), int(params.get("page", "1"))
        headers = {}
        if page * per_page < len(runs):
            headers["link"] = f'<{request.url.copy_merge_params({"page": page + 1})}>; rel="next"'
        listed = runs[(page - 1) * per_page : page * per_page]
        body = {"total_count": total, "workflow_runs": listed}
        return httpx2.Response(200, headers=headers, json=body)

    def client(self, host: str, etags: MutableMapping[str, str]) -> GitHubClient:
        transport = httpx2.MockTransport(self.handle)
        return GitHubClient(api_base(host), "test-token", transport=transport, etags=etags)
