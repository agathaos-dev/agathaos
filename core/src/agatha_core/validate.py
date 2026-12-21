"""Structural check of an event on receipt (spec section 8).

Returns a Verdict with a status (`valid`, `pending`, `invalid`), a stable reason
code for programs and a message for people. Where the reference implementation
has a reason, the message is the reference's text.

Keys, team origins and team RP IDs are supplied by the caller, as seen from the event's
causal history (the store does that). When parents are missing, checks that
depend on history (key, origin, signature) wait: the event is pending, and the
final verdict is the same whatever the arrival order
(docs/spec-questions/0003-history-for-structural-checks.md).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from pydantic import ValidationError

from agatha_core.canonical import FormatError
from agatha_core.catalog import CATALOG
from agatha_core.crypto import (
    ED25519,
    WEBAUTHN_ES256_BATCH,
    WEBAUTHN_SCHEMES,
    ed25519_public_key,
    p256_public_key,
    public_key_for,
    verify_ed25519,
    verify_webauthn_es256,
)
from agatha_core.encoding import b64url_decode
from agatha_core.ids import FORMAT, compute_id
from agatha_core.models import (
    anchor_problem,
    describe,
    one_of_problem,
    organization_problem,
    parse_data,
    parse_envelope,
)

REQUIRED_FIELDS = ("format", "id", "team", "type", "actor", "clock", "parents", "data", "signature")
_OBJECT_FIELDS = ("actor", "clock", "data", "signature")
_KEY_LENGTHS = {"presence": 65, "node": 32, "encryption": 32}
# The first event of a log: a team log (a project) or an organization log (spec section 9).
GENESIS = ("team.created", "organization.created")


class Status(StrEnum):
    VALID = "valid"
    PENDING = "pending"
    INVALID = "invalid"


class Reason(StrEnum):
    """Stable reason codes. Never renamed; new codes may be added."""

    NONE = ""
    MISSING_FIELD = "missing_field"
    UNKNOWN_FORMAT = "unknown_format"
    ENVELOPE_INVALID = "envelope_invalid"
    NOT_CANONICAL = "not_canonical"
    ID_MISMATCH = "id_mismatch"
    UNKNOWN_TYPE = "unknown_type"
    UNKNOWN_ACTOR_KIND = "unknown_actor_kind"
    ACTOR_KIND_NOT_ALLOWED = "actor_kind_not_allowed"
    ACTOR_FIELD_MISSING = "actor_field_missing"
    DATA_FIELD_MISSING = "data_field_missing"
    PARENTS_NOT_SORTED = "parents_not_sorted"
    DATA_INVALID = "data_invalid"
    SCHEME_NOT_ALLOWED = "scheme_not_allowed"
    UNKNOWN_KEY = "unknown_key"
    KEY_CLASS_MISMATCH = "key_class_mismatch"
    BAD_SIGNATURE = "bad_signature"
    WEBAUTHN_MALFORMED = "webauthn_malformed"
    WEBAUTHN_TYPE = "webauthn_type"
    WEBAUTHN_CHALLENGE = "webauthn_challenge"
    WEBAUTHN_ORIGIN = "webauthn_origin"
    WEBAUTHN_CROSS_ORIGIN = "webauthn_cross_origin"
    WEBAUTHN_RP_ID = "webauthn_rp_id"
    WEBAUTHN_USER_PRESENT = "webauthn_user_present"
    WEBAUTHN_USER_VERIFIED = "webauthn_user_verified"
    WEBAUTHN_BACKUP_STATE = "webauthn_backup_state"
    PARENTS_MISSING = "parents_missing"
    CLOCK_BEFORE_PARENT = "clock_before_parent"
    BATCH_SHAPE = "batch_shape"  # an invitation batch that is not one (spec section 3)
    DUPLICATE_ID = "duplicate_id"  # store: another signature of an accepted event


@dataclass(frozen=True)
class Verdict:
    status: Status
    code: Reason = Reason.NONE
    message: str = ""
    missing: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class KeyInfo:
    """A registered key: class (`presence`, `node` or `encryption`) and raw public key bytes."""

    key_class: str
    public_key: bytes


def _invalid(code: Reason, message: str) -> Verdict:
    return Verdict(Status.INVALID, code, message)


VALID = Verdict(Status.VALID)


def check_structure(
    event: Mapping[str, Any],
    known: Mapping[str, Mapping[str, Any]],
    keys: Mapping[str, Sequence[KeyInfo]],
    origins: Collection[str] = (),
    rp_ids: Collection[str] = (),
) -> Verdict:
    """Structural check of spec section 8.

    known:   events already accepted (valid), by id.
    keys:    candidate registered keys by key id, as seen from the event's history.
    origins: the team's `webauthn_origins`, as seen from the event's history.
    rp_ids:  the team's RP IDs (`team.rp_id_added`), as seen from the event's history.
    """
    verdict = _check_self_contained(event)
    if verdict is not None:
        return verdict

    missing = tuple(p for p in event["parents"] if p not in known)
    if missing:
        return Verdict(Status.PENDING, Reason.PARENTS_MISSING, "waiting for parents", missing)

    verdict = _check_signature(event, keys, origins, rp_ids) or _check_invitation(event, known)
    if verdict is not None:
        return verdict

    for parent in event["parents"]:
        if event["clock"]["ms"] < known[parent]["clock"]["ms"]:
            return _invalid(Reason.CLOCK_BEFORE_PARENT, "clock earlier than parent")
    return VALID


def _check_self_contained(event: Mapping[str, Any]) -> Verdict | None:
    """Steps 1 to 3 and the scheme part of step 4: no history needed."""
    if not isinstance(event, Mapping):
        return _invalid(Reason.ENVELOPE_INVALID, "event is not an object")
    for name in REQUIRED_FIELDS:
        if name not in event:
            return _invalid(Reason.MISSING_FIELD, f"missing field {name}")
    if event["format"] != FORMAT:
        return _invalid(Reason.UNKNOWN_FORMAT, "unknown format")
    for name in _OBJECT_FIELDS:
        if not isinstance(event[name], Mapping):
            return _invalid(Reason.ENVELOPE_INVALID, f"envelope invalid: {name} is not an object")
    if not isinstance(event["parents"], list):
        return _invalid(Reason.ENVELOPE_INVALID, "envelope invalid: parents is not a list")

    try:
        if compute_id(event) != event["id"]:
            return _invalid(Reason.ID_MISMATCH, "id does not match canonical body")
    except FormatError as exc:
        return _invalid(Reason.NOT_CANONICAL, str(exc))

    spec = CATALOG.type_spec(event["type"])
    if spec is None:
        return _invalid(Reason.UNKNOWN_TYPE, "unknown type")
    kind = event["actor"].get("kind")
    actor_kind = CATALOG.actor_kinds.get(kind) if isinstance(kind, str) else None
    if actor_kind is None:
        return _invalid(Reason.UNKNOWN_ACTOR_KIND, "unknown actor kind")
    if kind not in spec.actors:
        return _invalid(
            Reason.ACTOR_KIND_NOT_ALLOWED, f"actor kind {kind} not allowed for {event['type']}"
        )
    for name in actor_kind.fields:
        if name not in event["actor"]:
            return _invalid(Reason.ACTOR_FIELD_MISSING, f"actor missing {name}")
    for name in spec.data:
        if name not in event["data"]:
            return _invalid(Reason.DATA_FIELD_MISSING, f"data missing {name}")
    # Exactly one field of each catalog `one_of` group (spec section 8, step 3).
    one_of = one_of_problem(event["type"], event["data"])
    if one_of is not None:
        field_name, why, missing = one_of
        if missing:
            return _invalid(Reason.DATA_FIELD_MISSING, f"data missing {field_name}")
        return _invalid(Reason.DATA_INVALID, f"data invalid: {field_name}: {why}")

    try:
        parse_envelope(event)
    except ValidationError as exc:
        return _invalid(Reason.ENVELOPE_INVALID, "envelope invalid: " + describe(exc))
    parents = event["parents"]
    if parents != sorted(set(parents)):
        return _invalid(Reason.PARENTS_NOT_SORTED, "parents must be sorted and distinct")
    if event["type"] == "organization.created":
        problem = organization_problem(event["team"])
        if problem is not None:
            return _invalid(Reason.ENVELOPE_INVALID, "envelope invalid: team: " + problem)
    try:
        parse_data(event["type"], event["data"])
    except ValidationError as exc:
        return _invalid(Reason.DATA_INVALID, "data invalid: " + describe(exc))
    problem = _public_key_problem(event) or anchor_problem(event["data"])
    if problem is not None:
        return _invalid(Reason.DATA_INVALID, "data invalid: " + problem)

    scheme = event["signature"]["scheme"]
    if scheme not in actor_kind.schemes:
        return _invalid(Reason.SCHEME_NOT_ALLOWED, f"scheme {scheme} not allowed for {kind}")
    if scheme == WEBAUTHN_ES256_BATCH and batch_excluded(event):
        return _invalid(
            Reason.SCHEME_NOT_ALLOWED, f"scheme {scheme} not allowed for {event['type']}"
        )
    return None


def batch_excluded(event: Mapping[str, Any]) -> bool:
    """Events a batch signature never signs (spec section 3, "Batch signatures"): the
    catalog's `batch` is false, or "replicas" and the event carries no `replicates`.
    Access control stays one gesture per event in the log where it is decided, but
    for an invitation batch (`invitation_problem`)."""
    spec = CATALOG.type_spec(event["type"])
    batch = True if spec is None else spec.batch
    if batch == "replicas":
        data = event.get("data")
        return not isinstance(data, Mapping) or "replicates" not in data
    return batch is False


def in_invitation(event: Mapping[str, Any]) -> bool:
    """Whether a batch signs `event` only as part of an invitation batch (spec section 3):
    a type whose catalog `batch` is "invitation" (`person.added`, `role.granted`)
    carrying no `replicates`."""
    spec = CATALOG.type_spec(event["type"])
    data = event.get("data")
    return (
        spec is not None
        and spec.batch == "invitation"
        and isinstance(data, Mapping)
        and "replicates" not in data
    )


def invitation_problem(events: Sequence[Mapping[str, Any]]) -> str | None:
    """Why `events`, the events of one batch, are not an invitation batch, or None when
    they are: exactly one `person.added` and `role.granted` events of that same
    person, of one log, none of them a replica (spec section 3)."""
    added = [e for e in events if e["type"] == "person.added"]
    if len(added) != 1:
        return "an invitation batch holds exactly one person.added"
    person, team = added[0]["data"]["person"], added[0]["team"]
    for event in events:
        if event["type"] not in ("person.added", "role.granted") or not in_invitation(event):
            return f"{event['type']} does not join an invitation batch"
        if event["team"] != team:
            return "an invitation batch is of one log"
        if event["data"]["person"] != person:
            return (
                f"a role.granted of {event['data']['person']} beside the person.added of {person}"
            )
    return None


def _check_invitation(
    event: Mapping[str, Any], known: Mapping[str, Mapping[str, Any]]
) -> Verdict | None:
    """An event of an invitation batch, against the events of its batch it reaches through
    parents that are of the batch (spec section 3): a `person.added` reaches none, a
    `role.granted` reaches the `person.added`, and together they are an invitation
    batch signed with the same assertion. The projection checks the whole batch."""
    signature = event["signature"]
    if signature["scheme"] != WEBAUTHN_ES256_BATCH or not in_invitation(event):
        return None
    batch = set(signature["batch"])
    mates: dict[str, Mapping[str, Any]] = {}
    todo = [p for p in event["parents"] if p in batch]
    while todo:
        found = todo.pop()
        if found not in mates and found in known:
            mates[found] = known[found]
            todo += [p for p in known[found]["parents"] if p in batch]
    if event["type"] == "person.added":
        if mates:
            return _invalid(
                Reason.BATCH_SHAPE, "the person.added of an invitation batch is its first event"
            )
        return None
    if not any(m["type"] == "person.added" for m in mates.values()):
        return _invalid(
            Reason.BATCH_SHAPE,
            "a role.granted of an invitation batch has the batch's person.added in its history",
        )
    if any(m["signature"] != signature for m in mates.values()):
        return _invalid(Reason.BATCH_SHAPE, "an invitation batch is signed with one assertion")
    problem = invitation_problem([*mates.values(), event])
    return None if problem is None else _invalid(Reason.BATCH_SHAPE, problem)


def _public_key_problem(event: Mapping[str, Any]) -> str | None:
    """Registered public keys must decode to the length of their key class."""
    data = event["data"]
    if event["type"] in GENESIS:
        key_class, encoded, where = "presence", data["initial_key"]["public_key"], "initial_key"
    elif event["type"] == "key.registered":
        key_class, encoded, where = data["key_class"], data["public_key"], "public_key"
    else:
        return None
    try:
        raw = b64url_decode(encoded)
    except ValueError:
        return f"{where}: not base64url"
    if len(raw) != _KEY_LENGTHS[key_class]:
        return f"{where}: wrong length for a {key_class} key"
    try:
        public_key_for(key_class, raw)
    except ValueError:
        return f"{where}: not a valid {key_class} key"
    return None


def origins_declared_by(event: Mapping[str, Any]) -> list[str]:
    """WebAuthn origins an event adds to its log: `team.created`, `organization.created`
    or `team.origin_added`."""
    if event["type"] in GENESIS:
        return list(event["data"]["webauthn_origins"])
    if event["type"] == "team.origin_added":
        return [event["data"]["origin"]]
    return []


def rp_ids_declared_by(event: Mapping[str, Any]) -> list[str]:
    """RP IDs an event adds to its log: `team.rp_id_added`."""
    if event["type"] == "team.rp_id_added":
        return [event["data"]["rp_id"]]
    return []


def keys_declared_by(event: Mapping[str, Any]) -> dict[str, KeyInfo]:
    """Keys an event registers: the first event of a log (initial key) or
    `key.registered`."""
    data = event["data"]
    if event["type"] in GENESIS:
        initial = data["initial_key"]
        return {initial["key"]: KeyInfo("presence", b64url_decode(initial["public_key"]))}
    if event["type"] == "key.registered":
        return {data["key"]: KeyInfo(data["key_class"], b64url_decode(data["public_key"]))}
    return {}


def _check_signature(
    event: Mapping[str, Any],
    keys: Mapping[str, Sequence[KeyInfo]],
    origins: Collection[str],
    rp_ids: Collection[str] = (),
) -> Verdict | None:
    """Step 4 after the scheme: key registered, key class, signature."""
    kind = event["actor"]["kind"]
    signature = event["signature"]
    candidates = list(keys.get(signature["key"], ()))
    if event["type"] in GENESIS:
        # The first event of a log is signed by the key it registers (spec section 4).
        candidates += [k for k_id, k in keys_declared_by(event).items() if k_id == signature["key"]]
        origins = list(origins) + origins_declared_by(event)
    if not candidates:
        return _invalid(Reason.UNKNOWN_KEY, "unknown key")
    key_class = CATALOG.actor_kinds[kind].key_class
    matching = [k for k in candidates if k.key_class == key_class]
    if not matching:
        return _invalid(
            Reason.KEY_CLASS_MISMATCH,
            f"key class {candidates[0].key_class} cannot sign {kind} events",
        )
    if signature["scheme"] == ED25519:
        if any(verify_ed25519(event, ed25519_public_key(k.public_key)) for k in matching):
            return None
        return _invalid(Reason.BAD_SIGNATURE, "bad signature")
    assert signature["scheme"] in WEBAUTHN_SCHEMES
    failure = None
    for k in matching:
        failure = verify_webauthn_es256(event, p256_public_key(k.public_key), origins, rp_ids)
        if failure is None:
            return None
    assert failure is not None
    return _invalid(Reason(failure.code), failure.message)
