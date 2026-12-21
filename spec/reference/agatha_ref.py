"""Reference implementation of the Agatha event format (agatha/v0).

Scope: canonical serialization, event id, ed25519 signing, hybrid logical
clock, structural validation, deterministic ordering and the separable content
format (blobs, scope key wrapping, wrap records). It is the source of the test
vectors in spec/vectors; any other implementation must reproduce them.

Batch signatures (`webauthn-es256-batch`) are covered as far as the event
carries them: the signed message, the `batch` list of step 3, the types a
batch never signs and the parents of an invitation batch's events.

Lists of proposals (section 6) are covered by step 3: a type's catalog
`one_of` groups and the form of `proposals`.

Not covered here: webauthn-es256 verification, the type checks of step 3
beyond `parents`, rules, the organization fields of section 6 ("Organizations
and projects"), a task's `implements` and changes, the `tasks` and `basis` of
queue events, a merge's `merged_at` and `changed_files`, a review's
`reviewer`, and the optional fields of anchors (payload types, enums, anchors'
required fields, repo, tool, scope, key lengths), authority checks (roles in
causal history) and the state projection.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.exceptions import InvalidSignature

FORMAT = "agatha/v0"
ID_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")
MAX_SAFE_INT = 2**53 - 1
CATALOG = json.loads(
    (Path(__file__).resolve().parent.parent / "schemas" / "catalog.json").read_text()
)


class FormatError(ValueError):
    """The value cannot be represented in agatha/v0."""


# --------------------------------------------------------------------------
# Canonical serialization (RFC 8785 restricted to the agatha/v0 subset)
# --------------------------------------------------------------------------

def _check_value(value, path: str = "$") -> None:
    if value is None:
        raise FormatError(f"{path}: null is not allowed; omit the field")
    if isinstance(value, bool):
        return
    if isinstance(value, int):
        if not -MAX_SAFE_INT <= value <= MAX_SAFE_INT:
            raise FormatError(f"{path}: integer out of safe range")
        return
    if isinstance(value, float):
        raise FormatError(f"{path}: non-integer numbers are not allowed")
    if isinstance(value, str):
        if unicodedata.normalize("NFC", value) != value:
            raise FormatError(f"{path}: text is not NFC")
        return
    if isinstance(value, list):
        for i, item in enumerate(value):
            _check_value(item, f"{path}[{i}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise FormatError(f"{path}: keys must be text")
            if unicodedata.normalize("NFC", key) != key:
                raise FormatError(f"{path}.{key}: key is not NFC")
            _check_value(item, f"{path}.{key}")
        return
    raise FormatError(f"{path}: unsupported type {type(value).__name__}")


def _utf16_key(text: str) -> bytes:
    # RFC 8785 sorts object keys by their UTF-16 code units.
    return text.encode("utf-16-be")


def _serialize(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        # json.dumps with ensure_ascii=False matches ECMAScript escaping:
        # short escapes for \b \f \n \r \t, \u00xx (lowercase) for other
        # control characters, everything else literal.
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(_serialize(v) for v in value) + "]"
    if isinstance(value, dict):
        items = sorted(value.items(), key=lambda kv: _utf16_key(kv[0]))
        return "{" + ",".join(_serialize(k) + ":" + _serialize(v) for k, v in items) + "}"
    raise FormatError(f"unsupported type {type(value).__name__}")


def canonical_bytes(value) -> bytes:
    """Canonical UTF-8 bytes of any agatha/v0 value."""
    _check_value(value)
    return _serialize(value).encode("utf-8")


# --------------------------------------------------------------------------
# Identifier and signature
# --------------------------------------------------------------------------

def body(event: dict) -> dict:
    return {k: v for k, v in event.items() if k not in ("id", "signature")}


def compute_id(event: dict) -> str:
    return "sha256:" + hashlib.sha256(canonical_bytes(body(event))).hexdigest()


def signed_message(event_id: str) -> bytes:
    return (FORMAT + ":" + event_id).encode("utf-8")


# --------------------------------------------------------------------------
# Batch signatures (section 3, "Batch signatures")
# --------------------------------------------------------------------------

BATCH_SCHEME = "webauthn-es256-batch"
BATCH_MIN = 2
BATCH_MAX = 32


def batch_message(batch: list[str]) -> bytes:
    """M_B = "agatha/v0:batch:" + the batch's ids joined by commas, UTF-8 encoded."""
    return (FORMAT + ":batch:" + ",".join(batch)).encode("utf-8")


def batch_problem(event: dict) -> str | None:
    """Why the signature's `batch` does not fit the event (step 3), or None.

    `batch` is present exactly when the scheme is webauthn-es256-batch: sorted event
    ids without repeats, BATCH_MIN to BATCH_MAX of them, the event's own id among them.
    """
    sig = event["signature"]
    if sig.get("scheme") != BATCH_SCHEME:
        return None if "batch" not in sig else f"signature.batch: only with {BATCH_SCHEME}"
    batch = sig.get("batch")
    if batch is None:
        return f"signature.batch: required with {BATCH_SCHEME}"
    if not isinstance(batch, list) or not all(
            isinstance(i, str) and ID_PATTERN.fullmatch(i) for i in batch):
        return "signature.batch: must be a list of event ids"
    if batch != sorted(set(batch)):
        return "signature.batch: must be sorted and without repeats"
    if not BATCH_MIN <= len(batch) <= BATCH_MAX:
        return f"signature.batch: must hold {BATCH_MIN} to {BATCH_MAX} event ids"
    if event["id"] not in batch:
        return "signature.batch: must hold the event's id"
    return None


# The first event of a log: a team log (a project) or an organization log (section 9).
GENESIS = ("team.created", "organization.created")


def batch_excluded(event: dict) -> bool:
    """Events a batch never signs (catalog `batch`): `false` never, `"replicas"` only
    with `replicates`; access control stays one gesture per event where it is decided."""
    batch = CATALOG["types"].get(event["type"], {}).get("batch", True)
    if batch == "replicas":
        return "replicates" not in event["data"]
    return batch is False


def in_invitation(event: dict) -> bool:
    """A `person.added` or `role.granted` (catalog `batch` "invitation") that is no replica:
    a batch signs it only in an invitation batch."""
    batch = CATALOG["types"].get(event["type"], {}).get("batch", True)
    return batch == "invitation" and "replicates" not in event["data"]


def invitation_problem(events: list) -> str | None:
    """Why the events of one batch are not an invitation batch (section 3), or None:
    exactly one person.added and role.granted events of that person, of one log, no
    replica among them."""
    added = [e for e in events if e["type"] == "person.added"]
    if len(added) != 1:
        return "an invitation batch holds exactly one person.added"
    for e in events:
        if not in_invitation(e) or e["team"] != added[0]["team"] \
                or e["data"]["person"] != added[0]["data"]["person"]:
            return "not an invitation batch"
    return None


def invitation_mates_problem(event: dict, known: dict) -> str | None:
    """An event of an invitation batch against the events of its batch it reaches through
    parents of the batch: a person.added reaches none; a role.granted reaches the
    person.added, all signed with the same assertion, together an invitation batch."""
    sig = event["signature"]
    if sig["scheme"] != BATCH_SCHEME or not in_invitation(event):
        return None
    mates, todo = {}, [p for p in event["parents"] if p in sig["batch"]]
    while todo:
        found = todo.pop()
        if found not in mates and found in known:
            mates[found] = known[found]
            todo += [p for p in known[found]["parents"] if p in sig["batch"]]
    if event["type"] == "person.added":
        return "batch_shape" if mates else None
    if not any(m["type"] == "person.added" for m in mates.values()) \
            or any(m["signature"] != sig for m in mates.values()) \
            or invitation_problem([*mates.values(), event]) is not None:
        return "batch_shape"
    return None


def sign_ed25519(event: dict, private_key: Ed25519PrivateKey, key_id: str) -> dict:
    """Return a copy of the event with id and ed25519 signature set."""
    out = body(event)
    out["id"] = compute_id(out)
    sig = private_key.sign(signed_message(out["id"]))
    out["signature"] = {"scheme": "ed25519", "key": key_id, "value": b64url(sig)}
    return out


def verify_ed25519(event: dict, public_key: Ed25519PublicKey) -> bool:
    try:
        public_key.verify(b64url_decode(event["signature"]["value"]), signed_message(event["id"]))
        return True
    except (InvalidSignature, KeyError, ValueError):
        return False


def b64url(raw: bytes) -> str:
    import base64
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    import base64
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


# --------------------------------------------------------------------------
# Hybrid logical clock
# --------------------------------------------------------------------------

def next_clock(wall_ms: int, parent_clocks: list[dict], node: str) -> dict:
    """Clock for a new event given local wall time and the parents' clocks."""
    max_parent = max((p["ms"] for p in parent_clocks), default=0)
    ms = max(wall_ms, max_parent)
    if parent_clocks and ms == max_parent:
        c = max(p["c"] for p in parent_clocks if p["ms"] == max_parent) + 1
    else:
        c = 0
    return {"ms": ms, "c": c, "node": node}


# --------------------------------------------------------------------------
# Structural validation
# --------------------------------------------------------------------------

@dataclass
class Verdict:
    status: str  # "valid" | "invalid" | "pending"
    reason: str = ""
    missing: list[str] = field(default_factory=list)


def _ancestors(event: dict, known: dict[str, dict]) -> list[str]:
    """Ids of the known events reachable from `event` through `parents`."""
    seen: set[str] = set()
    stack = list(event["parents"])
    while stack:
        current = stack.pop()
        if current in seen or current not in known:
            continue
        seen.add(current)
        stack.extend(known[current]["parents"])
    return sorted(seen)


def history_keys(event: dict, known: dict[str, dict]) -> dict[str, dict]:
    """Keys registered in the event's causal history, and by the event itself if it is
    `team.created` or `organization.created` (section 8, step 4). Same shape as the
    `keys` of check_structure; presence keys carry raw bytes, since webauthn-es256 is not
    verified here."""
    sources = [known[i] for i in _ancestors(event, known)]
    if event["type"] in GENESIS:
        sources.append(event)
    out: dict[str, dict] = {}
    for source in sources:
        data = source["data"]
        if source["type"] in GENESIS:
            initial = data["initial_key"]
            key_id, key_class, encoded = initial["key"], "presence", initial["public_key"]
        elif source["type"] == "key.registered":
            key_id, key_class, encoded = data["key"], data["key_class"], data["public_key"]
        else:
            continue
        raw = b64url_decode(encoded)
        public_key = Ed25519PublicKey.from_public_bytes(raw) if key_class == "node" else raw
        out[key_id] = {"key_class": key_class, "public_key": public_key}
    return out


def check_structure(event: dict, known: dict[str, dict], keys: dict[str, dict]) -> Verdict:
    """Structural control of section 8.

    known: events already accepted, by id.
    keys:  keys registered outside `known`, by key id: {"key_class", "public_key":
           Ed25519PublicKey}. Keys registered by known ancestors are added.
    """
    required = ["format", "id", "team", "type", "actor", "clock", "parents", "data", "signature"]
    for name in required:
        if name not in event:
            return Verdict("invalid", f"missing field {name}")
    if event["format"] != FORMAT:
        return Verdict("invalid", "unknown format")
    try:
        if compute_id(event) != event["id"]:
            return Verdict("invalid", "id does not match canonical body")
    except FormatError as exc:
        return Verdict("invalid", str(exc))

    spec = CATALOG["types"].get(event["type"])
    if spec is None:
        return Verdict("invalid", "unknown type")
    kind = event["actor"].get("kind")
    if kind not in CATALOG["actor_kinds"]:
        return Verdict("invalid", "unknown actor kind")
    if kind not in spec["actors"]:
        return Verdict("invalid", f"actor kind {kind} not allowed for {event['type']}")
    for name in CATALOG["actor_kinds"][kind]["fields"]:
        if name not in event["actor"]:
            return Verdict("invalid", f"actor missing {name}")
    for name in spec["data"]:
        if name not in event["data"]:
            return Verdict("invalid", f"data missing {name}")
    for group in spec.get("one_of", ()):
        present = [name for name in group if name in event["data"]]
        if not present:
            return Verdict("invalid", f"data missing {group[0]}")
        if len(present) > 1:
            return Verdict("invalid", f"data invalid: {present[0]}: only one of {', '.join(group)}")
    problem = batch_problem(event)
    if problem is not None:
        return Verdict("invalid", "envelope invalid: " + problem)
    if event["parents"] != sorted(set(event["parents"])):
        return Verdict("invalid", "parents must be sorted and distinct")
    problem = organization_problem(event["team"]) if event["type"] == "organization.created" else None
    if problem is not None:
        return Verdict("invalid", "envelope invalid: team: " + problem)
    problem = (rules_problem(event) or organizations_problem(event) or task_problem(event) or queue_problem(event)
               or proposals_problem(event) or delivery_problem(event) or anchors_problem(event))
    if problem is not None:
        return Verdict("invalid", "data invalid: " + problem)

    sig = event["signature"]
    allowed_schemes = CATALOG["actor_kinds"][kind]["schemes"]
    if sig.get("scheme") not in allowed_schemes:
        return Verdict("invalid", f"scheme {sig.get('scheme')} not allowed for {kind}")
    if sig["scheme"] == BATCH_SCHEME and batch_excluded(event):
        return Verdict("invalid", f"scheme {BATCH_SCHEME} not allowed for {event['type']}")

    # Key, signature and clock need the causal history: wait for missing parents.
    missing = [p for p in event["parents"] if p not in known]
    if missing:
        return Verdict("pending", "waiting for parents", missing)
    key = {**keys, **history_keys(event, known)}.get(sig.get("key"))
    if key is None:
        return Verdict("invalid", "unknown key")
    if key["key_class"] != CATALOG["actor_kinds"][kind]["key_class"]:
        return Verdict("invalid", f"key class {key['key_class']} cannot sign {kind} events")
    if sig["scheme"] == "ed25519" and not verify_ed25519(event, key["public_key"]):
        return Verdict("invalid", "bad signature")
    problem = invitation_mates_problem(event, known)
    if problem is not None:
        return Verdict("invalid", problem)

    for p in event["parents"]:
        if event["clock"]["ms"] < known[p]["clock"]["ms"]:
            return Verdict("invalid", "clock earlier than parent")
    return Verdict("valid")


# --------------------------------------------------------------------------
# Rules (section 8, "Rules"): the fields of the known kinds
# --------------------------------------------------------------------------

def _text(value) -> bool:
    return isinstance(value, str) and value != ""


def _one_of(allowed):
    return (lambda value: isinstance(value, str) and value in allowed,
            "one of " + ", ".join(allowed))


_EVIDENCE_KINDS = CATALOG["enums"]["evidence.kind"]
_LEVELS = CATALOG["enums"]["analysis.level"]
_METRICS = ["new", *_LEVELS, *(f"new.{level}" for level in _LEVELS)]
RULE_FIELDS = {
    "from": (_text, "a non-empty string"),
    "to": (_text, "a non-empty string"),
    "via": (_text, "a non-empty string"),
    "order": (lambda v: isinstance(v, list) and bool(v) and all(_text(x) for x in v),
              "a non-empty list of non-empty strings"),
    "evidence_kind": _one_of(_EVIDENCE_KINDS),
    "result": (_text, "a non-empty string"),
    "source": (_text, "a non-empty string"),
    "metric": _one_of(_METRICS),
    "op": _one_of(CATALOG["enums"]["rule.op"]),
    "value": (lambda v: isinstance(v, int) and not isinstance(v, bool), "an integer"),
    "workflow": (_text, "a non-empty string"),
}


def rule_problem(rule) -> str | None:
    """Why a rule is malformed, or None. An unknown kind is not checked."""
    if not isinstance(rule, dict):
        return "must be an object"
    if not _text(rule.get("kind")):
        return "kind must be a non-empty string"
    for name in CATALOG["rules"].get(rule["kind"], []):
        if name not in rule:
            return f"{name} is missing"
        check, required = RULE_FIELDS[name]
        if not check(rule[name]):
            return f"{name} must be {required}"
    for name in CATALOG["rules_optional"].get(rule["kind"], []):
        check, required = RULE_FIELDS[name]
        if name in rule and not check(rule[name]):
            return f"{name} must be {required}"
    return None


def rules_problem(event: dict) -> str | None:
    """`where: problem` for a rule a `rule.defined` or `decision.proposed` carries, or
    for the `returns_to` of a decision.

    A decision carries `data.rule`, the same whatever the choice, or a `rule` on
    alternatives given as objects; never both. A return's `returns_to` is an event id.
    """
    data = event["data"]
    if event["type"] not in ("rule.defined", "decision.proposed"):
        return None
    if "rule" in data:
        problem = rule_problem(data["rule"])
        if problem is not None:
            return "rule: " + problem
    if event["type"] == "decision.proposed" and "returns_to" in data:
        # A return names the decision it goes back to (section 6, "Returns").
        returns_to = data["returns_to"]
        if not isinstance(returns_to, str) or not ID_PATTERN.fullmatch(returns_to):
            return "returns_to: must be an event id"
    if event["type"] == "decision.proposed" and isinstance(data["alternatives"], list):
        for n, alternative in enumerate(data["alternatives"]):
            if not isinstance(alternative, dict) or "rule" not in alternative:
                continue
            if "rule" in data:
                return f"alternatives.{n}.rule: not with data.rule, the rule of every alternative"
            problem = rule_problem(alternative["rule"])
            if problem is not None:
                return f"alternatives.{n}.rule: {problem}"
    return None


# --------------------------------------------------------------------------
# Tasks (section 6, "Tasks"): `implements` and the changes of `task.updated`
# --------------------------------------------------------------------------

TASK_CHANGES = ("title", "implements")


def implements_problem(value) -> str | None:
    """Why `implements` is malformed, or None: a sorted list of event ids, no repeats."""
    if not isinstance(value, list) or not all(
            isinstance(i, str) and ID_PATTERN.fullmatch(i) for i in value):
        return "must be a list of event ids"
    if value != sorted(set(value)):
        return "must be sorted and without repeats"
    return None


def changes_problem(changes) -> str | None:
    """Why `task.updated.changes` is malformed, or None: a closed object with an
    optional `title` (a non-empty string) and an optional `implements`."""
    if not isinstance(changes, dict):
        return "must be an object"
    for name in sorted(changes):
        if name not in TASK_CHANGES:
            return f"unknown field {name}"
    if "title" in changes and not _text(changes["title"]):
        return "title must be a non-empty string"
    if "implements" in changes:
        problem = implements_problem(changes["implements"])
        if problem is not None:
            return f"implements {problem}"
    return None


def task_problem(event: dict) -> str | None:
    """`where: problem` for the `implements` of a task or its proposal, or the `changes`
    of a `task.updated`."""
    data = event["data"]
    if event["type"] in ("task.proposed", "task.created") and "implements" in data:
        problem = implements_problem(data["implements"])
        if problem is not None:
            return "implements: " + problem
    if event["type"] == "task.updated":
        problem = changes_problem(data["changes"])
        if problem is not None:
            return "changes: " + problem
    return None


# --------------------------------------------------------------------------
# Queues (section 6, "Queues"): `tasks` and `basis`
# --------------------------------------------------------------------------

def _event_ids(value) -> bool:
    return isinstance(value, list) and all(
        isinstance(i, str) and ID_PATTERN.fullmatch(i) for i in value)


def queue_problem(event: dict) -> str | None:
    """`where: problem` for the `tasks` of a queue event or the `basis` of a proposal."""
    data = event["data"]
    if event["type"] not in ("queue.proposed", "queue.confirmed"):
        return None
    tasks = data["tasks"]
    if not _event_ids(tasks):
        return "tasks: must be a list of event ids"
    if len(set(tasks)) != len(tasks):
        return "tasks: must be without repeats"
    if event["type"] == "queue.confirmed":
        return None
    basis = data["basis"]
    if not isinstance(basis, dict):
        return "basis: must be an object"
    if not _text(basis.get("algorithm")):
        return "basis: algorithm must be a non-empty string"
    events = basis.get("events")
    if not _event_ids(events) or not events:
        return "basis: events must be a non-empty list of event ids"
    if events != sorted(set(events)):
        return "basis: events must be sorted and without repeats"
    return None


# --------------------------------------------------------------------------
# Lists of proposals (section 6, "Lists of proposals")
# --------------------------------------------------------------------------

PROPOSALS_MIN = 2
PROPOSALS_MAX = 256


def proposals_problem(event: dict) -> str | None:
    """`proposals: problem` for the list of a confirmation or a dismissal: event ids,
    sorted, without repeats, PROPOSALS_MIN to PROPOSALS_MAX of them."""
    proposals = event["data"].get("proposals")
    if proposals is None or event["type"] not in ("dependency.confirmed", "proposal.dismissed"):
        return None
    if not _event_ids(proposals):
        return "proposals: must be a list of event ids"
    if proposals != sorted(set(proposals)):
        return "proposals: must be sorted and without repeats"
    if not PROPOSALS_MIN <= len(proposals) <= PROPOSALS_MAX:
        return f"proposals: must hold {PROPOSALS_MIN} to {PROPOSALS_MAX} event ids"
    return None


# --------------------------------------------------------------------------
# Merges and reviews (section 6, "Merge time" and "Review evidence")
# --------------------------------------------------------------------------

# --------------------------------------------------------------------------
# Organizations and projects (section 6, "Organizations and projects")
# --------------------------------------------------------------------------

ORGANIZATION_PATTERN = re.compile(CATALOG["organization_pattern"])
REPLICATED = ("person.added", "key.registered", "key.revoked", "role.granted", "role.revoked")


def organization_problem(value) -> str | None:
    """Why an organization id is malformed, or None."""
    if isinstance(value, str) and ORGANIZATION_PATTERN.fullmatch(value):
        return None
    return "must be org_ followed by lowercase letters, digits, _ or -"


def _event_id_problem(value) -> str | None:
    return None if isinstance(value, str) and ID_PATTERN.fullmatch(value) else "must be an event id"


def repos_problem(value) -> str | None:
    """Why a project's `repos` are malformed, or None (the form of each repo is not
    checked here)."""
    if not isinstance(value, list) or not value or not all(_text(r) for r in value):
        return "must be a non-empty list of repos"
    if value != sorted(set(value)):
        return "must be sorted and without repeats"
    return None


def replicates_problem(value) -> str | None:
    """Why `replicates` is malformed, or None: exactly `organization` and `event`."""
    if not isinstance(value, dict) or sorted(value) != ["event", "organization"]:
        return "must be an object with exactly organization and event"
    problem = organization_problem(value["organization"])
    if problem is not None:
        return "organization " + problem
    problem = _event_id_problem(value["event"])
    return None if problem is None else "event " + problem


def organizations_problem(event: dict) -> str | None:
    """`where: problem` for the organization, project event, repos or replicated event
    an event names."""
    data, type_ = event["data"], event["type"]
    checks = []
    if type_ in ("team.created", "team.organization_set"):
        if "organization" in data or type_ == "team.organization_set":
            checks.append(("organization", organization_problem))
        if "project_event" in data or type_ == "team.organization_set":
            checks.append(("project_event", _event_id_problem))
    if type_ == "project.created":
        checks.append(("repos", repos_problem))
    if type_ in REPLICATED and "replicates" in data:
        checks.append(("replicates", replicates_problem))
    for name, problem_of in checks:
        problem = problem_of(data[name])
        if problem is not None:
            return f"{name}: {problem}"
    return None


MERGED_AT = re.compile(r"(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})Z")


def _days_in_month(year: int, month: int) -> int:
    if month == 2:
        return 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28
    return 30 if month in (4, 6, 9, 11) else 31


def merged_at_problem(value) -> str | None:
    """Why a `merged_at` is malformed, or None: `YYYY-MM-DDTHH:MM:SSZ`, a real date."""
    match = MERGED_AT.fullmatch(value) if isinstance(value, str) else None
    if match is not None:
        year, month, day, hour, minute, second = map(int, match.groups())
        if (1 <= month <= 12 and 1 <= day <= _days_in_month(year, month)
                and hour <= 23 and minute <= 59 and second <= 59):
            return None
    return "must be a UTC time YYYY-MM-DDTHH:MM:SSZ"


# An origin as a WebAuthn client serializes it: scheme, lowercase host, optional port.
ORIGIN_PATTERN = re.compile(r"https?://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]{1,5})?")


def origin_problem(origin) -> str | None:
    """`team.origin_added.origin` (section 6, "Team origins")."""
    match = ORIGIN_PATTERN.fullmatch(origin) if isinstance(origin, str) else None
    if match is None or (match.group(2) is not None and int(match.group(2)[1:]) > 65535):
        return "must be http:// or https://, a lowercase host and an optional port"
    return None


# A relying party ID: a lowercase domain name of two labels or more, no scheme or port.
RP_ID_PATTERN = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")


def rp_id_problem(rp_id) -> str | None:
    """`team.rp_id_added.rp_id` (section 6, "Team RP IDs")."""
    if not isinstance(rp_id, str) or len(rp_id) > 253 or RP_ID_PATTERN.fullmatch(rp_id) is None:
        return "must be a lowercase domain name with at least two labels, no scheme or port"
    return None


def delivery_problem(event: dict) -> str | None:
    """`where: problem` for a merge's `merged_at` or `changed_files`, an evidence's
    `reviewer`, or an added origin."""
    data = event["data"]
    if event["type"] == "delivery.observed" and "merged_at" in data:
        problem = merged_at_problem(data["merged_at"])
        if problem is not None:
            return "merged_at: " + problem
    if event["type"] == "delivery.observed" and "changed_files" in data:
        count = data["changed_files"]
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            return "changed_files: must be an integer of at least 0"
    if event["type"] == "team.origin_added":
        problem = origin_problem(data["origin"])
        if problem is not None:
            return "origin: " + problem
    if event["type"] == "team.rp_id_added":
        problem = rp_id_problem(data["rp_id"])
        if problem is not None:
            return "rp_id: " + problem
    if event["type"] == "evidence.recorded" and "reviewer" in data:
        if not _text(data["reviewer"]):
            return "reviewer: must be a non-empty string"
    return None


# --------------------------------------------------------------------------
# Anchors (section 7): the optional fields of their kind
# --------------------------------------------------------------------------

ANCHOR_FIELDS = {
    "line": (lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 1,
             "an integer of at least 1"),
}


def anchors_problem(event: dict) -> str | None:
    """`where: problem` for an anchor in `data.anchors` or `data.refs` whose optional
    field (catalog `anchors_optional`) has the wrong type."""
    for name in ("anchors", "refs"):
        found = event["data"].get(name)
        if not isinstance(found, list):
            continue
        for n, anchor in enumerate(found):
            if not isinstance(anchor, dict) or not isinstance(anchor.get("kind"), str):
                continue
            for field_name in CATALOG["anchors_optional"].get(anchor["kind"], []):
                check, required = ANCHOR_FIELDS[field_name]
                if field_name in anchor and not check(anchor[field_name]):
                    return f"{name}.{n}: {field_name} must be {required}"
    return None


# --------------------------------------------------------------------------
# Deterministic order
# --------------------------------------------------------------------------

def order(events: list[dict]) -> list[str]:
    """Topological order over parents; ties broken by (clock.ms, clock.c, id)."""
    import heapq

    by_id = {e["id"]: e for e in events}
    children: dict[str, list[str]] = {i: [] for i in by_id}
    indegree = {i: 0 for i in by_id}
    for e in events:
        for p in e["parents"]:
            if p in by_id:
                children[p].append(e["id"])
                indegree[e["id"]] += 1

    def key(i: str):
        c = by_id[i]["clock"]
        return (c["ms"], c["c"], i)

    ready = [key(i) for i, d in indegree.items() if d == 0]
    heapq.heapify(ready)
    out: list[str] = []
    while ready:
        _, _, current = heapq.heappop(ready)
        out.append(current)
        for child in children[current]:
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, key(child))
    if len(out) != len(events):
        raise FormatError("cycle in parents")
    return out


def event_path(event_id: str) -> str:
    """Storage path inside the team log repo (section 10)."""
    digest = event_id.removeprefix("sha256:")
    return f"events/{digest[:2]}/{digest}.json"


# --------------------------------------------------------------------------
# Separable content (sections 3 and 9)
# --------------------------------------------------------------------------
#
# Content blobs: AES-256-GCM under the scope key. Scope keys are wrapped for
# each reader's `encryption` key with HPKE (RFC 9180), base mode, single-shot,
# suite DHKEM(X25519, HKDF-SHA256) / HKDF-SHA256 / AES-256-GCM. HPKE is written
# out here (instead of calling a library) so that a fixed ephemeral key gives
# reproducible vectors; the vector tests also open the result with the
# `cryptography` HPKE implementation.

import hmac  # noqa: E402

from cryptography.hazmat.primitives.asymmetric.x25519 import (  # noqa: E402
    X25519PrivateKey,
    X25519PublicKey,
)
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

CONTENT_CIPHER = "aes-256-gcm"
NONCE_LENGTH = 12
KEY_SCOPE_PREFIX = "ks_"


def content_aad(team: str, key_scope: str) -> bytes:
    return f"{FORMAT}:content:{team}:{key_scope}".encode("utf-8")


def blob_hash(blob: bytes) -> str:
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def encrypt_content(scope_key: bytes, team: str, key_scope: str, plaintext: dict,
                    nonce: bytes) -> tuple[bytes, dict]:
    """Blob (nonce || ciphertext || tag) and the event's `content` object."""
    sealed = AESGCM(scope_key).encrypt(nonce, canonical_bytes(plaintext),
                                       content_aad(team, key_scope))
    blob = nonce + sealed
    return blob, {"hash": blob_hash(blob), "cipher": CONTENT_CIPHER, "key_scope": key_scope}


def decrypt_content(scope_key: bytes, team: str, content: dict, blob: bytes) -> dict:
    """Plaintext object of a blob. Raises ValueError (hash, cipher) or InvalidTag."""
    if blob_hash(blob) != content["hash"]:
        raise ValueError("blob does not match content.hash")
    if content["cipher"] != CONTENT_CIPHER:
        raise ValueError("unknown cipher")
    plain = AESGCM(scope_key).decrypt(blob[:NONCE_LENGTH], blob[NONCE_LENGTH:],
                                      content_aad(team, content["key_scope"]))
    return json.loads(plain.decode("utf-8"))


def blob_path(key_scope: str, hash_: str) -> str:
    """Path of a blob on the `content` branch (section 9)."""
    return f"scopes/{key_scope}/blobs/{hash_.removeprefix('sha256:')}"


def wrap_path(key_scope: str, recipient: str) -> str:
    """Path of a wrap record on the `content` branch (section 9)."""
    return f"scopes/{key_scope}/wraps/{recipient}.json"


# HPKE identifiers (RFC 9180, section 7).
KEM_X25519_SHA256 = 0x0020
KDF_HKDF_SHA256 = 0x0001
AEAD_AES_256_GCM = 0x0002
_KEM_SUITE = b"KEM" + KEM_X25519_SHA256.to_bytes(2, "big")
_HPKE_SUITE = (b"HPKE" + KEM_X25519_SHA256.to_bytes(2, "big")
               + KDF_HKDF_SHA256.to_bytes(2, "big") + AEAD_AES_256_GCM.to_bytes(2, "big"))


def _extract(salt: bytes, ikm: bytes) -> bytes:
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def _expand(prk: bytes, info: bytes, length: int) -> bytes:
    out, block, counter = b"", b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        out += block
        counter += 1
    return out[:length]


def _labeled_extract(suite: bytes, salt: bytes, label: bytes, ikm: bytes) -> bytes:
    return _extract(salt, b"HPKE-v1" + suite + label + ikm)


def _labeled_expand(suite: bytes, prk: bytes, label: bytes, info: bytes, length: int) -> bytes:
    return _expand(prk, length.to_bytes(2, "big") + b"HPKE-v1" + suite + label + info, length)


def _hpke_key_and_nonce(dh: bytes, enc: bytes, recipient_public: bytes,
                        info: bytes) -> tuple[bytes, bytes]:
    # DHKEM ExtractAndExpand, then the base-mode key schedule (psk and psk_id empty).
    eae_prk = _labeled_extract(_KEM_SUITE, b"", b"eae_prk", dh)
    shared = _labeled_expand(_KEM_SUITE, eae_prk, b"shared_secret", enc + recipient_public, 32)
    psk_id_hash = _labeled_extract(_HPKE_SUITE, b"", b"psk_id_hash", b"")
    info_hash = _labeled_extract(_HPKE_SUITE, b"", b"info_hash", info)
    context = b"\x00" + psk_id_hash + info_hash
    secret = _labeled_extract(_HPKE_SUITE, shared, b"secret", b"")
    return (_labeled_expand(_HPKE_SUITE, secret, b"key", context, 32),
            _labeled_expand(_HPKE_SUITE, secret, b"base_nonce", context, NONCE_LENGTH))


def hpke_seal(recipient_public: bytes, info: bytes, plaintext: bytes,
              ephemeral: X25519PrivateKey) -> bytes:
    """enc || ciphertext, sealed to a raw X25519 public key with a given ephemeral key."""
    enc = ephemeral.public_key().public_bytes_raw()
    dh = ephemeral.exchange(X25519PublicKey.from_public_bytes(recipient_public))
    key, nonce = _hpke_key_and_nonce(dh, enc, recipient_public, info)
    return enc + AESGCM(key).encrypt(nonce, plaintext, b"")


def hpke_open(recipient: X25519PrivateKey, info: bytes, sealed: bytes) -> bytes:
    enc, ciphertext = sealed[:32], sealed[32:]
    dh = recipient.exchange(X25519PublicKey.from_public_bytes(enc))
    key, nonce = _hpke_key_and_nonce(dh, enc, recipient.public_key().public_bytes_raw(), info)
    return AESGCM(key).decrypt(nonce, ciphertext, b"")


def wrap_info(team: str, scope: str, key_scope: str, recipient: str) -> bytes:
    return f"{FORMAT}:scope-key:{team}:{scope}:{key_scope}:{recipient}".encode("utf-8")


def wrap_message(record: dict) -> bytes:
    """Signed message of a wrap record: distinct from an event's `agatha/v0:<id>`."""
    digest = hashlib.sha256(canonical_bytes(body(record))).hexdigest()
    return f"{FORMAT}:wrap:sha256:{digest}".encode("utf-8")


def sign_wrap_record(record: dict, private_key: Ed25519PrivateKey, key_id: str) -> dict:
    out = body(record)
    sig = private_key.sign(wrap_message(out))
    out["signature"] = {"scheme": "ed25519", "key": key_id, "value": b64url(sig)}
    return out


def verify_wrap_record(record: dict, public_key: Ed25519PublicKey) -> bool:
    try:
        public_key.verify(b64url_decode(record["signature"]["value"]), wrap_message(record))
        return True
    except (InvalidSignature, KeyError, ValueError):
        return False
