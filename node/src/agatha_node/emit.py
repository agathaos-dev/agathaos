"""Emitter: builds and signs agent and system events with the node key.

Agents never decide (CLAUDE.md, invariant 5) and a node key never signs person
events (invariant 4). The emitter only signs actors of kind `agent` or `system`
and only types whose catalog entry allows that kind, so person-only types
(`decision.signed`, `decision.superseded`, `queue.confirmed`,
`dependency.confirmed`, `role.*`, `key.*`, ...) are refused whatever the caller
asks. Parents are the store's current heads; the clock follows spec section 8.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any

from agatha_core.catalog import CATALOG
from agatha_core.clock import next_clock
from agatha_core.crypto import sign_ed25519
from agatha_core.ids import FORMAT
from agatha_core.store import AppendResult, LogStore
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from agatha_node.redact import redact_value

NODE_KINDS = ("agent", "system")


class EmitRefused(Exception):
    """The node may not sign this event (person actor or person-only type)."""


def wall_ms() -> int:
    return time.time_ns() // 1_000_000


def allowed_types(kind: str) -> frozenset[str]:
    """Types the node may sign for an actor kind: none for `person`."""
    if kind not in NODE_KINDS:
        return frozenset()
    return frozenset(name for name, t in CATALOG.types.items() if kind in t.actors)


def check_draft(type_: str, actor: Mapping[str, Any]) -> None:
    """Raise EmitRefused unless the node may sign an event of this type and actor."""
    kind = actor.get("kind")
    if kind not in NODE_KINDS:
        raise EmitRefused(f"a node key never signs {kind!r} events")
    if type_ not in CATALOG.types:
        raise EmitRefused(f"unknown event type {type_!r}")
    if type_ not in allowed_types(str(kind)):
        raise EmitRefused(f"{type_} cannot be emitted by an {kind} actor")


class Emitter:
    """Signs agent/system events for one team with one node key and stores them."""

    def __init__(
        self,
        store: LogStore,
        team: str,
        node: str,
        key_id: str,
        private_key: Ed25519PrivateKey,
        person: str,
        now_ms: Callable[[], int] = wall_ms,
    ) -> None:
        self.store = store
        self.team = team
        self.node = node
        self.key_id = key_id
        self._key = private_key
        self.person = person
        self._now_ms = now_ms

    def agent_actor(self, tool: str, role: str | None = None) -> dict[str, Any]:
        actor = {"kind": "agent", "person": self.person, "tool": tool}
        if role is not None:
            actor["role"] = role
        return actor

    def system_actor(self, source: str) -> dict[str, Any]:
        return {"kind": "system", "node": self.node, "source": source}

    def build(
        self,
        type_: str,
        actor: Mapping[str, Any],
        data: Mapping[str, Any],
        content: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """A signed event on top of the store's heads. Raises EmitRefused."""
        check_draft(type_, actor)
        if type_ == "decision.proposed" and "returns_to" in data:
            # A return is a person's decision, signed with a passkey (decision record 0196).
            raise EmitRefused("a return to a decision is proposed by a person, never by a node key")
        if actor["kind"] == "agent" and actor.get("person") != self.person:
            raise EmitRefused("agent events are signed only for this node's person")
        if actor["kind"] == "system" and actor.get("node") != self.node:
            raise EmitRefused("system events are signed only for this node")
        parents = self.store.heads()
        clocks = []
        for parent in parents:
            stored = self.store.get(parent)
            assert stored is not None and stored.event is not None
            clocks.append(stored.event["clock"])
        event: dict[str, Any] = {
            "format": FORMAT,
            "team": self.team,
            "type": type_,
            "actor": dict(actor),
            "clock": dict(next_clock(self._now_ms(), clocks, self.node)),
            "parents": parents,
            # Agent content is redacted again here, whatever path it came by.
            "data": redact_value(dict(data)) if actor["kind"] == "agent" else dict(data),
        }
        if content is not None:
            event["content"] = dict(content)
        return sign_ed25519(event, self._key, self.key_id)

    def emit(
        self,
        type_: str,
        actor: Mapping[str, Any],
        data: Mapping[str, Any],
        content: Mapping[str, Any] | None = None,
    ) -> tuple[dict[str, Any], AppendResult]:
        """Build, sign and store an event; return it with the store's verdict."""
        event = self.build(type_, actor, data, content)
        return event, self.store.append(event)
