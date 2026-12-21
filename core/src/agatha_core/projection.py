"""State projection: project state from the valid events of a team log.

Deterministic: the result depends only on the set of events (no clock,
randomness, network or environment). Events are processed in canonical order.
Each event is checked for authority against its causal history (events reachable
through `parents`): key registered and not revoked, role held, references to
entities of the right type. Events that fail are listed in
`invalid_by_authority` and change nothing. Conflicts are derived, never stored.
The inbox (open items, who sees them, in order) is derived here too, so every
reader shows the same items to the same people, and so are the actions a person
may take on a decision (`decision_actions`) or to resolve a conflict
(`conflict_actions`), the chain of decisions linked by supersessions
(`decision_chain`) and the decisions that may replace one
(`replacement_candidates`), read from the State. Rule versions in force and gate
disputes are projected here; evidence rules are evaluated on the State by
`agatha_core.rules`.

Semantics: spec/SPEC.md sections 8 (rules, gate evaluations) and 9 (authority) and
appendix A (projection conventions); docs/specs/01-core.md ("Projection"); for the
inbox, docs/spec-questions/0007-inbox-items.md.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from itertools import groupby
from typing import Any

from pydantic import ValidationError

from agatha_core.canonical import canonical_json
from agatha_core.catalog import CATALOG
from agatha_core.crypto import (
    WEBAUTHN_SCHEMES,
    assertion_origin,
    assertion_rp_id,
    assertion_rp_id_hash,
    ed25519_public_key,
    p256_public_key,
    verify_ed25519,
    verify_webauthn_es256,
)
from agatha_core.encoding import b64url_decode
from agatha_core.models import InitiativeCreated, listed_proposals
from agatha_core.order import order
from agatha_core.queues import queue_orders
from agatha_core.validate import GENESIS, in_invitation, invitation_problem

TEAM = "team"
ORGANIZATION = "organization"
# Access events a project log copies from its organization log (spec section 6).
REPLICATED = ("person.added", "key.registered", "key.revoked", "role.granted", "role.revoked")
DONE_STATES = ("done", "deployed")
# Bumped whenever the State document changes shape or meaning, so stored projections
# are rebuilt. 2: spec resolutions of 2026-10-22 (closed PRs, `sessions`, commit evidence).
# 3: `decisions.<id>.supersedes` (the decision view's supersession chain, decision 0058).
# 4: `signals.<id>.raised_by` and the `resolution` of conflict items (decision 0062).
# 5: supersession by a new decision: `pending_by`, `replaces`, `superseded_by` names the
#    replacing decision (spec question 0011, decision 0064).
# 6: rule versions in force (decision rules too), `prs`, evidence `anchors` and analysis
#    fields, gate disputes resolved by a trusted evaluation with `target` and `signals`,
#    rule violations in the scope of their rules (decisions 0069 to 0073).
# 7: rules on alternatives, rules of decisions conflicted between signatures, retired
#    rules (`retired_by`), gates' `enforces` along supersessions, replaced gates
#    (`replaces`, `replaced_by`) (decisions 0097 and 0098).
# 8: disputes on gate, target, commit, `base`, `rule_versions` and `evidence`, between
#    evaluations that disagree on result or violations; only evaluators' evaluations set
#    a gate's results; reopened only by a disagreeing evaluation; in the scope of the
#    gate's rules; settled dispute signals leave the inbox (decisions 0100 and 0101).
# 9: evidence `repo`, `workflow` and `new_counts`, a PR's `commits` (decisions 0103 to
#    0105).
# 10: person events signed in batches (`webauthn-es256-batch`); the document keeps its
#    shape (decision 0106).
# 11: task briefs and updates, task -> decision links: `tasks.<id>.{implements,brief,
#    tracker}` (the task's `content` gives way to `brief`), task proposals' `implements`,
#    `content` and `tracker`, `initiatives.<id>.brief`, decisions' `implemented_by` and
#    `implementation` (decision 0107).
# 12: queues and dismissals: `queue_orders` (algorithm `queue/1`), queue proposals'
#    `basis`, `state`, `confirmed_by`, `dismissed_by` and `replaced_by`, `dismissed`
#    task proposals and dependencies, `person` on queue proposal items (decision 0116).
# 13: `team.origin_added` extends `team.webauthn_origins`; a person event signed at an
#    origin not added in its causal history is invalid (`origin_unregistered`).
# 14: organizations and projects: `organization` (an organization log), `projects`,
#    `replicas`, `team.{organization,project_event,repos}`, scope `organization`
#    (phase 9, decisions 4596f872 and 6d7ffa98).
# 15: `team.rp_id_added` sets `team.webauthn_rp_ids`; a person event whose rpIdHash is
#    not its origin's host needs one of them in its causal history (`rp_id_unregistered`;
#    decision fe6874c9, decision record 0159).
# 16: invitation batches (`person.added` with that person's `role.granted` under one
#    assertion) count whole: `batch_incomplete`, `batch_shape` (decision e8b629c5).
# 17: returns to a decision: `decisions.<id>.returns_to` and `reverted_by` (decision
#    fc58f2d8, decision record 0196).
# 18: lists of proposals: a `dependency.confirmed` or `proposal.dismissed` with
#    `proposals` acts on all of them or none; open dependency proposals of one
#    initiative and proposer fold into one `dependency_proposals` inbox item (decision
#    e0e7a851).
PROJECTION_VERSION = 18
PR_KINDS = ("pr_opened", "pr_merged", "pr_closed")
ANALYSIS_FIELDS = ("source", "counts", "new", "new_counts")


class AuthorityError(Exception):
    """An event fails the authority check; `reason` is a stable code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class State:
    """Projected state as a JSON-compatible document."""

    doc: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = json.loads(self.to_json())
        return result

    def to_json(self) -> str:
        """Canonical JSON: byte-identical for the same event set."""
        return canonical_json(self.doc)


@dataclass
class _Key:
    person: str
    key_class: str
    node: str | None
    public_key: bytes
    registered_at: int


@dataclass
class _Decision:
    doc: dict[str, Any]
    transitions: list[int] = field(default_factory=list)


def project(events: Iterable[Mapping[str, Any]], until: str | None = None) -> State:
    """Project the state of a team log.

    `events` are the log's valid events, in any order. With `until`, only events
    up to and including that id in canonical order are used (time travel).
    """
    by_id = {e["id"]: dict(e) for e in events}
    ids = order(by_id.values())
    if until is not None:
        if until not in by_id:
            raise ValueError(f"unknown event {until}")
        ids = ids[: ids.index(until) + 1]
    return _Projector([by_id[i] for i in ids]).run()


class _Projector:
    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events
        self.pos = {e["id"]: n for n, e in enumerate(events)}
        self.anc: list[int] = []
        self.invalid: list[dict[str, str]] = []
        # team and access; an organization log has scope `organization` where a team log
        # has `team` (spec section 9, "Logs")
        self.team: dict[str, Any] | None = None
        self.team_pos = -1
        self.log_kind = TEAM
        self.projects: dict[str, dict[str, Any]] = {}
        self.project_pos: dict[str, int] = {}
        self.replicas: dict[str, dict[str, Any]] = {}
        self.origin_positions: dict[str, list[int]] = defaultdict(list)  # origin -> adders
        self.rp_id_positions: dict[str, list[int]] = defaultdict(list)  # RP ID -> adders
        self.persons: dict[str, dict[str, Any]] = {}
        self.person_pos: dict[str, int] = {}
        self.keys: dict[str, _Key] = {}
        self.key_docs: dict[str, dict[str, Any]] = {}
        self.key_revocations: dict[str, list[int]] = defaultdict(list)
        self.registrations_seen: dict[str, int] = defaultdict(int)
        self.grants: dict[tuple[str, str, str], list[int]] = defaultdict(list)
        self.revokes: dict[tuple[str, str, str], list[int]] = defaultdict(list)
        self.role_uses: list[tuple[str, str, str, int]] = []
        self.pending_uses: list[tuple[str, str, str, int]] = []
        self.roles: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
        # entities: id -> kind, and per kind documents
        self.kind: dict[str, str] = {}
        self.initiatives: dict[str, dict[str, Any]] = {}
        self.tasks: dict[str, dict[str, Any]] = {}
        self.task_proposals: dict[str, dict[str, Any]] = {}
        # the proposal each task accepted, and the event that carries each brief
        self.accepted: dict[str, str] = {}
        self.briefs: dict[str, str] = {}
        self.dependencies: dict[str, dict[str, Any]] = {}
        self.queue_proposals: dict[str, dict[str, Any]] = {}
        self.confirmations: dict[str, list[int]] = defaultdict(list)
        # each person's queue proposals not replaced yet, oldest first
        self.unreplaced_queues: dict[str, list[str]] = defaultdict(list)
        self.sessions: dict[str, dict[str, Any]] = {}
        self.deliveries: list[tuple[int, dict[str, Any]]] = []
        self.evidence: dict[str, dict[str, Any]] = {}
        self.evidence_commits: dict[str, list[tuple[str, str]]] = {}
        self.decisions: dict[str, _Decision] = {}
        self.signals: dict[str, dict[str, Any]] = {}
        self.rules: dict[str, dict[str, Any]] = {}
        self.retirements: dict[str, list[int]] = {}
        self.gates: dict[str, dict[str, Any]] = {}
        self.evaluations: list[tuple[int, dict[str, Any]]] = []
        self.outcomes: dict[int, str] = {}  # an evaluation's outcome, serialized once
        self.trace_levels: dict[str, int] = {}
        self.suppressed: set[str] = set()
        self.content: dict[str, dict[str, Any]] = {}
        # conflicts with the scope whose admins and deciders see them, and their events
        self.conflict_scopes: list[tuple[dict[str, Any], str, list[int]]] = []
        # PRs closed without merge, evidence on each counted PR's commits and each task's
        # evidence, from _task_docs, for the inbox's rule violations
        self.closed_prs: set[tuple[str, int]] = set()
        self.pr_evidence: dict[tuple[str, int], set[str]] = {}
        self.pr_docs: dict[str, dict[str, Any]] = {}
        self.task_evidence: dict[str, list[str]] = {}
        # Each return's merge commits to revert, (repo, sha) of its `commit` anchors
        self.return_commits: dict[str, set[tuple[str, str]]] = {}
        for event in events:
            for key_id in _declared_key_ids(event):
                self.registrations_seen[key_id] += 1

    # -- causal history ------------------------------------------------------

    def is_anc(self, a: int, e: int) -> bool:
        # An ancestor comes first in canonical order.
        return a < e and bool((self.anc[e] >> a) & 1)

    def concurrent(self, a: int, b: int) -> bool:
        return a != b and not self.is_anc(a, b) and not self.is_anc(b, a)

    def ref(self, entity_id: Any, kind: str, at: int) -> str:
        """An entity of `kind` created in the causal history of event `at`."""
        if not isinstance(entity_id, str) or self.kind.get(entity_id) != kind:
            raise AuthorityError("reference_unknown")
        if not self.is_anc(self.pos[entity_id], at):
            raise AuthorityError("reference_unknown")
        return entity_id

    def last_in_history(self, positions: Iterable[int], at: int) -> int | None:
        found = [p for p in positions if self.is_anc(p, at)]
        return max(found) if found else None

    def latest_in_history(self, positions: Iterable[int], at: int) -> list[int]:
        """Positions in `at`'s causal history that none of the others has in its own."""
        found = [p for p in positions if self.is_anc(p, at)]
        return [p for p in found if not any(self.is_anc(p, q) for q in found)]

    # -- run -----------------------------------------------------------------

    def run(self) -> State:
        handlers = self._handlers()
        for n, event in enumerate(self.events):
            mask = 0
            for parent in event["parents"]:
                p = self.pos.get(parent)
                if p is not None:
                    mask |= self.anc[p] | (1 << p)
            self.anc.append(mask)
            self.pending_uses = []
            try:
                self._check_team(n, event)
                self._check_key(n, event)
                self._check_origin(n, event)
                self._check_invitation(event)
                handlers[event["type"]](n, event)
            except AuthorityError as exc:
                self.invalid.append({"event": event["id"], "reason": exc.reason})
                continue
            if event["type"] in REPLICATED and "replicates" in event["data"]:
                self.replicas[event["id"]] = {"type": event["type"], **event["data"]["replicates"]}
            self.role_uses += self.pending_uses
            if "content" in event:
                self.content[event["id"]] = event["content"]
        return State(self._document())

    def _check_team(self, n: int, event: dict[str, Any]) -> None:
        if event["type"] in GENESIS:
            if self.team is not None or event["parents"]:
                raise AuthorityError("team_exists")
            return
        if self.team is None or not self.is_anc(self.team_pos, n):
            raise AuthorityError("no_team")
        if event["team"] != self.team["id"]:
            raise AuthorityError("wrong_team")
        # Each type belongs to team logs, organization logs or both; replicas only to team
        # logs (spec section 9, "Logs").
        if self.log_kind not in CATALOG.types[event["type"]].logs or (
            self.log_kind == ORGANIZATION and "replicates" in event["data"]
        ):
            raise AuthorityError("wrong_log")

    @property
    def log_scope(self) -> str:
        """The scope that covers the whole log: `team`, or `organization`."""
        return self.log_kind

    def _check_key(self, n: int, event: dict[str, Any]) -> None:
        signature = event["signature"]
        key_id = signature["key"]
        if event["type"] in GENESIS:
            initial = event["data"]["initial_key"]
            if initial["key"] != key_id:
                raise AuthorityError("key_unregistered")
            return
        key = self.keys.get(key_id)
        if key is None or not self.is_anc(key.registered_at, n):
            raise AuthorityError("key_unregistered")
        if self.last_in_history(self.key_revocations[key_id], n) is not None:
            raise AuthorityError("key_revoked")
        actor = event["actor"]
        if actor["kind"] == "system":
            owned = key.node is not None and key.node == actor["node"]
        else:
            owned = key.person == actor["person"]
        if not owned:
            raise AuthorityError("key_not_owned")
        if self.registrations_seen[key_id] > 1 and not self._signature_matches(event, key):
            # Another registration of the same key id verified the signature on receipt.
            raise AuthorityError("bad_signature")

    def origins_at(self, n: int) -> list[str]:
        """The team's WebAuthn origins in event `n`'s causal history (spec section 9)."""
        return [
            origin
            for origin, adders in self.origin_positions.items()
            if any(self.is_anc(p, n) for p in adders)
        ]

    def rp_ids_at(self, n: int) -> list[str]:
        """The team's RP IDs in event `n`'s causal history (spec section 9)."""
        return [
            rp_id
            for rp_id, adders in self.rp_id_positions.items()
            if any(self.is_anc(p, n) for p in adders)
        ]

    def _check_origin(self, n: int, event: dict[str, Any]) -> None:
        # The store's check counts every structurally valid addition; only additions
        # valid by authority count here.
        if event["type"] in GENESIS or event["signature"]["scheme"] not in WEBAUTHN_SCHEMES:
            return
        origin = assertion_origin(event["signature"])
        if origin not in self.origins_at(n):
            raise AuthorityError("origin_unregistered")
        rp_id_hash = assertion_rp_id_hash(event["signature"])
        if rp_id_hash is None or not _names_rp_id(rp_id_hash, origin, tuple(self.rp_ids_at(n))):
            raise AuthorityError("rp_id_unregistered")

    def _check_invitation(self, event: dict[str, Any]) -> None:
        """An invitation batch counts whole (spec section 3): each of its events only once
        every event of its batch is in the log (`batch_incomplete`), and together they are
        one `person.added` and that person's `role.granted` events signed with one
        assertion (`batch_shape`)."""
        signature = event["signature"]
        if signature["scheme"] != "webauthn-es256-batch" or not in_invitation(event):
            return
        positions = [self.pos.get(i) for i in signature["batch"]]
        if any(p is None for p in positions):
            raise AuthorityError("batch_incomplete")
        mates = [self.events[p] for p in positions if p is not None]
        if any(m["signature"] != signature for m in mates) or invitation_problem(mates):
            raise AuthorityError("batch_shape")

    def _signature_matches(self, event: dict[str, Any], key: _Key) -> bool:
        scheme = event["signature"]["scheme"]
        if scheme == "ed25519" and key.key_class == "node":
            return verify_ed25519(event, ed25519_public_key(key.public_key))
        if scheme in WEBAUTHN_SCHEMES and key.key_class == "presence":
            n = self.pos[event["id"]]
            failure = verify_webauthn_es256(
                event, p256_public_key(key.public_key), self.origins_at(n), self.rp_ids_at(n)
            )
            return failure is None
        return False

    # -- roles ---------------------------------------------------------------

    def holds(self, person: str, role: str, scope: str, at: int) -> bool:
        """Role granted in the event's causal history and not revoked after the grant."""
        revoked = 0
        for v in self.revokes[(person, role, scope)]:
            if self.is_anc(v, at):
                revoked |= 1 << v
        for g in self.grants[(person, role, scope)]:
            if self.is_anc(g, at) and revoked & ~self.anc[g] == 0:
                return True
        return False

    def authorize(
        self,
        n: int,
        event: dict[str, Any],
        scope: str,
        relational: Mapping[str, bool] | None = None,
        roles: tuple[str, ...] | None = None,
    ) -> None:
        """Signer holds one of the type's roles (or of `roles`) in a scope covering `scope`."""
        required = CATALOG.types[event["type"]].roles if roles is None else roles
        if not required:
            return
        relational = relational or {}
        actor = event["actor"]
        if actor["kind"] != "person":
            raise AuthorityError("role_missing")
        person = actor["person"]
        for role in required:
            if role in ("owner", "queue_owner"):
                if relational.get(role):
                    return
                continue
            log = self.log_scope
            for covering in (log, scope) if scope != log else (log,):
                if self.holds(person, role, covering, n):
                    self.pending_uses.append((person, role, covering, n))
                    return
        raise AuthorityError("role_missing")

    def scope_of(self, scope: str, n: int) -> str:
        """A role or decision scope: the log's (`team`, or `organization` in an
        organization log) or an initiative in the causal history."""
        return scope if scope == self.log_scope else self.ref(scope, "initiative", n)

    # -- handlers ------------------------------------------------------------

    def _handlers(self) -> dict[str, Callable[[int, dict[str, Any]], None]]:
        return {name: getattr(self, "_on_" + name.replace(".", "_")) for name in CATALOG.types}

    def _create(self, event: dict[str, Any], kind: str) -> str:
        self.kind[event["id"]] = kind
        return str(event["id"])

    def _on_team_created(self, n: int, event: dict[str, Any]) -> None:
        self._create_log(n, event)
        assert self.team is not None
        self.team["repos"] = []
        for name in ("organization", "project_event"):
            if name in event["data"]:
                self.team[name] = event["data"][name]

    def _on_organization_created(self, n: int, event: dict[str, Any]) -> None:
        self.log_kind = ORGANIZATION
        self._create_log(n, event)

    def _create_log(self, n: int, event: dict[str, Any]) -> None:
        data, person = event["data"], event["actor"]["person"]
        self.team = {
            "id": event["team"],
            "name": data["name"],
            "created_by": person,
            "event": event["id"],
            "webauthn_origins": list(data["webauthn_origins"]),
        }
        self.team_pos = n
        for origin in data["webauthn_origins"]:
            self.origin_positions[origin].append(n)
        self.persons[person] = {"name": person, "added_by": event["id"]}
        self.person_pos[person] = n
        initial = data["initial_key"]
        self._register_key(
            n, event, initial["key"], person, "presence", None, initial["public_key"]
        )
        # The creator holds admin for the log (docs/spec-questions/0004).
        self.grants[(person, "admin", self.log_scope)].append(n)
        self.roles[person][self.log_scope].add("admin")

    def _on_team_origin_added(self, n: int, event: dict[str, Any]) -> None:
        self.authorize(n, event, self.log_scope)
        origin = event["data"]["origin"]
        if origin in self.origins_at(n):
            raise AuthorityError("origin_exists")
        assert self.team is not None
        self.origin_positions[origin].append(n)
        if origin not in self.team["webauthn_origins"]:
            self.team["webauthn_origins"].append(origin)

    def _on_team_rp_id_added(self, n: int, event: dict[str, Any]) -> None:
        self.authorize(n, event, self.log_scope)
        rp_id = event["data"]["rp_id"]
        if rp_id in self.rp_ids_at(n):
            raise AuthorityError("rp_id_exists")
        assert self.team is not None
        self.rp_id_positions[rp_id].append(n)
        rp_ids = self.team.setdefault("webauthn_rp_ids", [])
        if rp_id not in rp_ids:
            rp_ids.append(rp_id)

    def _known_person(self, person: str, n: int) -> None:
        if person not in self.person_pos or not self.is_anc(self.person_pos[person], n):
            raise AuthorityError("reference_unknown")

    def _on_person_added(self, n: int, event: dict[str, Any]) -> None:
        data = event["data"]
        self.authorize(n, event, self.log_scope)
        if data["person"] in self.persons:
            raise AuthorityError("person_exists")
        self.persons[data["person"]] = {"name": data["name"], "added_by": event["id"]}
        self.person_pos[data["person"]] = n

    def _register_key(
        self,
        n: int,
        event: dict[str, Any],
        key_id: str,
        person: str,
        key_class: str,
        node: str | None,
        public_key: str,
    ) -> None:
        self.keys[key_id] = _Key(person, key_class, node, b64url_decode(public_key), n)
        doc: dict[str, Any] = {
            "person": person,
            "key_class": key_class,
            "registered_by": event["id"],
        }
        if node is not None:
            doc["node"] = node
        self.key_docs[key_id] = doc

    def _on_key_registered(self, n: int, event: dict[str, Any]) -> None:
        data, signer = event["data"], event["actor"]["person"]
        owner = signer == data["person"]
        self.authorize(n, event, self.log_scope, {"owner": owner})
        if data["key_class"] == "node" and not owner:
            # A node key is registered by its own person's presence key (spec section 4).
            raise AuthorityError("role_missing")
        self._known_person(data["person"], n)
        if data["key"] in self.keys:
            raise AuthorityError("key_exists")
        self._register_key(
            n,
            event,
            data["key"],
            data["person"],
            data["key_class"],
            data.get("node"),
            data["public_key"],
        )

    def _on_key_revoked(self, n: int, event: dict[str, Any]) -> None:
        key_id = event["data"]["key"]
        key = self.keys.get(key_id)
        if key is None or not self.is_anc(key.registered_at, n):
            raise AuthorityError("reference_unknown")
        self.authorize(n, event, self.log_scope, {"owner": key.person == event["actor"]["person"]})
        if self.last_in_history(self.key_revocations[key_id], n) is not None:
            raise AuthorityError("already_revoked")
        self.key_revocations[key_id].append(n)
        self.key_docs[key_id].setdefault("revoked_by", event["id"])

    def _role_change(self, n: int, event: dict[str, Any]) -> tuple[str, str, str]:
        data = event["data"]
        scope = self.scope_of(data["scope"], n)
        self.authorize(n, event, scope)
        self._known_person(data["person"], n)
        return data["person"], data["role"], scope

    def _on_role_granted(self, n: int, event: dict[str, Any]) -> None:
        person, role, scope = self._role_change(n, event)
        self.grants[(person, role, scope)].append(n)
        self.roles[person][scope].add(role)

    def _on_role_revoked(self, n: int, event: dict[str, Any]) -> None:
        person, role, scope = self._role_change(n, event)
        self.revokes[(person, role, scope)].append(n)
        self.roles[person][scope].discard(role)

    # -- organizations and projects (spec section 9, "Organizations and projects") ------

    def _on_team_organization_set(self, n: int, event: dict[str, Any]) -> None:
        self.authorize(n, event, TEAM)
        assert self.team is not None
        if "organization" in self.team:
            raise AuthorityError("organization_exists")
        self.team["organization"] = event["data"]["organization"]
        self.team["project_event"] = event["data"]["project_event"]

    def _on_repo_linked(self, n: int, event: dict[str, Any]) -> None:
        self.authorize(n, event, TEAM)
        assert self.team is not None
        repo = event["data"]["repo"]
        if repo in self.team["repos"]:
            raise AuthorityError("repo_exists")
        self.team["repos"] = sorted([*self.team["repos"], repo])

    def _on_repo_unlinked(self, n: int, event: dict[str, Any]) -> None:
        self.authorize(n, event, TEAM)
        assert self.team is not None
        repo = event["data"]["repo"]
        if repo not in self.team["repos"]:
            raise AuthorityError("invalid_transition")
        self.team["repos"] = [r for r in self.team["repos"] if r != repo]

    def _repo_holder(self, repo: str) -> str | None:
        """The active project that holds a repo, in canonical order."""
        for project_id, doc in self.projects.items():
            if doc["state"] == "active" and repo in doc["repos"]:
                return project_id
        return None

    def _on_project_created(self, n: int, event: dict[str, Any]) -> None:
        data = event["data"]
        self.authorize(n, event, ORGANIZATION)
        if data["project"] in self.projects:
            raise AuthorityError("project_exists")
        if any(self._repo_holder(repo) is not None for repo in data["repos"]):
            raise AuthorityError("repo_exists")
        self.projects[data["project"]] = {
            "event": event["id"],
            "name": data["name"],
            "repos": list(data["repos"]),
            "log": data["log"],
            "state": "active",
        }
        self.project_pos[data["project"]] = n

    def _active_project(self, n: int, event: dict[str, Any]) -> dict[str, Any]:
        """The project an event names: created in its causal history, not archived."""
        self.authorize(n, event, ORGANIZATION)
        project_id = event["data"]["project"]
        if project_id not in self.projects or not self.is_anc(self.project_pos[project_id], n):
            raise AuthorityError("reference_unknown")
        project = self.projects[project_id]
        if project["state"] != "active":
            raise AuthorityError("invalid_transition")
        return project

    def _on_project_repo_added(self, n: int, event: dict[str, Any]) -> None:
        project = self._active_project(n, event)
        repo = event["data"]["repo"]
        if self._repo_holder(repo) is not None:
            raise AuthorityError("repo_exists")
        project["repos"] = sorted([*project["repos"], repo])

    def _on_project_repo_removed(self, n: int, event: dict[str, Any]) -> None:
        project = self._active_project(n, event)
        repo = event["data"]["repo"]
        if repo not in project["repos"] or project["repos"] == [repo]:
            # A project keeps at least one repo.
            raise AuthorityError("invalid_transition")
        project["repos"] = [r for r in project["repos"] if r != repo]

    def _on_project_archived(self, n: int, event: dict[str, Any]) -> None:
        project = self._active_project(n, event)
        project.update(state="archived", archived_by=event["id"])

    def _on_initiative_created(self, n: int, event: dict[str, Any]) -> None:
        self.authorize(n, event, TEAM)
        data = event["data"]
        self.initiatives[self._create(event, "initiative")] = {
            "title": data["title"],
            "repos": list(data["repos"]),
            "priority": data["priority"],
            "tasks": [],
        }

    def _open_initiative(self, initiative_id: Any, n: int) -> str:
        initiative = self.ref(initiative_id, "initiative", n)
        cancelled = self.initiatives[initiative].get("cancelled_at")
        if cancelled is not None and self.is_anc(cancelled, n):
            raise AuthorityError("initiative_cancelled")
        return initiative

    def _on_initiative_updated(self, n: int, event: dict[str, Any]) -> None:
        initiative = self._open_initiative(event["data"]["initiative"], n)
        self.authorize(n, event, initiative)
        changes = event["data"]["changes"]
        doc = self.initiatives[initiative]
        fields = {"title", "repos", "priority"}
        merged = {k: doc[k] for k in fields} | dict(changes)
        try:
            if not set(changes) <= fields:
                raise ValueError("unknown field")
            InitiativeCreated.model_validate(merged)
        except (ValueError, ValidationError) as exc:
            raise AuthorityError("invalid_changes") from exc
        doc.update({k: (list(v) if isinstance(v, list) else v) for k, v in changes.items()})
        if "content" in event:
            self.briefs[initiative] = event["id"]

    def _on_initiative_cancelled(self, n: int, event: dict[str, Any]) -> None:
        initiative = self._open_initiative(event["data"]["initiative"], n)
        self.authorize(n, event, initiative)
        self.initiatives[initiative]["cancelled_at"] = n
        self.initiatives[initiative]["cancelled_by"] = event["id"]

    def _implements(self, data: Mapping[str, Any], n: int) -> list[str] | None:
        """The decisions `implements` names, each a `decision.proposed` in `n`'s causal
        history, whatever its scope; None when absent (spec section 9, "Tasks")."""
        if "implements" not in data:
            return None
        return [self.ref(d, "decision", n) for d in data["implements"]]

    def _on_task_created(self, n: int, event: dict[str, Any]) -> None:
        """A task, with the `implements`, tracker anchors and brief of the proposal it
        accepts unless it carries its own (spec appendix A, "Tasks")."""
        data = event["data"]
        initiative = self._open_initiative(data["initiative"], n)
        self.authorize(n, event, initiative)
        proposal = data.get("proposal")
        if proposal is not None:
            proposal = self.ref(proposal, "task_proposal", n)
        implements = self._implements(data, n)
        task_id = self._create(event, "task")
        accepted = self.task_proposals[proposal] if proposal is not None else {}
        if implements is None:
            implements = list(accepted.get("implements", ()))
        self.tasks[task_id] = {
            "initiative": initiative,
            "title": data["title"],
            "implements": implements,
            "tracker": list(accepted.get("tracker", ())),
            "sessions": [],
            "evidence": [],
        }
        self.initiatives[initiative]["tasks"].append(task_id)
        if "content" in event:
            self.briefs[task_id] = task_id
        elif proposal in self.content:
            self.briefs[task_id] = proposal
        if proposal is not None:
            self.accepted[task_id] = proposal
            self.task_proposals[proposal].setdefault("task", task_id)
            self.task_proposals[proposal]["state"] = "accepted"

    def _on_task_proposed(self, n: int, event: dict[str, Any]) -> None:
        """An agent's proposal, or a connector's (`system`) naming its tracker item."""
        data = event["data"]
        initiative = self._open_initiative(data["initiative"], n)
        actor = event["actor"]
        tracker = tracker_anchors(data)
        if actor["kind"] == "system":
            if not tracker:
                raise AuthorityError("not_tracked")
            proposed_by = {"node": actor["node"], "source": actor["source"]}
        else:
            proposed_by = {"person": actor["person"], "tool": actor["tool"]}
        implements = self._implements(data, n) or []
        self.task_proposals[self._create(event, "task_proposal")] = {
            "initiative": initiative,
            "title": data["title"],
            "proposed_by": proposed_by,
            "state": "proposed",
            "implements": implements,
            "tracker": tracker,
        }

    def _on_task_updated(self, n: int, event: dict[str, Any]) -> None:
        """A task's title, `implements` or brief; the latest in canonical order holds, and
        concurrent updates are not conflicts. A person needs `dev` or `decider` covering
        the task's initiative; a connector updates only a task it proposed, and never
        its `implements` (spec section 9, "Tasks")."""
        data = event["data"]
        task_id = self.ref(data["task"], "task", n)
        task = self.tasks[task_id]
        changes = data["changes"]
        if event["actor"]["kind"] == "person":
            self.authorize(n, event, task["initiative"])
        else:
            proposal = self.accepted.get(task_id)
            tracked = self.task_proposals[proposal]["tracker"] if proposal is not None else []
            items = {tracker_item(a) for a in tracker_anchors(data)}
            if not items & {tracker_item(a) for a in tracked}:
                raise AuthorityError("not_tracked")
            if "implements" in changes:
                raise AuthorityError("role_missing")
        implements = self._implements(changes, n)
        if implements is not None:
            task["implements"] = implements
        if "title" in changes:
            task["title"] = changes["title"]
        if "content" in event:
            self.briefs[task_id] = event["id"]

    def _on_task_cancelled(self, n: int, event: dict[str, Any]) -> None:
        task = self.ref(event["data"]["task"], "task", n)
        doc = self.tasks[task]
        self.authorize(n, event, doc["initiative"])
        cancelled = doc.get("cancelled_at")
        if cancelled is not None and self.is_anc(cancelled, n):
            raise AuthorityError("already_cancelled")
        doc.setdefault("cancelled_at", n)
        doc.setdefault("cancelled_by", event["id"])

    def _on_dependency_proposed(self, n: int, event: dict[str, Any]) -> None:
        data = event["data"]
        source = self.ref(data["from"], "task", n)
        target = self.ref(data["to"], "task", n)
        if source == target:
            raise AuthorityError("invalid_dependency")
        self.dependencies[self._create(event, "dependency")] = {
            "from": source,
            "to": target,
            "origin": data["origin"],
            "state": "proposed",
        }

    def _dependency(self, proposal: Any, n: int, event: dict[str, Any]) -> dict[str, Any]:
        dependency = self.dependencies[self.ref(proposal, "dependency", n)]
        self.authorize(n, event, self.tasks[dependency["from"]]["initiative"])
        return dependency

    def _on_dependency_confirmed(self, n: int, event: dict[str, Any]) -> None:
        """Confirms a proposed dependency, or a dismissed one: a confirmation wins over a
        dismissal (spec section 9, "Dismissals"). A list confirms all of its dependencies
        or none: each is checked, in the order listed, before any changes (spec section 6,
        "Lists of proposals")."""
        confirmed = []
        for proposal in listed_proposals(event["data"]):
            dependency = self._dependency(proposal, n, event)
            if dependency["state"] not in ("proposed", "dismissed"):
                raise AuthorityError("invalid_transition")
            confirmed.append(dependency)
        for dependency in confirmed:
            dependency.update(state="confirmed", confirmed_by=event["id"])

    def _on_dependency_withdrawn(self, n: int, event: dict[str, Any]) -> None:
        dependency = self._dependency(event["data"]["dependency"], n, event)
        if dependency["state"] != "confirmed":
            raise AuthorityError("invalid_transition")
        dependency.update(state="withdrawn", withdrawn_by=event["id"])

    def _on_queue_proposed(self, n: int, event: dict[str, Any]) -> None:
        """A node's proposal of a person's queue; `basis.events` in its causal history.
        It replaces the earlier proposals of that person it has in its history (spec
        section 9, "Queues"; appendix A)."""
        data = event["data"]
        self._known_person(data["person"], n)
        tasks = [self.ref(t, "task", n) for t in data["tasks"]]
        basis = data["basis"]
        # A basis stored before its form was checked on receipt names no known event.
        seen = basis.get("events") if isinstance(basis, Mapping) else None
        if not isinstance(seen, list):
            raise AuthorityError("reference_unknown")
        for event_id in seen:
            if event_id not in self.pos or not self.is_anc(self.pos[event_id], n):
                raise AuthorityError("reference_unknown")
        proposal_id = self._create(event, "queue_proposal")
        open_ = self.unreplaced_queues[data["person"]]
        for earlier_id in open_:
            if self.is_anc(self.pos[earlier_id], n):
                self.queue_proposals[earlier_id]["replaced_by"] = proposal_id
        open_[:] = [p for p in open_ if "replaced_by" not in self.queue_proposals[p]]
        open_.append(proposal_id)
        self.queue_proposals[proposal_id] = {
            "person": data["person"],
            "tasks": tasks,
            "basis": data["basis"],
            "state": "proposed",
        }

    def _on_queue_confirmed(self, n: int, event: dict[str, Any]) -> None:
        """The queue owner or a team decider confirms a proposal's tasks, reordered."""
        data = event["data"]
        proposal_id = self.ref(data["proposal"], "queue_proposal", n)
        proposal = self.queue_proposals[proposal_id]
        person = proposal["person"]
        self.authorize(n, event, TEAM, {"queue_owner": event["actor"]["person"] == person})
        if sorted(data["tasks"]) != sorted(proposal["tasks"]):
            raise AuthorityError("invalid_queue")
        self.confirmations[person].append(n)
        proposal["state"] = "confirmed"
        proposal.setdefault("confirmed_by", event["id"])

    def _on_proposal_dismissed(self, n: int, event: dict[str, Any]) -> None:
        """Task, dependency or queue proposals out of the inbox, by those who act on them:
        devs of a task proposal's initiative, deciders of a dependency's, the queue's
        person or a team decider. Only open proposals (spec section 9, "Dismissals"); a
        list dismisses all of them or none, each checked with its own kind's role in the
        order listed before any changes."""
        dismissed = [
            self._dismissable(named, n, event) for named in listed_proposals(event["data"])
        ]
        for doc in dismissed:
            doc.update(state="dismissed", dismissed_by=event["id"])

    def _dismissable(self, named: Any, n: int, event: dict[str, Any]) -> dict[str, Any]:
        """The State document of an open proposal the dismissal's signer may dismiss."""
        kind = self.kind.get(named)
        relational: dict[str, bool] = {}
        doc: dict[str, Any]
        if kind == "task_proposal":
            doc = self.task_proposals[self.ref(named, kind, n)]
            self.authorize(n, event, doc["initiative"], roles=("dev",))
        elif kind == "dependency":
            doc = self.dependencies[self.ref(named, kind, n)]
            scope = self.tasks[doc["from"]]["initiative"]
            self.authorize(n, event, scope, roles=("decider",))
        elif kind == "queue_proposal":
            doc = self.queue_proposals[self.ref(named, kind, n)]
            relational["queue_owner"] = event["actor"]["person"] == doc["person"]
            self.authorize(n, event, TEAM, relational, roles=("decider", "queue_owner"))
        else:
            raise AuthorityError("reference_unknown")
        if doc["state"] != "proposed":
            raise AuthorityError("invalid_transition")
        return doc

    @staticmethod
    def _identity(actor: Mapping[str, Any]) -> tuple[str, ...]:
        if actor["kind"] == "agent":
            return ("agent", actor["person"], actor["tool"])
        return (actor["kind"], actor.get("person", ""))

    def _on_session_started(self, n: int, event: dict[str, Any]) -> None:
        task = self.ref(event["data"]["task"], "task", n)
        session_id = self._create(event, "session")
        actor = event["actor"]
        self.sessions[session_id] = {
            "task": task,
            "actor": {k: actor[k] for k in ("kind", "person", "tool") if k in actor},
            "trace_level": event["data"]["trace_level"],
            "state": "started",
            "attempts": 0,
            "steps": 0,
        }
        self.tasks[task]["sessions"].append(session_id)

    def _own_session(self, n: int, event: dict[str, Any]) -> dict[str, Any]:
        session = self.sessions[self.ref(event["data"]["session"], "session", n)]
        if self._identity(session["actor"]) != self._identity(event["actor"]):
            raise AuthorityError("not_session_owner")
        return session

    def _on_session_ended(self, n: int, event: dict[str, Any]) -> None:
        session = self._own_session(n, event)
        if session["state"] == "ended":
            raise AuthorityError("invalid_transition")
        session.update(state="ended", ended_by=event["id"])

    def _on_attempt_recorded(self, n: int, event: dict[str, Any]) -> None:
        self._own_session(n, event)["attempts"] += 1

    def _on_step_recorded(self, n: int, event: dict[str, Any]) -> None:
        self._own_session(n, event)["steps"] += 1

    def _optional_refs(self, n: int, data: Mapping[str, Any]) -> None:
        if "task" in data:
            self.ref(data["task"], "task", n)
        if "session" in data:
            self.ref(data["session"], "session", n)

    def _on_delivery_observed(self, n: int, event: dict[str, Any]) -> None:
        data = event["data"]
        self._optional_refs(n, data)
        for session in data.get("sessions", ()):
            self.ref(session, "session", n)
        if data["kind"] in PR_KINDS and not isinstance(data["ref"], int):
            raise AuthorityError("invalid_ref")
        self.deliveries.append((n, data))

    def _on_evidence_recorded(self, n: int, event: dict[str, Any]) -> None:
        data = event["data"]
        self._optional_refs(n, data)
        doc = {
            "kind": data["kind"],
            "result": data["result"],
            "anchors": [r for r in data["refs"] if isinstance(r, dict)],
        }
        # Evidence rules group CI evidence by repo and workflow (decision 0103).
        doc.update({f: data[f] for f in ("repo", "workflow") if f in data})
        if data["kind"] == "analysis":
            doc.update({f: data[f] for f in ANALYSIS_FIELDS if f in data})
        task = data.get("task")
        if task is None and "session" in data:
            task = self.sessions[data["session"]]["task"]
        if task is not None:
            doc["task"] = task
            self.tasks[task]["evidence"].append(event["id"])
        commits = [(a["repo"], a["sha"]) for a in data["refs"] if _is_commit_anchor(a)]
        if commits:
            self.evidence_commits[event["id"]] = commits
        self.evidence[self._create(event, "evidence")] = doc

    # -- decisions -------------------------------------------------------------

    def _on_decision_proposed(self, n: int, event: dict[str, Any]) -> None:
        data = event["data"]
        scope = self.scope_of(data["scope"], n)
        returns_to = None
        if "returns_to" in data:
            # A return goes back to a decision taken: signed in its causal history.
            returns_to = self.ref(data["returns_to"], "decision", n)
            if not self._signed_by(returns_to, n):
                raise AuthorityError("reference_unknown")
        actor = event["actor"]
        proposed_by = {k: actor[k] for k in ("kind", "person", "tool") if k in actor}
        doc = {
            "subject": data["subject"],
            "scope": scope,
            "alternatives": data["alternatives"],
            "recommended": data["recommended"],
            "proposed_by": proposed_by,
        }
        if returns_to is not None:
            doc["returns_to"] = returns_to
            self.return_commits[event["id"]] = {
                (a["repo"], a["sha"]) for a in data["anchors"] if _is_commit_anchor(a)
            }
        self.decisions[self._create(event, "decision")] = _Decision(doc)

    @staticmethod
    def _check_choice(decision: _Decision, choice: Any) -> None:
        if isinstance(choice, bool):
            raise AuthorityError("invalid_choice")
        if chosen_alternative(decision.doc["alternatives"], choice) is None:
            raise AuthorityError("invalid_choice")

    def _decision_transition(self, n: int, event: dict[str, Any], field_name: str) -> _Decision:
        decision = self.decisions[self.ref(event["data"][field_name], "decision", n)]
        self.authorize(n, event, decision.doc["scope"])
        seen = [t for t in decision.transitions if self.is_anc(t, n)]
        if event["type"] == "decision.superseded":
            self._check_supersession(n, event, decision, seen)
        elif seen:
            raise AuthorityError("decision_closed")
        if "choice" in event["data"]:
            self._check_choice(decision, event["data"]["choice"])
        decision.transitions.append(n)
        return decision

    def _is(self, t: int, *types: str) -> bool:
        return self.events[t]["type"] in types

    def _signed_by(self, decision_id: str, at: int | None = None) -> bool:
        """A signature of the decision in `at`'s causal history, or anywhere when None."""
        return any(
            self._is(t, "decision.signed") and (at is None or self.is_anc(t, at))
            for t in self.decisions[decision_id].transitions
        )

    def _supersedable(self, transitions: list[int]) -> bool:
        """A signature or supersession, and every rejection concurrent with one of them.

        A supersession resolves a signature concurrent with a rejection, never a
        rejection alone (spec section 9; spec question 0011).
        """
        holding = [t for t in transitions if self._is(t, "decision.signed", "decision.superseded")]
        return bool(holding) and all(
            any(self.concurrent(r, h) for h in holding)
            for r in transitions
            if self._is(r, "decision.rejected")
        )

    def _check_supersession(
        self, n: int, event: dict[str, Any], decision: _Decision, seen: list[int]
    ) -> None:
        """The original in force or conflicted in the causal history; `by` open there."""
        if not self._supersedable(seen):
            raise AuthorityError("decision_not_signed")
        latest = self.latest_in_history(decision.transitions, n)
        if len(latest) == 1 and self._is(latest[0], "decision.superseded"):
            if self._signed_by(self.events[latest[0]]["data"]["by"], n):
                raise AuthorityError("decision_closed")  # supersede its replacement instead
        by = self.ref(event["data"]["by"], "decision", n)
        if by == event["data"]["original"] or any(
            self._is(t, "decision.rejected", "decision.superseded") and self.is_anc(t, n)
            for t in self.decisions[by].transitions
        ):
            raise AuthorityError("invalid_by")

    def _on_decision_signed(self, n: int, event: dict[str, Any]) -> None:
        self._decision_transition(n, event, "proposal")

    def _on_decision_rejected(self, n: int, event: dict[str, Any]) -> None:
        self._decision_transition(n, event, "proposal")

    def _on_decision_superseded(self, n: int, event: dict[str, Any]) -> None:
        self._decision_transition(n, event, "original")

    # -- governance and signals --------------------------------------------------

    def _on_rule_defined(self, n: int, event: dict[str, Any]) -> None:
        scope = self.scope_of(event["data"]["scope"], n)
        self.authorize(n, event, scope)
        self.rules[self._create(event, "rule")] = {
            "rule": event["data"]["rule"],
            "scope": scope,
            "origin": "rule.defined",
            "in_force": True,
        }
        self.retirements[event["id"]] = []

    def _on_rule_retired(self, n: int, event: dict[str, Any]) -> None:
        """A `rule.defined` out of force for good; the definition stays (spec section 8)."""
        version = self.ref(event["data"]["rule"], "rule", n)
        rule = self.rules[version]
        self.authorize(n, event, rule["scope"])
        if self.last_in_history(self.retirements[version], n) is not None:
            raise AuthorityError("already_retired")
        self.retirements[version].append(n)
        rule["in_force"] = False
        rule.setdefault("retired_by", event["id"])

    def _rule_version(self, version: Any, n: int) -> str:
        """A rule version in `n`'s causal history: a `rule.defined`, or a decision with a rule."""
        if isinstance(version, str) and self.kind.get(version) == "decision":
            if not carries_rule(self._data(version)):
                raise AuthorityError("reference_unknown")
            return self.ref(version, "decision", n)
        return self.ref(version, "rule", n)

    def _evaluator_key(self, key_id: Any, n: int) -> None:
        """A node key registered with a `node` in `n`'s causal history (spec section 9)."""
        key = self.keys.get(key_id) if isinstance(key_id, str) else None
        if key is None or key.key_class != "node" or key.node is None:
            raise AuthorityError("reference_unknown")
        if not self.is_anc(key.registered_at, n):
            raise AuthorityError("reference_unknown")

    def _on_gate_configured(self, n: int, event: dict[str, Any]) -> None:
        self.authorize(n, event, TEAM)
        data = event["data"]
        for version in data["rules"]:
            self._rule_version(version, n)
        for key_id in data.get("evaluators", ()):
            self._evaluator_key(key_id, n)
        replaces = data.get("replaces")
        if replaces is not None:
            self.ref(replaces, "gate", n)
        doc = {"point": data["point"], "rules": data["rules"], "strict": data["strict"]}
        if "evaluators" in data:
            doc["evaluators"] = sorted(data["evaluators"])
        gate_id = self._create(event, "gate")
        if replaces is not None:
            # The replaced gate counts at no point from now on (spec section 8, "Gates").
            doc["replaces"] = replaces
            self.gates[replaces].setdefault("replaced_by", []).append(gate_id)
        self.gates[gate_id] = doc

    def _on_gate_evaluated(self, n: int, event: dict[str, Any]) -> None:
        data = event["data"]
        gate = self.gates[self.ref(data["gate"], "gate", n)]
        if isinstance(data["target"], str):
            self.ref(data["target"], "task", n)
        for evidence in data.get("evidence", ()):
            self.ref(evidence, "evidence", n)
        if gate["strict"] and event["signature"]["key"] not in gate.get("evaluators", ()):
            raise AuthorityError("untrusted_evaluator")
        self._create(event, "evaluation")
        self.evaluations.append((n, data))

    def _on_trace_level_changed(self, n: int, event: dict[str, Any]) -> None:
        scope = self.scope_of(event["data"]["scope"], n)
        self.authorize(n, event, scope)
        self.trace_levels[scope] = event["data"]["level"]

    def _on_content_suppressed(self, n: int, event: dict[str, Any]) -> None:
        self.authorize(n, event, TEAM)
        self.suppressed.add(event["data"]["key_scope"])

    def _on_signal_raised(self, n: int, event: dict[str, Any]) -> None:
        data = event["data"]
        scope = self.scope_of(data.get("scope", TEAM), n)
        evaluations = data.get("evaluations")
        for evaluation in evaluations or ():
            self.ref(evaluation, "evaluation", n)
        actor = event["actor"]
        doc = {
            "severity": data["severity"],
            "reason": data["reason"],
            "scope": scope,
            "state": "raised",
            "raised_by": {
                k: actor[k] for k in ("kind", "person", "tool", "node", "source") if k in actor
            },
        }
        if evaluations is not None:
            doc["evaluations"] = list(evaluations)
        self.signals[self._create(event, "signal")] = doc

    def _on_signal_handled(self, n: int, event: dict[str, Any]) -> None:
        signal_id = self.ref(event["data"]["signal"], "signal", n)
        signal = self.signals[signal_id]
        self.authorize(n, event, signal["scope"])
        handled = signal.get("handled_at")
        if handled is not None and self.is_anc(handled, n):
            raise AuthorityError("already_handled")
        signal.setdefault("handled_at", n)
        signal.update(state="handled")
        signal.setdefault("handled_by", event["id"])
        signal.setdefault("action", event["data"]["action"])

    # -- derived state -------------------------------------------------------------

    def _document(self) -> dict[str, Any]:
        conflicts: list[dict[str, Any]] = []
        decisions = self._decision_docs(conflicts)
        queues = self._queues(conflicts)
        self._role_conflicts(conflicts)
        rules = self._rule_docs(decisions)
        gates = self._gate_docs(decisions, rules)
        gate_results = self._gate_results(conflicts, rules)
        tasks = self._task_docs(gate_results)
        self._implementation(decisions, tasks)
        self._reversions(decisions, tasks)
        initiatives = self._initiative_docs(tasks)
        sessions = self._session_docs()
        roles = {
            person: {scope: sorted(roles) for scope, roles in scopes.items() if roles}
            for person, scopes in self.roles.items()
        }
        orders = queue_orders(
            tasks, sessions, initiatives, roles, queues, self.dependencies, list(self.tasks)
        )
        inbox = self._inbox(decisions, gate_results, rules, conflicts)
        doc: dict[str, Any] = {
            "persons": self.persons,
            "keys": self.key_docs,
            "roles": roles,
            "initiatives": initiatives,
            "tasks": tasks,
            "task_proposals": self._task_proposal_docs(),
            "dependencies": self.dependencies,
            "queue_proposals": self.queue_proposals,
            "queues": queues,
            "queue_orders": orders,
            "sessions": sessions,
            "evidence": self.evidence,
            "decisions": decisions,
            "signals": {
                k: {f: v for f, v in s.items() if f != "handled_at"}
                for k, s in self.signals.items()
            },
            "prs": self.pr_docs,
            "rules": rules,
            "gates": gates,
            "gate_results": gate_results,
            "trace_levels": self.trace_levels,
            "suppressed_scopes": sorted(self.suppressed),
            "conflicts": _sorted_entries(conflicts),
            "inbox": inbox,
            "invalid_by_authority": _sorted_entries(self.invalid),
            "events": len(self.events),
            "projection_version": PROJECTION_VERSION,
        }
        doc["projects"] = self.projects
        doc["replicas"] = self.replicas
        if self.team is not None:
            doc["team" if self.log_kind == TEAM else ORGANIZATION] = self.team
        if self.events:
            doc["at"] = self.events[-1]["id"]
        return doc

    def _session_docs(self) -> dict[str, dict[str, Any]]:
        """Sessions; an ended one shows the separable content of its `session.ended`."""
        docs: dict[str, dict[str, Any]] = {}
        for session_id, session in self.sessions.items():
            doc = dict(session)
            content = self._content_doc(session["ended_by"]) if "ended_by" in session else None
            if content is not None:
                doc["content"] = content
            docs[session_id] = doc
        return docs

    def _task_proposal_docs(self) -> dict[str, dict[str, Any]]:
        """Task proposals; one that carries a brief shows its separable content."""
        docs: dict[str, dict[str, Any]] = {}
        for proposal_id, proposal in self.task_proposals.items():
            doc = dict(proposal)
            content = self._content_doc(proposal_id)
            if content is not None:
                doc["content"] = content
            docs[proposal_id] = doc
        return docs

    def _brief_doc(self, entity_id: str) -> dict[str, Any] | None:
        """The brief of a task or an initiative: the latest event that carries one, with
        its separable content. Kinds are not checked: the projection never decrypts, and
        readers ignore a kind that does not match its event (spec section 3)."""
        event = self.briefs.get(entity_id)
        content = self._content_doc(event) if event is not None else None
        return None if content is None else {"event": event, **content}

    def _content_doc(self, entity_id: str) -> dict[str, Any] | None:
        content = self.content.get(entity_id)
        if content is None:
            return None
        return {
            "hash": content["hash"],
            "key_scope": content["key_scope"],
            "suppressed": content["key_scope"] in self.suppressed,
        }

    def _resolved_with(self, entry: Mapping[str, Any]) -> str | None:
        """The person event type that would resolve an open conflict if signed now.

        A supersession or confirmation with both events in its history resolves a
        decision or queue conflict (spec appendix A), but a supersession needs a
        signature, with every rejection concurrent with one (spec section 9,
        `decision_not_signed`). No event resolves a role or gate conflict. None when
        nothing can.
        """
        if entry["kind"] == "queue_concurrent":
            return "queue.confirmed"
        if entry["kind"] == "decision_concurrent":
            if self._supersedable(self.decisions[entry["subject"]].transitions):
                return "decision.superseded"
        return None

    def _resolution(self, members: list[int], candidates: Iterable[int]) -> int | None:
        """First later event among candidates that has all members in its history."""
        for c in sorted(candidates):
            if all(self.is_anc(m, c) for m in members):
                return c
        return None

    def _add_conflict(
        self,
        conflicts: list[dict[str, Any]],
        entry: dict[str, Any],
        scope: str,
        positions: list[int],
    ) -> None:
        conflicts.append(entry)
        self.conflict_scopes.append((entry, scope, positions))

    def _pair_conflicts(
        self,
        kind: str,
        subject: str,
        positions: list[int],
        resolvers: list[int],
        conflicts: list[dict[str, Any]],
        scope: str,
    ) -> bool:
        """Add a conflict for each concurrent pair; True if any stays unresolved."""
        unresolved = False
        for i, a in enumerate(positions):
            for b in positions[i + 1 :]:
                if not self.concurrent(a, b):
                    continue
                entry: dict[str, Any] = {
                    "kind": kind,
                    "subject": subject,
                    "events": sorted([self.events[a]["id"], self.events[b]["id"]]),
                }
                resolved = self._resolution([a, b], resolvers)
                if resolved is None:
                    unresolved = True
                else:
                    entry["resolved_by"] = self.events[resolved]["id"]
                self._add_conflict(conflicts, entry, scope, [a, b])
        return unresolved

    def _decision_docs(self, conflicts: list[dict[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for decision_id, decision in self.decisions.items():
            doc = dict(decision.doc)
            transitions = decision.transitions
            supersessions = [
                t for t in transitions if self.events[t]["type"] == "decision.superseded"
            ]
            unresolved = self._pair_conflicts(
                "decision_concurrent",
                decision_id,
                transitions,
                supersessions,
                conflicts,
                decision.doc["scope"],
            )
            doc["history"] = [self.events[t]["id"] for t in transitions]
            # Each supersession and the transitions it directly follows: a chain, or
            # a fork when it resolves concurrent transitions.
            doc["supersedes"] = {
                self.events[t]["id"]: [
                    self.events[p]["id"] for p in self.latest_in_history(transitions, t)
                ]
                for t in supersessions
            }
            if not transitions:
                doc["state"] = "proposed"
            elif unresolved:
                doc["state"] = "conflicted"
            else:
                self._settle(doc, transitions)
            content = self._content_doc(decision_id)
            if content is not None:
                doc["content"] = content
            out[decision_id] = doc
        # Each decision lists the ones it replaces, in the order of their supersessions.
        replaced = sorted(
            (self.decisions[d].transitions[-1], d)
            for d, doc in out.items()
            if "superseded_by" in doc or "pending_by" in doc
        )
        for doc in out.values():
            doc["replaces"] = []
        for at, d in replaced:
            out[self.events[at]["data"]["by"]]["replaces"].append(d)
        return out

    def _settle(self, doc: dict[str, Any], transitions: list[int]) -> None:
        """State of a decision whose transitions are not in conflict: the last one decides.

        After a supersession the decision is `superseded` once the decision `by`
        has a signature, and in force (`signed`) until then, waiting for `by`
        while it is a proposal; a rejected `by` will never take over. The choice is
        that of the last signature.
        """
        last = self.events[transitions[-1]]
        if last["type"] == "decision.rejected":
            doc["state"] = "rejected"
            return
        doc["state"] = "signed"
        if last["type"] == "decision.superseded":
            by = last["data"]["by"]
            if self._signed_by(by):
                doc["state"] = "superseded"
                doc["superseded_by"] = by
            elif not self.decisions[by].transitions:
                doc["pending_by"] = by
        signatures = [t for t in transitions if self._is(t, "decision.signed")]
        doc["choice"] = self.events[signatures[-1]]["data"]["choice"]

    def _rule_docs(self, decisions: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        """Every rule version: defined rules, and rules carried by decisions.

        A decision's rule is `data.rule`, or the rule of the alternative its choice
        names: absent while nothing is chosen, or when that alternative has none. It is
        in force while the decision is `signed`, or `conflicted` between signatures
        only that agree on the rule: not before a signature, nor once a new decision
        supersedes it, nor while a rejection is in conflict (spec section 8, "Rules";
        decisions 0097 and 0098).
        """
        out = dict(self.rules)
        for decision_id, decision in decisions.items():
            data = self._data(decision_id)
            if not carries_rule(data):
                continue
            entry: dict[str, Any] = {
                "scope": decision["scope"],
                "origin": "decision.proposed",
                "in_force": False,
            }
            signatures = [
                t for t in self.decisions[decision_id].transitions if self._is(t, "decision.signed")
            ]
            if decision["state"] in ("signed", "superseded"):
                chosen = [decision["choice"]]
            elif decision["state"] == "conflicted" and len(signatures) == len(
                self.decisions[decision_id].transitions
            ):
                chosen = [self.events[t]["data"]["choice"] for t in signatures]
            else:
                chosen = []
            found = [decision_rule(data, c) for c in chosen]
            agree = len({"" if r is None else canonical_json(r) for r in found}) == 1
            if "rule" in data:
                entry["rule"] = data["rule"]
            elif agree and found[0] is not None:
                entry["rule"] = found[0]
            entry["in_force"] = (
                agree and "rule" in entry and decision["state"] in ("signed", "conflicted")
            )
            out[decision_id] = entry
        return out

    def _gate_docs(
        self,
        decisions: Mapping[str, Mapping[str, Any]],
        rules: Mapping[str, Mapping[str, Any]],
    ) -> dict[str, Any]:
        """Gates, each with `enforces`: the versions in force it enforces, sorted.

        A listed decision is followed along `superseded_by`: the gate enforces the
        rule of the decision that replaced it, if that one carries a rule in force
        (spec section 8, "Rules"; decision 0098).
        """
        out: dict[str, Any] = {}
        for gate_id, gate in self.gates.items():
            enforced = set()
            for version in gate["rules"]:
                seen: set[str] = set()
                while version in decisions and "superseded_by" in decisions[version]:
                    seen.add(version)
                    version = decisions[version]["superseded_by"]
                    if version in seen:  # a cycle of supersessions enforces nothing
                        break
                if version not in seen and version in rules and rules[version]["in_force"]:
                    enforced.add(version)
            out[gate_id] = {**gate, "enforces": sorted(enforced)}
        return out

    def _queues(self, conflicts: list[dict[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for person, positions in self.confirmations.items():
            self._pair_conflicts("queue_concurrent", person, positions, positions, conflicts, TEAM)
            last = self.events[positions[-1]]
            out[person] = {
                "proposal": last["data"]["proposal"],
                "tasks": list(last["data"]["tasks"]),
                "confirmed_by": last["id"],
            }
        return out

    def _role_conflicts(self, conflicts: list[dict[str, Any]]) -> None:
        seen: set[tuple[str, ...]] = set()
        for person, role, scope, used in self.role_uses:
            for revoked in self.revokes[(person, role, scope)]:
                if not self.concurrent(revoked, used):
                    continue
                events = sorted([self.events[revoked]["id"], self.events[used]["id"]])
                if tuple(events) in seen:
                    continue
                seen.add(tuple(events))
                self._add_conflict(
                    conflicts,
                    {"kind": "role_revoked_concurrently", "subject": person, "events": events},
                    scope,
                    [revoked, used],
                )

    def _gate_results(
        self, conflicts: list[dict[str, Any]], rules: Mapping[str, Mapping[str, Any]]
    ) -> dict[str, Any]:
        """Latest evaluation per gate and target; disputes, `disputed` while open.

        On a gate with `evaluators`, only their evaluations set its results; the
        others can only dispute them. Evaluations of the same dispute inputs that do
        not agree (another `result` or other `violations`) are one `gate_disputed`
        conflict, with the target's key and the signals that name one of them, in the
        scope the gate's rules share (spec section 8, "Gate evaluations"; appendix A,
        "Conflicts"; decision 0101).
        """
        results: dict[str, dict[str, Any]] = defaultdict(dict)
        groups: dict[str, list[int]] = defaultdict(list)
        by_target: dict[tuple[str, str], list[int]] = defaultdict(list)
        latest: dict[tuple[str, str], int] = {}
        for n, data in self.evaluations:
            gate, target = data["gate"], target_key(data["target"])
            by_target[(gate, target)].append(n)
            groups[dispute_inputs(data)].append(n)
            latest[(gate, target)] = n
            if self._counts(gate, n):
                results[gate][target] = {
                    "result": data["result"],
                    "evaluation": self.events[n]["id"],
                }
        naming: dict[str, list[str]] = defaultdict(list)
        for signal_id, signal in self.signals.items():
            for evaluation in signal.get("evaluations", ()):
                naming[evaluation].append(signal_id)
        for positions in groups.values():
            if len({self._outcome(p) for p in positions}) < 2:
                continue
            data = self.events[positions[0]]["data"]
            gate, target = data["gate"], target_key(data["target"])
            events = sorted(self.events[p]["id"] for p in positions)
            signals = {s for e in events for s in naming.get(e, ())}
            entry: dict[str, Any] = {
                "kind": "gate_disputed",
                "subject": gate,
                "target": target,
                "events": events,
                "signals": sorted(signals, key=self.pos.__getitem__),
            }
            resolved = self._dispute_resolution(gate, positions, by_target[(gate, target)])
            if resolved is None:
                shown = results[gate].get(target, {})
                evaluation = shown.get("evaluation", self.events[latest[(gate, target)]]["id"])
                results[gate][target] = {"result": "disputed", "evaluation": evaluation}
            else:
                entry["resolved_by"] = self.events[resolved]["id"]
            scope = shared_scope(rules, self.gates[gate])
            self._add_conflict(conflicts, entry, scope, positions)
        return dict(results)

    def _counts(self, gate: str, n: int) -> bool:
        """Whether an evaluation sets its gate's results: any, or one of its `evaluators`'."""
        trusted = self.gates[gate].get("evaluators")
        return not trusted or self.events[n]["signature"]["key"] in trusted

    def _outcome(self, n: int) -> str:
        found = self.outcomes.get(n)
        if found is None:
            found = self.outcomes[n] = outcome(self.events[n]["data"])
        return found

    def _dispute_resolution(
        self, gate: str, members: list[int], candidates: list[int]
    ) -> int | None:
        """First evaluation of the gate and target by one of its evaluators that saw the dispute.

        It has in its causal history two disputed evaluations that disagree, so the
        re-evaluation that finds a dispute does not resolve it; and every disputed
        evaluation it does not have in its history agrees with it: only one that
        disagrees with the resolver reopens the dispute (decision 0101).
        """
        trusted = self.gates[gate].get("evaluators", ())
        for c in candidates:
            if self.events[c]["signature"]["key"] not in trusted:
                continue
            others = [m for m in members if m != c]
            seen = [m for m in others if self.is_anc(m, c)]
            if len({self._outcome(m) for m in seen}) < 2:
                continue
            settled = self._outcome(c)
            if all(self._outcome(m) == settled for m in others if not self.is_anc(m, c)):
                return c
        return None

    def _task_docs(self, gate_results: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        commit_tasks: dict[tuple[str, str], set[str]] = defaultdict(set)
        prs: dict[tuple[str, int], dict[str, Any]] = {}
        deployed: dict[str, set[str]] = defaultdict(set)

        def direct_tasks(data: Mapping[str, Any]) -> set[str]:
            tasks = {data["task"]} if "task" in data else set()
            sessions = [data["session"]] if "session" in data else []
            for session in sessions + list(data.get("sessions", ())):
                tasks.add(self.sessions[session]["task"])
            return tasks

        def commit_anchors(data: Mapping[str, Any]) -> list[tuple[str, str]]:
            return [(a["repo"], a["sha"]) for a in data["anchors"] if _is_commit_anchor(a)]

        for _, data in self.deliveries:
            if data["kind"] == "commit":
                keys = commit_anchors(data)
                if isinstance(data["ref"], str):
                    keys.append((data["repo"], data["ref"]))
                for key in keys:
                    commit_tasks[key] |= direct_tasks(data)
            elif data["kind"] == "deployment":
                deployed[data["repo"]].update(
                    sha for repo, sha in commit_anchors(data) if repo == data["repo"]
                )
        for _, data in self.deliveries:
            if data["kind"] not in PR_KINDS:
                continue
            pr = prs.setdefault(
                (data["repo"], data["ref"]),
                {
                    "repo": data["repo"],
                    "number": data["ref"],
                    "state": "open",
                    "tasks": set(),
                    "commits": set(),
                },
            )
            pr["tasks"] |= direct_tasks(data)
            for key in commit_anchors(data):
                pr["tasks"] |= commit_tasks.get(key, set())
                pr["commits"].add(key)
            if data["kind"] == "pr_merged":
                pr["state"] = "merged"  # a merge is final, whatever the order of a close
                if "merge_commit" in data:
                    pr["merge_commit"] = data["merge_commit"]
                    pr["commits"].add((data["repo"], data["merge_commit"]))
            elif data["kind"] == "pr_closed" and pr["state"] == "open":
                pr["state"] = "closed"
        # A PR closed without merge does not count among its tasks' PRs (spec appendix A).
        counted = [pr for pr in prs.values() if pr["state"] != "closed"]
        self.closed_prs = {key for key, pr in prs.items() if pr["state"] == "closed"}
        evidence_of_commit: dict[tuple[str, str], set[str]] = defaultdict(set)
        for evidence_id, commits in self.evidence_commits.items():
            for key in commits:
                evidence_of_commit[key].add(evidence_id)
        commit_evidence: dict[str, set[str]] = defaultdict(set)
        for (repo, number), pr in prs.items():
            on_pr = {e for c in pr["commits"] for e in evidence_of_commit.get(c, ())}
            doc = {k: v for k, v in pr.items() if k not in ("tasks", "commits")}
            doc["tasks"] = sorted(pr["tasks"])
            doc["commits"] = [{"repo": r, "sha": s} for r, s in sorted(pr["commits"])]
            doc["evidence"] = sorted(on_pr, key=self.pos.__getitem__)
            self.pr_docs[target_key({"repo": repo, "number": number})] = doc
            if pr["state"] == "closed":
                continue
            self.pr_evidence[(repo, number)] = on_pr
            for task_id in pr["tasks"]:
                commit_evidence[task_id] |= on_pr

        close_gates = [
            g for g, doc in self.gates.items() if doc["point"] == "close" and not replaced(doc)
        ]
        prs_of_task: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for pr in counted:
            for task_id in pr["tasks"]:
                prs_of_task[task_id].append(pr)
        base: dict[str, str] = {}
        out: dict[str, Any] = {}
        for task_id, task in self.tasks.items():
            task_prs = sorted(
                prs_of_task.get(task_id, ()), key=lambda pr: (pr["repo"], pr["number"])
            )
            doc = {k: v for k, v in task.items() if k != "cancelled_at"}
            doc["prs"] = [
                {k: v for k, v in pr.items() if k not in ("tasks", "commits")} for pr in task_prs
            ]
            doc["evidence"] = sorted(
                set(task["evidence"]) | commit_evidence[task_id], key=self.pos.__getitem__
            )
            self.task_evidence[task_id] = doc["evidence"]
            gates_pass = all(
                gate_results.get(g, {}).get(task_id, {}).get("result") == "passed"
                for g in close_gates
            )
            if "cancelled_at" in task:
                state = "cancelled"
            elif task_prs and all(pr["state"] == "merged" for pr in task_prs) and gates_pass:
                state = "done"
                if all(pr.get("merge_commit") in deployed[pr["repo"]] for pr in task_prs):
                    state = "deployed"
            elif task_prs:
                state = "in_review"
            elif task["sessions"]:
                state = "in_progress"
            else:
                state = "open"
            base[task_id] = state
            brief = self._brief_doc(task_id)
            if brief is not None:
                doc["brief"] = brief
            out[task_id] = doc
        confirmed: dict[str, list[str]] = defaultdict(list)
        for dep in self.dependencies.values():
            if dep["state"] == "confirmed":
                confirmed[dep["from"]].append(dep["to"])
        for task_id, doc in out.items():
            blockers = sorted(
                to for to in confirmed.get(task_id, ()) if base[to] not in DONE_STATES
            )
            state = base[task_id]
            if blockers and state in ("open", "in_progress"):
                state = "blocked"
                doc["blocked_by"] = blockers
            doc["state"] = state
        return out

    def _initiative_docs(self, tasks: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for initiative_id, initiative in self.initiatives.items():
            doc = {k: v for k, v in initiative.items() if k != "cancelled_at"}
            states = [tasks[t]["state"] for t in initiative["tasks"]]
            active = [s for s in states if s != "cancelled"]
            if "cancelled_at" in initiative:
                doc["state"] = "cancelled"
            elif active and all(s in DONE_STATES for s in active):
                doc["state"] = "done"
            elif any(s in ("in_progress", "in_review") for s in active):
                doc["state"] = "in_progress"
            else:
                doc["state"] = "open"
            brief = self._brief_doc(initiative_id)
            if brief is not None:
                doc["brief"] = brief
            out[initiative_id] = doc
        return out

    @staticmethod
    def _implementation(
        decisions: dict[str, dict[str, Any]], tasks: Mapping[str, Mapping[str, Any]]
    ) -> None:
        """Each decision's `implemented_by`, the tasks whose `implements` names it in
        creation order (cancelled ones too), and `implementation` over those not
        cancelled: `done` when all are done or deployed, `pending` when none has started
        (no session and no PR that counts), `in_progress` otherwise; absent without
        such tasks (spec appendix A, "Tasks")."""
        naming: dict[str, list[str]] = defaultdict(list)
        for task_id, task in tasks.items():
            for decision_id in task["implements"]:
                naming[decision_id].append(task_id)
        for decision_id, doc in decisions.items():
            doc["implemented_by"] = naming.get(decision_id, [])
            active = [tasks[t] for t in doc["implemented_by"] if tasks[t]["state"] != "cancelled"]
            if not active:
                continue
            if all(t["state"] in DONE_STATES for t in active):
                doc["implementation"] = "done"
            elif any(t["sessions"] or t["prs"] for t in active):
                doc["implementation"] = "in_progress"
            else:
                doc["implementation"] = "pending"

    def _reversions(
        self, decisions: dict[str, dict[str, Any]], tasks: Mapping[str, Mapping[str, Any]]
    ) -> None:
        """Each decision's `reverted_by`: the returns, in the order of their proposal,
        whose implementation is done and whose `commit` anchors name the merge commit of
        a merged PR of a task that implements the decision and is not cancelled (spec
        appendix A, "Decisions")."""
        done = [
            (decision_id, self.return_commits[decision_id])
            for decision_id, doc in decisions.items()
            if "returns_to" in doc and doc.get("implementation") == "done"
        ]
        for doc in decisions.values():
            merges = {
                (pr["repo"], pr["merge_commit"])
                for t in doc["implemented_by"]
                if tasks[t]["state"] != "cancelled"
                for pr in tasks[t]["prs"]
                if pr["state"] == "merged" and pr.get("merge_commit") is not None
            }
            doc["reverted_by"] = [r for r, commits in done if commits & merges]

    # -- inbox -----------------------------------------------------------------------

    def _data(self, event_id: str) -> dict[str, Any]:
        data: dict[str, Any] = self.events[self.pos[event_id]]["data"]
        return data

    def _holders(self, roles: tuple[str, ...], scope: str) -> set[str]:
        return holders(self.roles, roles, scope)

    def _inbox(
        self,
        decisions: Mapping[str, Mapping[str, Any]],
        gate_results: Mapping[str, Any],
        rules: Mapping[str, Mapping[str, Any]],
        conflicts: Iterable[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """Open items and who sees them (docs/specs/04, "Inbox"): severity, then age.

        A signal whose disputes are all resolved leaves the inbox (decision 0101).
        """
        disputes: dict[str, list[bool]] = defaultdict(list)
        for conflict in conflicts:
            if conflict["kind"] == "gate_disputed":
                for signal_id in conflict["signals"]:
                    disputes[signal_id].append("resolved_by" in conflict)
        attached: dict[str, list[str]] = defaultdict(list)
        for evidence_id in self.evidence:
            for ref in self._data(evidence_id)["refs"]:
                if isinstance(ref, str) and evidence_id not in attached[ref]:
                    attached[ref].append(evidence_id)
        items: list[tuple[int, int, dict[str, Any]]] = []

        def add(
            kind: str,
            subject: str,
            scope: str,
            opened: int,
            to: set[str],
            anchors: list[Any],
            related: Iterable[str] = (),
            severity: int = 0,
            also: Iterable[str] = (),
            **extra: Any,
        ) -> None:
            refs = {subject, *related}
            found = {e for r in refs for e in attached.get(r, ())} | set(also)
            evidence = sorted(found, key=lambda e: self.pos[e])
            item = {
                "kind": kind,
                "subject": subject,
                "scope": scope,
                "severity": severity,
                "opened_by": self.events[opened]["id"],
                "ms": self.events[opened]["clock"]["ms"],
                "to": sorted(to),
                "anchors": anchors,
                "evidence": evidence,
                **extra,
            }
            items.append((-severity, opened, item))

        deciders = ("decider",)
        for signal_id, signal in self.signals.items():
            settled = bool(disputes.get(signal_id)) and all(disputes[signal_id])
            if signal["state"] == "raised" and not settled:
                scope = signal["scope"]
                add(
                    "signal",
                    signal_id,
                    scope,
                    self.pos[signal_id],
                    self._holders(deciders, scope),
                    self._data(signal_id)["anchors"],
                    severity=signal["severity"],
                )
        for entry, scope, positions in self.conflict_scopes:
            if "resolved_by" in entry:
                continue
            if entry["kind"] == "gate_disputed" and replaced(self.gates[entry["subject"]]):
                continue  # a replaced gate counts at no point
            subject = entry["subject"]
            decision = decisions.get(subject) if entry["kind"] == "decision_concurrent" else None
            extra: dict[str, Any] = {"conflict": entry["kind"], "events": entry["events"]}
            if "target" in entry:
                extra["target"] = entry["target"]
            resolution = self._resolved_with(entry)
            if resolution is not None:
                extra["resolution"] = resolution
            add(
                "conflict",
                subject,
                scope,
                max(positions),
                self._holders(("admin", "decider"), scope),
                self._data(subject)["anchors"] if decision is not None else [],
                entry["events"],
                **extra,
            )
        for decision_id, decision_doc in decisions.items():
            if decision_doc["state"] == "proposed":
                scope = decision_doc["scope"]
                add(
                    "decision",
                    decision_id,
                    scope,
                    self.pos[decision_id],
                    self._holders(deciders, scope),
                    self._data(decision_id)["anchors"],
                )
        for proposal_id, queue in self.queue_proposals.items():
            # Open until confirmed, dismissed or replaced, or until a confirmation of the
            # person's queue saw it; a proposal of no task asks for nothing (decision 0116).
            if queue["state"] == "proposed" and "replaced_by" not in queue and queue["tasks"]:
                seen = any(
                    self.is_anc(self.pos[proposal_id], c)
                    for c in self.confirmations.get(queue["person"], [])
                )
                if not seen:
                    add(
                        "queue_proposal",
                        proposal_id,
                        TEAM,
                        self.pos[proposal_id],
                        self._holders(deciders, TEAM) | {queue["person"]},
                        [],
                        person=queue["person"],
                    )
        # Open dependency proposals of one initiative and one proposer fold into one
        # `dependency_proposals` item, opened by the first (decision e0e7a851); a
        # proposal alone in its group stays a `dependency_proposal` item.
        groups: dict[tuple[str, str], list[str]] = defaultdict(list)
        for dependency_id, dependency in self.dependencies.items():
            if dependency["state"] == "proposed":
                proposer = canonical_json(proposer_of(self.events[self.pos[dependency_id]]))
                groups[(self.tasks[dependency["from"]]["initiative"], proposer)].append(
                    dependency_id
                )
        for (scope, _), proposals in groups.items():
            first = proposals[0]
            if len(proposals) == 1:
                add(
                    "dependency_proposal",
                    first,
                    scope,
                    self.pos[first],
                    self._holders(deciders, scope),
                    self._data(first)["anchors"],
                )
                continue
            add(
                "dependency_proposals",
                first,
                scope,
                self.pos[first],
                self._holders(deciders, scope),
                [],
                proposals=proposals,
                proposed_by=proposer_of(self.events[self.pos[first]]),
            )
        for proposal_id, proposal in self.task_proposals.items():
            if proposal["state"] == "proposed":
                scope = proposal["initiative"]
                add(
                    "task_proposal",
                    proposal_id,
                    scope,
                    self.pos[proposal_id],
                    self._holders(("dev",), scope),
                    [],
                )
        for gate_id, results in gate_results.items():
            if replaced(self.gates[gate_id]):
                continue
            for result in results.values():
                if result["result"] != "failed":
                    continue
                evaluation = result["evaluation"]
                data = self._data(evaluation)
                target = data["target"]
                # The target's evidence: on the PR's commits, or the task's (spec appendix A).
                if isinstance(target, dict):
                    pr = (target["repo"], target["number"])
                    if pr in self.closed_prs:
                        continue  # closed without merge: nothing left to block
                    shown: Iterable[str] = self.pr_evidence.get(pr, ())
                else:
                    shown = self.task_evidence.get(target, ())
                # The scope of the rules it violates, to the deciders of each (decision 0073).
                violated = sorted(
                    {
                        v["rule"]
                        for v in data["violations"]
                        if isinstance(v, Mapping) and isinstance(v.get("rule"), str)
                        if v["rule"] in rules
                    }
                )
                scopes = sorted({rules[v]["scope"] for v in violated}) or [TEAM]
                to: set[str] = set()
                for scope in scopes:
                    to |= self._holders(deciders, scope)
                add(
                    "rule_violation",
                    evaluation,
                    scopes[0] if len(scopes) == 1 else TEAM,
                    self.pos[evaluation],
                    to,
                    [target] if isinstance(target, dict) else [],
                    also=shown,
                    gate=gate_id,
                    target=target,
                    result=data["result"],
                    violations=data["violations"],
                    rules=violated,
                )
        # Severity, then age; items opened by the same event, by their canonical text,
        # serialized only for those ties.
        items.sort(key=lambda t: (t[0], t[1]))
        out: list[dict[str, Any]] = []
        for _, group in groupby(items, key=lambda t: (t[0], t[1])):
            tied = [item for _, _, item in group]
            out += sorted(tied, key=canonical_json) if len(tied) > 1 else tied
        return out


def proposer_of(event: Mapping[str, Any]) -> dict[str, Any]:
    """Who made a proposal: its actor's identity (`kind`, and an agent's `person` and
    `tool`, a system's `node` and `source`, or a person's `person`)."""
    actor = event["actor"]
    return {k: actor[k] for k in ("kind", "person", "tool", "node", "source") if k in actor}


def holders(
    roles: Mapping[str, Mapping[str, Iterable[str]]], wanted: Iterable[str], scope: str
) -> set[str]:
    """Persons holding one of `wanted` in the team or in `scope` at the end of the log.

    `roles` is the State's `roles` (person -> scope -> roles); a team role covers
    every initiative (spec section 9).
    """
    wanted = set(wanted)
    return {
        person
        for person, scopes in roles.items()
        if any(wanted & set(scopes.get(s, ())) for s in {TEAM, scope})
    }


# Person event types a decider signs on a decision, by the decision's state: sign
# or reject a proposal, supersede a decision in force with a new one (spec section 9,
# "Decisions"); a superseded decision is closed, its replacement is superseded instead.
# A conflicted decision is acted on by resolving its conflict (`conflict_actions`).
_DECISION_ACTIONS = {
    "proposed": ["decision.signed", "decision.rejected"],
    "signed": ["decision.superseded"],
}


def decision_actions(doc: Mapping[str, Any], decision_id: str, person: str) -> list[str]:
    """What `person` may sign on a decision of the State `doc`, at the end of the log.

    Only deciders of the decision's scope (or of the team) act on it, as the
    inbox shows a proposed decision to them. A conflicted decision offers the
    supersession that resolves its conflict, when one can. KeyError for an
    unknown decision.
    """
    decision = doc["decisions"][decision_id]
    if person not in holders(doc["roles"], ("decider",), decision["scope"]):
        return []
    if decision["state"] == "conflicted":
        found = {
            action
            for item in doc["inbox"]
            if item["kind"] == "conflict"
            and item["conflict"] == "decision_concurrent"
            and item["subject"] == decision_id
            for action in conflict_actions(doc, item, person)
        }
        return sorted(found)
    return list(_DECISION_ACTIONS.get(decision["state"], ()))


def decision_chain(doc: Mapping[str, Any], decision_id: str) -> list[str]:
    """The decisions linked to one by supersessions in the State `doc`, oldest first.

    The decisions it replaces (`replaces`, recursively, each predecessor before
    the decisions it was replaced by), the decision, then the decisions that
    replace it or will once signed (`superseded_by`, `pending_by`), one after the
    other. Each decision appears once, so concurrent supersessions of each other
    end the chain. KeyError for an unknown decision.
    """
    decisions = doc["decisions"]
    seen = {decision_id}
    before: list[str] = []

    def back(current: str) -> None:
        for earlier in decisions[current]["replaces"]:
            if earlier not in seen:
                seen.add(earlier)
                back(earlier)
                before.append(earlier)

    back(decision_id)
    after: list[str] = []
    current = decision_id
    while True:
        later = decisions[current].get("superseded_by", decisions[current].get("pending_by"))
        if later is None or later in seen:
            return [*before, decision_id, *after]
        seen.add(later)
        after.append(later)
        current = later


def replacement_candidates(doc: Mapping[str, Any], decision_id: str) -> list[str]:
    """Decisions that may replace `decision_id` in a supersession signed now, sorted.

    `by` has no rejection and no supersession of its own (spec section 9): an
    open proposal, or a decision signed once and still in force. Decisions
    already linked to it (`decision_chain`) are left out. KeyError for an
    unknown decision.
    """
    linked = set(decision_chain(doc, decision_id))
    return sorted(
        other
        for other, decision in doc["decisions"].items()
        if other not in linked
        and (
            decision["state"] == "proposed"
            or (decision["state"] == "signed" and not decision["supersedes"])
        )
    )


def conflict_actions(doc: Mapping[str, Any], item: Mapping[str, Any], person: str) -> list[str]:
    """What `person` may sign to resolve a conflict item of the State `doc`'s inbox.

    The item's `resolution` is the person event type that resolves it; it is
    absent when no event can yet. `person` needs a role of that type (spec section 9) in
    the team or the item's scope, or, for a queue confirmation, to own the queue.
    """
    resolution = item.get("resolution")
    if resolution is None:
        return []
    roles = CATALOG.types[resolution].roles
    if "queue_owner" in roles and person == item["subject"]:
        return [resolution]
    held = [r for r in roles if r not in ("owner", "queue_owner")]
    return [resolution] if person in holders(doc["roles"], held, item["scope"]) else []


def dispute_inputs(data: Mapping[str, Any]) -> str:
    """What two evaluations must share to dispute each other: gate, target, commit,
    `base`, `rule_versions` and `evidence`, whatever `scanner_version` and
    `index_hash`. An absent `base` or `evidence` is a value of its own: it equals
    only another absent one (spec section 8, "Gate evaluations"; decision 0100)."""
    inputs = {
        "gate": data["gate"],
        "target": target_key(data["target"]),
        "commit": data["commit"],
        "rule_versions": data["rule_versions"],
    }
    inputs.update({k: data[k] for k in ("base", "evidence") if k in data})
    return canonical_json(inputs)


def outcome(data: Mapping[str, Any]) -> str:
    """What two evaluations of the same inputs must share to agree: `result` and
    `violations`, anchors included."""
    return canonical_json([data["result"], data["violations"]])


def shared_scope(rules: Mapping[str, Mapping[str, Any]], gate: Mapping[str, Any]) -> str:
    """The scope a gate's listed rule versions share, else `team` (decision 0101)."""
    scopes = {rules[v]["scope"] for v in gate["rules"] if v in rules}
    return scopes.pop() if len(scopes) == 1 else TEAM


def replaced(gate: Mapping[str, Any]) -> bool:
    """Whether a gate of the State was replaced by another `gate.configured`."""
    return bool(gate.get("replaced_by"))


def carries_rule(data: Mapping[str, Any]) -> bool:
    """Whether a `decision.proposed` carries a rule: `data.rule`, or on an alternative."""
    return "rule" in data or any(
        isinstance(a, Mapping) and "rule" in a for a in data.get("alternatives", ())
    )


def chosen_alternative(alternatives: Iterable[Any], choice: Any) -> Any:
    """The alternative a choice names: an index, an alternative given as a string, or an
    alternative's `id` (spec section 9, "Decisions"); None when none matches."""
    listed = list(alternatives)
    if isinstance(choice, int) and not isinstance(choice, bool):
        return listed[choice] if 0 <= choice < len(listed) else None
    for alternative in listed:
        if alternative == choice or (
            isinstance(alternative, Mapping) and alternative.get("id") == choice
        ):
            return alternative
    return None


def decision_rule(data: Mapping[str, Any], choice: Any) -> Any:
    """The rule a decision enforces when signed with `choice`: `data.rule`, or the
    chosen alternative's `rule`; None without one (decision 0097)."""
    if "rule" in data:
        return data["rule"]
    alternative = chosen_alternative(data["alternatives"], choice)
    return alternative.get("rule") if isinstance(alternative, Mapping) else None


def tracker_anchors(data: Mapping[str, Any]) -> list[Any]:
    """The `tracker` anchors among an event's `data.anchors`, in order."""
    anchors = data.get("anchors", ())
    return [a for a in anchors if isinstance(a, Mapping) and a.get("kind") == "tracker"]


def tracker_item(anchor: Mapping[str, Any]) -> tuple[Any, ...]:
    """The tracker item a `tracker` anchor names: its system, type and id. Other fields
    (a URL, a title) do not tell items apart (spec section 9, "Tasks")."""
    return (anchor["system"], anchor["type"], canonical_json(anchor["id"]))


def _is_commit_anchor(anchor: Any) -> bool:
    return isinstance(anchor, Mapping) and anchor.get("kind") == "commit"


def _declared_key_ids(event: Mapping[str, Any]) -> list[str]:
    if event["type"] in GENESIS:
        return [event["data"]["initial_key"]["key"]]
    if event["type"] == "key.registered":
        return [event["data"]["key"]]
    return []


def target_key(target: Any) -> str:
    """Key of a gate target in `gate_results`: a task id, or `pr:<repo>#<number>`."""
    if isinstance(target, str):
        return target
    return f"pr:{target['repo']}#{target['number']}"


@lru_cache(maxsize=256)
def _names_rp_id(rp_id_hash: bytes, origin: str, rp_ids: tuple[str, ...]) -> bool:
    """Whether an assertion's rpIdHash names its origin's host or one of the RP IDs;
    the same few inputs come back for most person events."""
    return assertion_rp_id(rp_id_hash, origin, rp_ids) is not None


def _sorted_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(entries, key=canonical_json)


# --------------------------------------------------------------------------
# Projection tables: derived data, dropped and rebuilt at any time
# --------------------------------------------------------------------------

ENTITY_KINDS = (
    "persons",
    "keys",
    "initiatives",
    "tasks",
    "task_proposals",
    "dependencies",
    "queue_proposals",
    "queues",
    "sessions",
    "evidence",
    "decisions",
    "signals",
    "prs",
    "rules",
    "gates",
    "gate_results",
)
