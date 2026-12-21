"""Build signed agatha/v0 team logs for vectors and tests.

Uses the reference implementation (canonical form, ids, ed25519, clock) and the
software WebAuthn authenticator for person events. Deterministic: keys come
from fixed seeds, ECDSA nonces from RFC 6979, wall time from a counter.

Payload shapes follow docs/spec-questions/0001-key-and-signature-encodings.md.
"""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agatha_ref as ref  # noqa: E402
from soft_webauthn import SoftAuthenticator, b64url  # noqa: E402

ORIGIN = "http://localhost:7340"
T0 = 1792569600000


def node_private_key(name: str) -> Ed25519PrivateKey:
    seed = hashlib.sha256(("agatha-test-key:" + name).encode()).digest()
    return Ed25519PrivateKey.from_private_bytes(seed)


def node_public_b64url(name: str) -> str:
    raw = node_private_key(name).public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    return b64url(raw)


class LogBuilder:
    """Emit events like a set of nodes would; parents default to the current heads."""

    def __init__(self, team: str = "tm_test", origin: str = ORIGIN, step_ms: int = 1000):
        self.team = team
        self.origin = origin
        self.step_ms = step_ms
        self.wall = T0
        self.events: list[dict] = []
        self.by_id: dict[str, dict] = {}
        self.authenticators: dict[str, SoftAuthenticator] = {}  # presence key id -> authenticator
        self.presence_key_of: dict[str, str] = {}  # person -> presence key id
        self.node_keys: dict[str, Ed25519PrivateKey] = {}  # node key id -> private key
        self.node_key_of_person: dict[str, str] = {}  # person -> node key id (agents)
        self.node_key_of_node: dict[str, str] = {}  # node -> node key id (systems)
        self._batch: list[dict] | None = None  # person events waiting for one assertion

    # -- actors -------------------------------------------------------------

    @staticmethod
    def person(name: str) -> dict:
        return {"kind": "person", "person": name}

    @staticmethod
    def agent(name: str, tool: str = "claude-code") -> dict:
        return {"kind": "agent", "person": name, "tool": tool}

    @staticmethod
    def system(node: str, source: str = "git") -> dict:
        return {"kind": "system", "node": node, "source": source}

    # -- emission -----------------------------------------------------------

    def heads(self) -> list[str]:
        referenced = {p for e in self.events for p in e["parents"]}
        return sorted(e["id"] for e in self.events if e["id"] not in referenced)

    def emit(self, type_: str, actor: dict, data: dict, *, parents: list[str] | None = None,
             wall: int | None = None, key: str | None = None, content: dict | None = None,
             signature_options: dict | None = None) -> dict:
        parents = self.heads() if parents is None else sorted(parents)
        if wall is None:
            self.wall += self.step_ms
            wall = self.wall
        node = self._clock_node(actor)
        clock = ref.next_clock(wall, [self.by_id[p]["clock"] for p in parents], node)
        event = {"format": ref.FORMAT, "team": self.team, "type": type_, "actor": actor,
                 "clock": clock, "parents": parents, "data": data}
        if content is not None:
            event["content"] = content
        if self._batch is not None and actor["kind"] == "person":
            event["id"] = ref.compute_id(event)  # signed when the batch closes
            self._batch.append(event)
        else:
            event = self._sign(event, key, signature_options or {})
        self.events.append(event)
        self.by_id[event["id"]] = event
        return event

    @contextmanager
    def emit_batch(self, *, key: str | None = None, withhold: int = 0,
                   signature_options: dict | None = None) -> Iterator[list[dict]]:
        """Person events emitted inside the block are signed together by one assertion
        (webauthn-es256-batch) when it ends; ids do not depend on the signature, and
        parents chain as usual. The last `withhold` events are signed but not published:
        they leave the log, and the yielded list keeps them.
        """
        assert self._batch is None, "batches do not nest"
        self._batch = batch = []
        try:
            yield batch
        finally:
            self._batch = None
        persons = {e["actor"]["person"] for e in batch}
        assert len(persons) == 1, "a batch is signed by one person"
        key = key or self.presence_key_of[persons.pop()]
        signature = self.authenticators[key].batch_signature_for(
            sorted(e["id"] for e in batch), key, **(signature_options or {}))
        for event in batch:
            event["signature"] = dict(signature, batch=list(signature["batch"]))
        for event in batch[len(batch) - withhold:]:
            self.events.remove(event)
            del self.by_id[event["id"]]

    def _clock_node(self, actor: dict) -> str:
        if actor["kind"] == "system":
            return actor["node"]
        return "n_" + actor["person"].removeprefix("p_") + ("_web" if actor["kind"] == "person"
                                                              else "_mac")

    def _sign(self, event: dict, key: str | None, options: dict) -> dict:
        kind = event["actor"]["kind"]
        if kind == "person":
            key = key or self.presence_key_of[event["actor"]["person"]]
            out = dict(event)
            out["id"] = ref.compute_id(out)
            out["signature"] = self.authenticators[key].signature_for(out["id"], key, **options)
            return out
        if key is None:
            key = (self.node_key_of_person[event["actor"]["person"]] if kind == "agent"
                   else self.node_key_of_node[event["actor"]["node"]])
        return ref.sign_ed25519(event, self.node_keys[key], key)

    # -- common sequences ---------------------------------------------------

    def new_authenticator(self, person: str, key_id: str | None = None,
                          origin: str | None = None) -> str:
        """A passkey of `person` created at `origin` (the log's origin by default)."""
        key_id = key_id or f"k_{person.removeprefix('p_')}_passkey"
        self.authenticators[key_id] = SoftAuthenticator(key_id, origin or self.origin)
        self.presence_key_of.setdefault(person, key_id)
        return key_id

    def create_team(self, person: str = "p_luis", name: str = "Test team",
                    origins: list[str] | None = None, type_: str = "team.created",
                    **extra) -> dict:
        """The first event of the log: `team.created`, or with `type_` `organization.created`
        (the builder's team is then the organization id); `extra` adds data fields."""
        key_id = self.new_authenticator(person)
        return self.emit(type_, self.person(person), {
            "name": name,
            "webauthn_origins": origins or [self.origin],
            "initial_key": {"key": key_id,
                            "public_key": self.authenticators[key_id].public_key_b64url()},
            **extra,
        }, parents=[])

    def add_person(self, admin: str, person: str, name: str | None = None) -> dict:
        return self.emit("person.added", self.person(admin),
                         {"person": person, "name": name or person.removeprefix("p_").title()})

    def register_presence_key(self, signer: str, person: str, key_id: str | None = None,
                              origin: str | None = None, replicates: dict | None = None,
                              **kw) -> dict:
        key_id = self.new_authenticator(person, key_id, origin)
        data = {"key": key_id, "key_class": "presence", "person": person,
                "public_key": self.authenticators[key_id].public_key_b64url()}
        if replicates is not None:
            data["replicates"] = replicates
        return self.emit("key.registered", self.person(signer), data, **kw)

    def add_origin(self, admin: str, origin: str, **kw) -> dict:
        return self.emit("team.origin_added", self.person(admin), {"origin": origin}, **kw)

    def register_node_key(self, person: str, key_id: str, node: str | None = None,
                          signer: str | None = None, **extra) -> dict:
        self.node_keys[key_id] = node_private_key(key_id)
        data = {"key": key_id, "key_class": "node", "person": person,
                "public_key": node_public_b64url(key_id), **extra}
        if node is None:
            self.node_key_of_person.setdefault(person, key_id)
        else:
            data["node"] = node
            self.node_key_of_node.setdefault(node, key_id)
        return self.emit("key.registered", self.person(signer or person), data)

    def grant(self, admin: str, person: str, role: str, scope: str = "team",
              replicates: dict | None = None, **kw) -> dict:
        data = {"person": person, "role": role, "scope": scope}
        if replicates is not None:
            data["replicates"] = replicates
        return self.emit("role.granted", self.person(admin), data, **kw)

    def revoke(self, admin: str, person: str, role: str, scope: str = "team", **kw) -> dict:
        return self.emit("role.revoked", self.person(admin),
                         {"person": person, "role": role, "scope": scope}, **kw)

    def onboard(self, admin: str, person: str, roles: list[str], node_key: str | None = None,
                scope: str = "team") -> None:
        """person.added, a presence key, roles and optionally an agent node key."""
        self.add_person(admin, person)
        self.register_presence_key(admin, person)
        for role in roles:
            self.grant(admin, person, role, scope)
        if node_key is not None:
            self.register_node_key(person, node_key)
