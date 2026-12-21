"""Person drafts: unsigned person events waiting for a passkey signature.

A node key never signs person events (CLAUDE.md, invariant 4). The CLI asks the
node for a draft, and the person signs it in the browser with a passkey
(docs/specs/04-decisions-inbox.md, "Passkey signing flow";
docs/decisions/0036). Drafts are local files, never log events, so they are
outside the append-only log (invariant 2):

    teams/<team>/drafts/<hex>.json   body of a person event of a team on this node
    pending/<team>.json              a log's creation (`team.created`, or
                                     `organization.created` of an organization
                                     log), before the log exists here

The node builds the whole body, as the emitter does for agent events: `parents`
are the store's heads plus the person's earlier unsigned drafts in the team that the
draft needs (`needs`), and `clock` follows spec section 8. One person's unsigned
drafts never block another's: on a hosted node many persons draft
(docs/decisions/0139). The id is fixed when the draft is made (the CLI and the
page show the same phrase of it, `agatha_node.phrase`), and a draft built after
one it needs (a task after its initiative, an initiative after the founder's
`decider` grant) has it in its causal history, so it is signed after it. A draft
that needs none of the earlier ones is built on the heads alone and may be
signed first, with the words it was made with: its parents are in the log
however many events are added since (docs/decisions/0190).
Discarding a draft discards the drafts that name it in their data and rebuilds
the later ones that had it, or a rebuilt one, in their causal history (their ids
change); the others keep their ids.

A person with a hosted account has their drafts kept by that account
(decision bc23c925, docs/decisions/0162; `agatha_node.account`): the node pushes
the drafts it builds for them, and mirrors the account's chain with `kept_by`
naming the account's origin. On a hosted node a draft's body is sealed at rest
with a key derived for its person from the node's drafts key (`seal_key`).

A draft may carry separable content (SPEC section 3): a task's brief, an
initiative's brief, a decision's rationale. It is sealed before the draft is
made (`TeamNode.draft`) and its `content` is part of the body, so the passkey
signs the content's hash (decision 0108).

Reads are cheap on a hosted node with many drafts (docs/decisions/0184): the drafts
key and each person's key are derived once, a draft file is opened again only when
it changed (its stat), a person's drafts are picked by the file's clear `person`
before any is opened, and a draft is found by its file name, which is its id.
"""

from __future__ import annotations

import fcntl
import functools
import json
import os
import secrets
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from agatha_core.canonical import FormatError
from agatha_core.catalog import CATALOG
from agatha_core.clock import next_clock
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import FORMAT, compute_id
from agatha_core.members import key_revocation_warnings, role_revocation_warnings
from agatha_core.models import describe, parse_data
from agatha_core.store import LogStore
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import ValidationError

from agatha_node import keyrequest, phrase
from agatha_node.config import Home, write_private

if TYPE_CHECKING:
    from agatha_node.content import Content

SHORT = 8  # hex digits of the id shown by the CLI and the page
# The plaintext kind of the separable content a person draft may carry (SPEC section 3).
CONTENT_KINDS = {
    "task.created": "task.brief",
    "task.updated": "task.brief",
    "initiative.updated": "initiative.brief",
    "decision.proposed": "decision.rationale",
}


# The first event of a log (SPEC section 6): drafted before the log exists on the node.
GENESIS = ("team.created", "organization.created")


class DraftError(Exception):
    """A draft cannot be made, found or signed."""


@dataclass(frozen=True)
class Draft:
    """An unsigned person event body and where it is kept."""

    team: str
    body: dict[str, Any]
    seq: int
    created_ms: int
    log_remote: str | None = None  # log creations only
    kept_by: str | None = None  # the origin of the account that keeps it (agatha_node.account)

    @property
    def pending_team(self) -> bool:
        """A log's creation (a team's or an organization's), before the log exists."""
        return self.body["type"] in GENESIS

    @property
    def ready(self) -> bool:
        """A team creation has an id only once its passkey is registered."""
        return not self.pending_team or "initial_key" in self.body["data"]

    @functools.cached_property
    def id(self) -> str | None:
        # Computed once: a body is never changed in place (`replace` makes a new draft).
        return compute_id(self.body) if self.ready else None

    @property
    def short(self) -> str | None:
        return short_id(self.id) if self.id else None

    @property
    def phrase(self) -> str | None:
        """The words people compare between the CLI and the page (`agatha_node.phrase`)."""
        return phrase.of_id(self.id) if self.id else None

    @property
    def person(self) -> str:
        return str(self.body["actor"]["person"])

    def to_doc(self) -> dict[str, Any]:
        doc: dict[str, Any] = {"seq": self.seq, "created_ms": self.created_ms, "body": self.body}
        if self.log_remote is not None:
            doc["log_remote"] = self.log_remote
        if self.kept_by is not None:
            doc["kept_by"] = self.kept_by
        return doc


def short_id(event_id: str) -> str:
    return event_id.removeprefix("sha256:")[:SHORT]


def signed_event(draft: Draft, signature: Mapping[str, Any]) -> dict[str, Any]:
    """The person event: the draft body with its id and the passkey signature."""
    if draft.id is None:
        raise DraftError("the team creation has no passkey yet")
    return {**draft.body, "id": draft.id, "signature": dict(signature)}


# -- files -------------------------------------------------------------------


def _path(home: Home, draft: Draft) -> Path:
    if draft.pending_team:
        return home.pending_dir / f"{draft.team}.json"
    assert draft.id is not None
    return home.drafts_dir(draft.team) / f"{draft.id.removeprefix('sha256:')}.json"


_FileStamp = tuple[int, int, int]  # mtime_ns, size, inode


def _stamp(path: Path) -> _FileStamp | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size, st.st_ino


# The drafts key per path, with the stamp of the file it was read from: created once
# and never rewritten, so a request reads a stat instead of the file.
_seal_keys: dict[Path, tuple[_FileStamp, bytes]] = {}


def seal_key(home: Home) -> bytes | None:
    """The hosted node's drafts key (`Home.drafts_key_path`), or None on a node without one."""
    path = home.drafts_key_path
    stamp = _stamp(path)
    if stamp is None:
        return None
    known = _seal_keys.get(path)
    if known is not None and known[0] == stamp:
        return known[1]
    try:
        key = b64url_decode(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return None
    _seal_keys[path] = (stamp, key)
    return key


@functools.lru_cache(maxsize=1024)
def _person_key(key: bytes, team: str, person: str) -> bytes:
    info = f"agatha/v0:drafts:{team}:{person}".encode()
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(key)


def _aad(team: str, person: str, seq: int) -> bytes:
    return f"agatha/v0:draft:{team}:{person}:{seq}".encode()


def _sealed_doc(key: bytes, draft: Draft) -> dict[str, Any]:
    """A draft's file on a hosted node: its body AES-256-GCM sealed for its person."""
    nonce = secrets.token_bytes(12)
    plain = json.dumps(draft.to_doc(), sort_keys=True).encode()
    cipher = AESGCM(_person_key(key, draft.team, draft.person))
    blob = nonce + cipher.encrypt(nonce, plain, _aad(draft.team, draft.person, draft.seq))
    return {
        "team": draft.team,
        "person": draft.person,
        "seq": draft.seq,
        "sealed": b64url_encode(blob),
    }


def _write(home: Home, draft: Draft) -> None:
    key = None if draft.pending_team else seal_key(home)
    doc = draft.to_doc() if key is None else _sealed_doc(key, draft)
    write_private(_path(home, draft), json.dumps(doc, indent=2, sort_keys=True) + "\n")


def remove(home: Home, draft: Draft) -> None:
    """Delete a draft's file (it was signed or discarded)."""
    _path(home, draft).unlink(missing_ok=True)


def _opened(home: Home, doc: dict[str, Any]) -> dict[str, Any]:
    key = seal_key(home)
    if key is None:
        raise ValueError("a sealed draft on a node without a drafts key")
    team, person, seq = str(doc["team"]), str(doc["person"]), int(doc["seq"])
    blob = b64url_decode(doc["sealed"])
    try:
        cipher = AESGCM(_person_key(key, team, person))
        plain = cipher.decrypt(blob[:12], blob[12:], _aad(team, person, seq))
    except InvalidTag as exc:
        raise ValueError("a sealed draft does not open") from exc
    opened: dict[str, Any] = json.loads(plain)
    if opened["body"]["actor"]["person"] != person or opened["body"]["team"] != team:
        raise ValueError("a sealed draft names another person")
    return opened


# Each draft file's opened document as JSON, by path, with the stamp it was read at: a
# file is read and opened again only when it changed. Bounded; the oldest goes first.
_OPENED_MAX = 4096
_opened_files: dict[Path, tuple[_FileStamp, str]] = {}
_opened_lock = threading.Lock()


def _file_doc(home: Home, path: Path, person: str | None = None) -> dict[str, Any] | None:
    """A draft file's document, opened when sealed; None for another `person`'s."""
    stamp = _stamp(path)
    with _opened_lock:
        known = _opened_files.get(path)
    if stamp is not None and known is not None and known[0] == stamp:
        doc: dict[str, Any] = json.loads(known[1])
    else:
        doc = json.loads(path.read_text(encoding="utf-8"))
        if person is not None and doc.get("person", person) != person:
            return None  # sealed for another person: not opened
        if "sealed" in doc:
            doc = _opened(home, doc)
        if stamp is not None:
            with _opened_lock:
                _opened_files.pop(path, None)
                _opened_files[path] = (stamp, json.dumps(doc))
                while len(_opened_files) > _OPENED_MAX:
                    del _opened_files[next(iter(_opened_files))]
    if person is not None and doc["body"]["actor"]["person"] != person:
        return None
    return doc


def _read(home: Home, path: Path, person: str | None = None) -> Draft | None:
    try:
        doc = _file_doc(home, path, person)
        if doc is None:
            return None
        body = doc["body"]
        return Draft(
            team=str(body["team"]),
            body=body,
            seq=int(doc["seq"]),
            created_ms=int(doc["created_ms"]),
            log_remote=doc.get("log_remote"),
            kept_by=doc.get("kept_by"),
        )
    except (OSError, ValueError, KeyError, TypeError):
        return None  # unreadable files are ignored, never deleted


def team_drafts(home: Home, team: str, person: str | None = None) -> list[Draft]:
    """A team's drafts in the order they were made; only `person`'s when given (another
    person's sealed drafts are not opened)."""
    folder = home.drafts_dir(team)
    paths = sorted(folder.glob("*.json"))
    found = [d for p in paths if (d := _read(home, p, person)) is not None]
    return sorted(found, key=lambda d: d.seq)


def pending_teams(home: Home) -> list[Draft]:
    paths = sorted(home.pending_dir.glob("*.json"))
    found = [d for p in paths if (d := _read(home, p)) is not None]
    return [d for d in found if d.pending_team]


def all_drafts(home: Home) -> list[Draft]:
    """Team creations first, then every team's drafts in order."""
    root = home.root / "teams"
    teams = sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    return pending_teams(home) + [d for team in teams for d in team_drafts(home, team)]


def find(home: Home, draft_id: str) -> Draft | None:
    """The draft `draft_id`: a team's draft by its file name, which is its id, else a
    log's creation."""
    name = draft_id.removeprefix("sha256:")
    root = home.root / "teams"
    if name and all(c in "0123456789abcdef" for c in name) and root.is_dir():
        for team in sorted(p.name for p in root.iterdir() if p.is_dir()):
            path = home.drafts_dir(team) / f"{name}.json"
            if path.is_file():
                found = _read(home, path)
                if found is not None and found.id == draft_id:
                    return found
    return next((d for d in pending_teams(home) if d.id == draft_id), None)


def pending_team(home: Home, team: str) -> Draft | None:
    return next((d for d in pending_teams(home) if d.team == team), None)


def person_drafts(home: Home, team: str, person: str) -> list[Draft]:
    """A person's drafts in a team, in the order they were made: their chain."""
    return team_drafts(home, team, person)


# Types that change who may do what (members, roles, keys, the log's own setup):
# a draft made after one of them, or one of them made after other drafts, keeps
# the order they were made in, as authority is read in an event's causal history
# (SPEC sections 8 and 9).
ACCESS = ("person.", "role.", "key.", "team.", "organization.", "project.")


def _strings(value: Any) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, Mapping):
        return {s for v in value.values() for s in _strings(v)}
    if isinstance(value, list):
        return {s for v in value for s in _strings(v)}
    return set()


def _creates(type_: str) -> bool:
    """A creation or a proposal: it makes a new entity and changes no existing one."""
    return type_.endswith((".created", ".proposed"))


def needs(earlier: Draft, type_: str, data: Mapping[str, Any]) -> bool:
    """Whether a draft of `type_` and `data` made after `earlier` (same person and
    team) must have it in its causal history: it names it in its data; either one is
    an access change; or both change existing entities and name one in common (two
    updates of a task, a supersession and the signature of its replacement), whose
    order would otherwise be left to their clocks."""
    assert earlier.id is not None
    other = earlier.body["type"]
    if _mentions(data, {earlier.id}):
        return True
    if other.startswith(ACCESS) or type_.startswith(ACCESS):
        return True
    if _creates(type_) or _creates(other):
        return False
    return bool(_strings(data) & _strings(earlier.body["data"]))


def blockers(home: Home, draft: Draft, chain: Iterable[Draft] | None = None) -> list[str]:
    """Unsigned drafts among a draft's parents: they must be signed first. `chain` is
    the person's drafts in the team, when the caller has them."""
    if draft.pending_team:
        return []
    if chain is None:
        chain = person_drafts(home, draft.team, draft.person)
    unsigned = {d.id for d in chain}
    return [p for p in draft.body["parents"] if p in unsigned]


@contextmanager
def team_lock(home: Home, team: str) -> Iterator[None]:
    """Serialize making and rebuilding a team's drafts across processes (CLI and serve)."""
    folder = home.drafts_dir(team)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / ".lock", "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


# -- making drafts -------------------------------------------------------------


def check_person_draft(type_: str, data: Mapping[str, Any]) -> None:
    """The type must be one a person signs, and `data` must satisfy core's model."""
    spec = CATALOG.types.get(type_)
    if spec is None or "person" not in spec.actors:
        raise DraftError(f"{type_} is not a person event type")
    try:
        parse_data(type_, data)
    except ValidationError as exc:
        raise DraftError(f"{type_} data invalid: {describe(exc)}") from exc


def _clock_of(store: LogStore, event_id: str) -> Mapping[str, Any]:
    stored = store.get(event_id)
    assert stored is not None and stored.event is not None
    clock: Mapping[str, Any] = stored.event["clock"]
    return clock


def content_scope(
    type_: str, data: Mapping[str, Any], doc: Mapping[str, Any], waiting: Iterable[Draft]
) -> str:
    """The scope whose key seals a draft's content (`team` or an initiative id).

    `task.created` and `initiative.updated`: `data.initiative`; `task.updated`: the
    task's initiative, from the projection `doc` or from the unsigned `task.created`
    among `waiting`; `decision.proposed`: `data.scope`.
    """
    if type_ not in CONTENT_KINDS:
        raise DraftError(f"{type_} carries no brief or rationale")
    if type_ == "decision.proposed":
        return str(data["scope"])
    if type_ != "task.updated":
        return str(data["initiative"])
    task = data["task"]
    known = doc.get("tasks", {}).get(task)
    if known is not None:
        return str(known["initiative"])
    for draft in waiting:
        if draft.id == task and draft.body["type"] == "task.created":
            return str(draft.body["data"]["initiative"])
    raise DraftError(f"no task {task} in this node's log or drafts")


def _after(wall_ms: int, earlier: list[Draft]) -> int:
    """The node's wall time for a new draft, past every earlier draft of its person:
    a draft that needs none of them is concurrent with them, and the canonical order
    of concurrent events is by `clock.ms` first (SPEC section 8), so the drafts keep
    the order they were made in, not that of their ids."""
    last = max((int(d.body["clock"]["ms"]) for d in earlier), default=-1)
    return max(wall_ms, last + 1)


def _body(
    store: LogStore,
    earlier: list[Draft],
    team: str,
    node: str,
    person: str,
    type_: str,
    data: Mapping[str, Any],
    wall_ms: int,
    content: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Body on top of the store's heads and the unsigned drafts among `earlier` it
    needs, with theirs (`needs`)."""
    by_id = {d.id: d for d in earlier}
    history = [d for d in earlier if needs(d, type_, data)]
    for d in history:  # grows: the unsigned drafts in a needed draft's history
        for p in d.body["parents"]:
            found = by_id.get(p)
            if found is not None and found not in history:
                history.append(found)
    covered = {p for d in history for p in d.body["parents"]}
    parents = {h: _clock_of(store, h) for h in store.heads() if h not in covered}
    for d in history:
        if d.id not in covered:
            assert d.id is not None
            parents[d.id] = d.body["clock"]
    body = {
        "format": FORMAT,
        "team": team,
        "type": type_,
        "actor": {"kind": "person", "person": person},
        "clock": dict(next_clock(_after(wall_ms, earlier), list(parents.values()), node)),
        "parents": sorted(parents),
        "data": dict(data),
    }
    if content is not None:
        body["content"] = dict(content)
    try:
        compute_id(body)
    except FormatError as exc:
        raise DraftError(f"{type_} data cannot be canonicalized: {exc}") from exc
    return body


def create(
    home: Home,
    store: LogStore,
    team: str,
    node: str,
    person: str,
    type_: str,
    data: Mapping[str, Any],
    wall_ms: int,
    content: Mapping[str, Any] | None = None,
) -> Draft:
    """Make and save a draft of a person event of an existing team; `content` is its
    sealed separable content (`agatha_node.content`), if any."""
    if type_ in GENESIS:
        raise DraftError(f"{type_} is drafted by `create_team`")
    check_person_draft(type_, data)
    if content is not None and type_ not in CONTENT_KINDS:
        raise DraftError(f"{type_} carries no brief or rationale")
    with team_lock(home, team):
        made = team_drafts(home, team)
        earlier = [d for d in made if d.person == person]
        body = _body(store, earlier, team, node, person, type_, data, wall_ms, content)
        seq = made[-1].seq + 1 if made else 1
        draft = Draft(team=team, body=body, seq=seq, created_ms=wall_ms)
        _write(home, draft)
    return draft


def create_team(
    home: Home,
    team: str,
    name: str,
    person: str,
    log_remote: str,
    origins: list[str],
    node: str,
    wall_ms: int,
    type_: str = "team.created",
    extra: Mapping[str, Any] | None = None,
    initial_key: Mapping[str, str] | None = None,
) -> Draft:
    """Save a log's creation (`type_`: `team.created`, or `organization.created` with
    `team` the organization id). `extra` adds data (a project's `organization` and
    `project_event`). Its `initial_key` is a passkey already registered through this
    node, or comes from the passkey registration."""
    if type_ not in GENESIS:
        raise DraftError(f"{type_} does not start a log")
    data: dict[str, Any] = {"name": name, "webauthn_origins": list(origins), **(extra or {})}
    if initial_key is not None:
        data["initial_key"] = dict(initial_key)
        check_person_draft(type_, data)
    body = {
        "format": FORMAT,
        "team": team,
        "type": type_,
        "actor": {"kind": "person", "person": person},
        "clock": dict(next_clock(wall_ms, [], node)),
        "parents": [],
        "data": data,
    }
    draft = Draft(team=team, body=body, seq=0, created_ms=wall_ms, log_remote=log_remote)
    _write(home, draft)
    return draft


def with_initial_key(home: Home, draft: Draft, key: str, public_key: str) -> Draft:
    """The team creation completed with the founder's registered passkey."""
    data = {**draft.body["data"], "initial_key": {"key": key, "public_key": public_key}}
    check_person_draft(draft.body["type"], data)
    done = replace(draft, body={**draft.body, "data": data})
    _write(home, done)
    return done


# -- drafts kept by an account (agatha_node.account) ----------------------------


def check_kept_body(body: Any, team: str, person: str) -> dict[str, Any]:
    """A pushed draft body: a person event of `person` in `team`, unsigned, that core
    can canonicalize; DraftError otherwise."""
    if not isinstance(body, dict):
        raise DraftError("a draft is a JSON object")
    if "id" in body or "signature" in body:
        raise DraftError("a kept draft is unsigned: send its body only")
    if body.get("format") != FORMAT or body.get("team") != team:
        raise DraftError(f"a draft of team {team} in format {FORMAT}")
    if body.get("actor") != {"kind": "person", "person": person}:
        raise DraftError(f"a draft of {person} only")
    type_ = body.get("type")
    if not isinstance(type_, str) or type_ in GENESIS:
        raise DraftError("a log's creation is not kept by an account")
    data = body.get("data")
    check_person_draft(type_, data if isinstance(data, dict) else {})
    if "content" in body and type_ not in CONTENT_KINDS:
        raise DraftError(f"{type_} carries no brief or rationale")
    if not isinstance(body.get("parents"), list) or not isinstance(body.get("clock"), dict):
        raise DraftError("a draft has parents and a clock")
    try:
        compute_id(body)
    except FormatError as exc:
        raise DraftError(f"the draft cannot be canonicalized: {exc}") from exc
    return body


def adopt(
    home: Home, team: str, body: Mapping[str, Any], wall_ms: int, kept_by: str | None = None
) -> Draft:
    """Save a draft whose body was built elsewhere (a node's push, an account's chain),
    after the team's last one; the caller holds `team_lock` and checked the body."""
    made = team_drafts(home, team)
    seq = made[-1].seq + 1 if made else 1
    draft = Draft(team=team, body=dict(body), seq=seq, created_ms=wall_ms, kept_by=kept_by)
    _write(home, draft)
    return draft


def keep(home: Home, draft: Draft, kept_by: str) -> Draft:
    """The draft, now kept by the account at `kept_by`."""
    kept = replace(draft, kept_by=kept_by)
    _write(home, kept)
    return kept


# -- discarding ----------------------------------------------------------------


def _mentions(value: Any, ids: set[str]) -> bool:
    if isinstance(value, str):
        return value in ids
    if isinstance(value, Mapping):
        return any(_mentions(v, ids) for v in value.values())
    if isinstance(value, list):
        return any(_mentions(v, ids) for v in value)
    return False


def _renamed(value: Any, names: Mapping[str, str]) -> Any:
    """`value` with every id in `names` replaced by its new id."""
    if isinstance(value, str):
        return names.get(value, value)
    if isinstance(value, Mapping):
        return {k: _renamed(v, names) for k, v in value.items()}
    if isinstance(value, list):
        return [_renamed(v, names) for v in value]
    return value


@dataclass
class Discarded:
    discarded: list[Draft]
    rebuilt: list[tuple[str, Draft]]  # (old id, new draft)


# A rebuilt draft's content, given the draft, its renamed data and the drafts kept
# before it: the same content, or one sealed again for a renamed scope.
Reseal = Callable[[Draft, Mapping[str, Any], list[Draft]], Mapping[str, Any]]


def discard(
    home: Home,
    store: LogStore,
    draft: Draft,
    node: str,
    wall_ms: int,
    reseal: Reseal | None = None,
) -> Discarded:
    """Drop a team draft and the drafts that name it in their data, and rebuild the
    later drafts that had a dropped one in their causal history.

    Rebuilt drafts get new ids; later drafts that name or have a rebuilt one are
    rebuilt with its new id, and keep their content (`reseal` seals it again when
    the rename changes its scope). The other drafts are left as they were.
    """
    if draft.pending_team:
        remove(home, draft)
        return Discarded([draft], [])
    with team_lock(home, draft.team):
        assert draft.id is not None
        drafts = person_drafts(home, draft.team, draft.person)
        gone_ids = {draft.id}
        gone = [draft]
        for d in drafts:
            if d.seq > draft.seq and d.id not in gone_ids and _mentions(d.body["data"], gone_ids):
                assert d.id is not None
                gone_ids.add(d.id)
                gone.append(d)
        for d in gone:
            remove(home, d)
        kept = [d for d in drafts if d.seq < draft.seq]
        later = [d for d in drafts if d.seq > draft.seq and d.id not in gone_ids]
        rebuilt = _rebuild(home, store, later, kept, node, wall_ms, reseal, gone_ids)
    return Discarded(gone, rebuilt)


def rebase(
    home: Home,
    store: LogStore,
    team: str,
    person: str,
    node: str,
    wall_ms: int,
    reseal: Reseal | None = None,
) -> list[tuple[str, Draft]]:
    """Rebuild a person's drafts in a team, in order, on the store's current heads.

    A draft made before its person's first passkey was registered does not have
    that registration in its causal history, so the passkey could not sign it
    (SPEC section 9): once the registration is in the log, the drafts are rebuilt
    on top of it, with new ids, as `discard` rebuilds them.
    """
    with team_lock(home, team):
        return _rebuild(home, store, person_drafts(home, team, person), [], node, wall_ms, reseal)


def _rebuild(
    home: Home,
    store: LogStore,
    drafts: list[Draft],
    kept: list[Draft],
    node: str,
    wall_ms: int,
    reseal: Reseal | None,
    gone: set[str] | None = None,
) -> list[tuple[str, Draft]]:
    """Rebuild `drafts` in order after the drafts `kept`; a draft that names a rebuilt
    one in its data takes its new id. With `gone`, the ids of dropped drafts, only
    the drafts with a dropped or rebuilt one among their parents or in their data
    are rebuilt. (old id, new draft) of each rebuilt."""
    result: list[tuple[str, Draft]] = []
    rebuilt = list(kept)
    names: dict[str, str] = {}
    for d in drafts:
        if gone is not None:
            changed = gone | set(names)
            if not changed & set(d.body["parents"]) and not _mentions(d.body["data"], changed):
                rebuilt.append(d)
                continue
        data = _renamed(d.body["data"], names)
        content = d.body.get("content")
        if content is not None and reseal is not None:
            content = reseal(d, data, rebuilt)
        body = _body(store, rebuilt, d.team, node, d.person, d.body["type"], data, wall_ms, content)
        new = replace(d, body=body)
        remove(home, d)
        _write(home, new)
        assert d.id is not None and new.id is not None
        names[d.id] = new.id
        result.append((d.id, new))
        rebuilt.append(new)
    return result


# -- reading ---------------------------------------------------------------------


def context(
    draft: Draft, doc: Mapping[str, Any] | None, waiting: Iterable[Draft] = ()
) -> dict[str, Any]:
    """What the page shows next to a draft's data: titles of the entities it names.

    Read from the projection document computed by core, or from the unsigned
    draft that proposes the decision a supersession names in `by`; nothing is
    derived here but a passkey registration's fingerprint, which the person's
    node printed with their key request (decision 0129).
    """
    if doc is None:
        return {}
    waiting = list(waiting)
    data = draft.body["data"]
    out: dict[str, Any] = {}
    proposal = data.get("proposal")
    named = data.get("original", proposal)  # decision.superseded names its decision `original`
    decisions = doc.get("decisions", {})
    decision = decisions.get(named) if isinstance(named, str) else None
    if decision is not None:
        out["subject"] = decision.get("subject")
        out["alternatives"] = decision.get("alternatives")
        out["decision_state"] = decision.get("state")
    by = data.get("by") if draft.body["type"] == "decision.superseded" else None
    if isinstance(by, str):
        replacing = decisions.get(by)
        proposing = next((d for d in waiting if d.id == by), None)
        if replacing is not None:
            out["by_subject"] = replacing.get("subject")
            out["by_state"] = replacing.get("state")
        elif proposing is not None and proposing.body["type"] == "decision.proposed":
            out["by_subject"] = proposing.body["data"].get("subject")
            out["by_draft"] = proposing.short
    task_proposal = doc.get("task_proposals", {}).get(proposal) if proposal else None
    if task_proposal is not None:
        out["proposed_by"] = task_proposal.get("proposed_by")
        out["proposal_title"] = task_proposal.get("title")
    out.update(_proposal_context(doc, data))
    task = data.get("task")  # task.cancelled
    if isinstance(task, str) and task in doc.get("tasks", {}):
        out["task_title"] = doc["tasks"][task].get("title")
        out["task_state"] = doc["tasks"][task].get("state")
    tasks = data.get("tasks")  # queue.confirmed: the order the person confirms
    if isinstance(tasks, list):
        known = doc.get("tasks", {})
        titles = {t: known[t].get("title") for t in tasks if isinstance(t, str) and t in known}
        if titles:
            out["task_titles"] = titles
    changes = data.get("changes")
    implements = data.get("implements")  # task.created; task.updated sets it in `changes`
    if implements is None and isinstance(changes, Mapping):
        implements = changes.get("implements")
    if isinstance(implements, list):
        drafted = {
            d.id: d.body["data"].get("subject")
            for d in waiting
            if d.body["type"] == "decision.proposed"
        }
        subjects = {
            i: decisions[i].get("subject") if i in decisions else drafted[i]
            for i in implements
            if isinstance(i, str) and (i in decisions or i in drafted)
        }
        if subjects:
            out["decision_subjects"] = subjects
    for name in ("initiative", "scope"):  # task.created; role.* scoped to an initiative
        initiative = data.get(name)
        if isinstance(initiative, str) and initiative in doc.get("initiatives", {}):
            out["initiative_title"] = doc["initiatives"][initiative].get("title")
    if draft.body["type"] == "key.registered" and data.get("key_class") == "presence":
        fields = (draft.team, data["person"], data["key"], data["public_key"])
        out["fingerprint"] = keyrequest.fingerprint(*fields)
        out["fingerprint_phrase"] = keyrequest.fingerprint_phrase(*fields)
    # A revocation shows whose key it is and what it would leave behind (decision 0066).
    key = doc.get("keys", {}).get(data.get("key")) if draft.body["type"] == "key.revoked" else None
    if key is not None:
        out["key_person"] = key["person"]
        out["key_class"] = key["key_class"]
        out["warnings"] = key_revocation_warnings(doc, data["key"])
    if draft.body["type"] == "role.revoked" and "roles" in doc:
        out["warnings"] = role_revocation_warnings(doc, data["person"], data["role"], data["scope"])
    retired = data.get("rule") if draft.body["type"] == "rule.retired" else None
    if isinstance(retired, str) and retired in doc.get("rules", {}):
        out["rule"] = doc["rules"][retired]
    if draft.body["type"] == "gate.configured" and "rules" in doc:
        from agatha_node import gates  # gates checks drafts: imported here, not at the top

        out.update(gates.context(doc, data))
    return out


def _dependency_shown(doc: Mapping[str, Any], dependency: Mapping[str, Any]) -> dict[str, Any]:
    """A dependency as a draft shows it: its two tasks with their titles, origin, state."""
    tasks = doc.get("tasks", {})
    shown = {k: dependency[k] for k in ("from", "to", "origin", "state")}
    for end in ("from", "to"):
        shown[f"{end}_title"] = tasks.get(dependency[end], {}).get("title")
    return shown


def _list_context(doc: Mapping[str, Any], proposals: list[Any]) -> dict[str, Any]:
    """The proposals a list draft acts on (`proposals`, decision e0e7a851), each as
    `listed` shows it: `id`, `kind` and, for a dependency, its tasks and titles; for a
    task proposal, its title. `proposal_kind` is their kind when they share one."""
    listed: list[dict[str, Any]] = []
    for proposal in proposals:
        if not isinstance(proposal, str):
            continue
        dependency = doc.get("dependencies", {}).get(proposal)
        task_proposal = doc.get("task_proposals", {}).get(proposal)
        queue = doc.get("queue_proposals", {}).get(proposal)
        if dependency is not None:
            listed.append(
                {"id": proposal, "kind": "dependency"} | _dependency_shown(doc, dependency)
            )
        elif task_proposal is not None:
            listed.append(
                {"id": proposal, "kind": "task_proposal", "title": task_proposal["title"]}
            )
        elif queue is not None:
            listed.append({"id": proposal, "kind": "queue_proposal", "person": queue["person"]})
    kinds = {entry["kind"] for entry in listed}
    out: dict[str, Any] = {"listed": listed}
    if len(kinds) == 1:
        out["proposal_kind"] = kinds.pop()
    return out


def _proposal_context(doc: Mapping[str, Any], data: Mapping[str, Any]) -> dict[str, Any]:
    """The proposal a draft acts on (`proposal`, or a withdrawal's `dependency`): its kind
    and, for a dependency, its two tasks with their titles; for a queue proposal, its
    person and the titles of its tasks (decision 0116). A list of proposals shows each."""
    if isinstance(data.get("proposals"), list):
        return _list_context(doc, data["proposals"])
    named = data.get("proposal", data.get("dependency"))
    if not isinstance(named, str):
        return {}
    tasks = doc.get("tasks", {})
    dependency = doc.get("dependencies", {}).get(named)
    if dependency is not None:
        return {"proposal_kind": "dependency", "dependency": _dependency_shown(doc, dependency)}
    queue = doc.get("queue_proposals", {}).get(named)
    if queue is not None:
        titles = {t: tasks[t].get("title") for t in queue["tasks"] if t in tasks}
        return {"proposal_kind": "queue_proposal", "queue_person": queue["person"]} | (
            {"task_titles": titles} if titles and "tasks" not in data else {}
        )
    if named in doc.get("task_proposals", {}):
        return {"proposal_kind": "task_proposal"}
    return {}


def carries_content(draft: Draft) -> bool:
    """The draft carries content, or is a `task.created` that accepts a proposal."""
    body = draft.body
    accepts = body["type"] == "task.created" and "proposal" in body["data"]
    return "content" in body or accepts


def content_of(draft: Draft, readable: Content) -> dict[str, Any]:
    """The decrypted content a draft carries (`content`) and, for a `task.created` that
    accepts a proposal, the proposal's brief (`proposal_content`): `{state, kind, text}`
    as `Content.text` gives them. Only for the routes behind the API token or a web
    session (decision 0108)."""
    out: dict[str, Any] = {}
    kind = CONTENT_KINDS.get(draft.body["type"])
    if kind is not None and "content" in draft.body:
        out["content"] = readable.text(draft.body["content"], kind)
    proposal = draft.body["data"].get("proposal")
    if draft.body["type"] == "task.created" and isinstance(proposal, str):
        stored = readable.node.store.get(proposal)
        if stored is not None and stored.event is not None and "content" in stored.event:
            out["proposal_content"] = readable.text(stored.event["content"], "task.brief")
    return out


def summary(
    home: Home,
    draft: Draft,
    doc: Mapping[str, Any] | None = None,
    readable: Content | None = None,
    chain: list[Draft] | None = None,
) -> dict[str, Any]:
    """A draft as the page and the CLI show it; with `readable`, its decrypted content.
    `chain` is the person's drafts in the team, when the caller has them (a list of
    many drafts reads them once)."""
    if chain is None and not draft.pending_team:
        chain = person_drafts(home, draft.team, draft.person)
    out: dict[str, Any] = {
        "id": draft.id,
        "short": draft.short,
        "phrase": draft.phrase,
        "team": draft.team,
        "type": draft.body["type"],
        "person": draft.person,
        "data": draft.body["data"],
        "context": context(draft, doc, [] if draft.pending_team else chain or []),
        "blocked_by": [short_id(b) for b in blockers(home, draft, chain)],
        "ready": draft.ready,
        "created_ms": draft.created_ms,
    }
    if draft.log_remote is not None:
        out["log_remote"] = draft.log_remote
    if draft.kept_by is not None:
        out["kept_by"] = draft.kept_by
    if readable is not None:
        out.update(content_of(draft, readable))
    return out
