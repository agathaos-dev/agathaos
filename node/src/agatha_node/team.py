"""One team on this node: store, emitter, log clone and projection tables."""

from __future__ import annotations

import json
import logging
import os
import secrets
import shutil
import threading
import weakref
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from agatha_core.canonical import FormatError, parse_json
from agatha_core.encoding import b64url_encode
from agatha_core.projection import PROJECTION_VERSION, State, project
from agatha_core.sqldb import (
    Database,
    PostgresDatabase,
    SQLiteDatabase,
    has_tables,
    read_tables,
    write_tables,
)
from agatha_core.store import (
    AppendResult,
    LogStore,
    PostgresEventStore,
    SQLiteEventStore,
    postgres_schema,
)
from agatha_core.validate import Status

from agatha_node import drafts
from agatha_node.config import (
    Config,
    ConfigError,
    Home,
    TeamConfig,
    check_organization,
    encryption_key_id_for,
)
from agatha_node.emit import Emitter, wall_ms
from agatha_node.gitcmd import GitError
from agatha_node.sync import LogRepo, SyncError, SyncResult, remote_is_empty, sync

if TYPE_CHECKING:
    from agatha_node.content import Content

# Where a node keeps its events (docs/decisions/0140): a Postgres URL here puts
# them in Postgres, one schema per team; without it, in the team's SQLite file.
# The password may come from a file instead (a container secret), never from an image.
DATABASE_URL = "AGATHA_DATABASE_URL"
DATABASE_PASSWORD_FILE = "AGATHA_DATABASE_PASSWORD_FILE"


def database_url(environ: Mapping[str, str] | None = None) -> str | None:
    """The Postgres connection string for the events, or None for SQLite."""
    env = os.environ if environ is None else environ
    url = env.get(DATABASE_URL) or None
    password_file = env.get(DATABASE_PASSWORD_FILE)
    if url is None or not password_file:
        return url
    from psycopg.conninfo import make_conninfo

    password = Path(password_file).read_text(encoding="utf-8").strip()
    return make_conninfo(url, password=password)


log = logging.getLogger("agatha.team")


_PoolKey = tuple[str, str, Callable[[], int]]  # url, schema, clock


class StorePool:
    """Open Postgres event stores, kept between uses (docs/decisions/0182).

    Opening a store connects, makes sure of its schema and reads every row into its
    index: on a small hosted instance that took most of each request, and requests
    open several. A store is lent to one TeamNode at a time and comes back when it
    closes; lent again, it reads only the rows added since, or every row when its
    stamp says a status changed. At most `per_log` stores wait per log and `total`
    in all, the least recently returned closed first.
    """

    def __init__(self, per_log: int = 4, total: int = 12) -> None:
        self.per_log = per_log
        self.total = total
        self._lock = threading.Lock()
        # (url, schema, clock), store, the stamp its index matches; oldest first.
        self._idle: list[tuple[_PoolKey, PostgresEventStore, tuple[int, ...]]] = []
        # The stamp each lent store's index matched when it was lent.
        self._lent: weakref.WeakKeyDictionary[PostgresEventStore, tuple[int, ...]] = (
            weakref.WeakKeyDictionary()
        )
        # Why the last store could not be opened, None once one opens: the server's
        # `/health` reads it instead of connecting (docs/decisions/0186).
        self.failure: str | None = None

    def take(self, url: str, schema: str, now_ms: Callable[[], int]) -> PostgresEventStore:
        key = (url, schema, now_ms)
        while True:
            with self._lock:
                mine = [i for i, e in enumerate(self._idle) if e[0] == key]
                found = mine[-1] if mine else None
                entry = self._idle.pop(found) if found is not None else None
            if entry is None:
                try:
                    store = PostgresEventStore(url, schema, now_ms=now_ms)
                except Exception as exc:
                    self.failure = type(exc).__name__
                    raise
                self.failure = None
                stamp = store.stamp()
                with self._lock:
                    self._lent[store] = stamp
                return store
            _, store, known = entry
            try:
                stamp = store.catch_up(known)
            except Exception:  # a dropped connection or schema: open another
                log.info("dropping a pooled store of %s", schema, exc_info=True)
                _close_quietly(store)
                continue
            with self._lock:
                self._lent[store] = stamp
            return store

    def give(self, url: str, schema: str, now_ms: Callable[[], int], store: LogStore) -> None:
        """Take a store back, or close it when it cannot be reused."""
        assert isinstance(store, PostgresEventStore)
        import psycopg

        key = (url, schema, now_ms)
        idle = psycopg.pq.TransactionStatus.IDLE
        with self._lock:
            stamp = self._lent.pop(store, None)
        if stamp is None or store.conn.closed or store.conn.info.transaction_status != idle:
            _close_quietly(store)
            return
        closing = []
        with self._lock:
            # The stamp it was lent with: it reads its own writes since once more,
            # and skips the events it holds already.
            self._idle.append((key, store, stamp))
            mine = [i for i, e in enumerate(self._idle) if e[0] == key]
            if len(mine) > self.per_log:
                closing.append(self._idle.pop(mine[0])[1])
            while len(self._idle) > self.total:
                closing.append(self._idle.pop(0)[1])
        for old in closing:
            _close_quietly(old)

    def clear(self) -> None:
        with self._lock:
            stores = [e[1] for e in self._idle]
            self._idle.clear()
        for store in stores:
            _close_quietly(store)


def _close_quietly(store: LogStore) -> None:
    try:
        store.close()
    except Exception:
        pass


STORES = StorePool()


class TeamNode:
    """Store, emitter and log clone of one team in a node home."""

    def __init__(
        self,
        home: Home,
        team: str,
        config: Config | None = None,
        now_ms: Callable[[], int] = wall_ms,
    ) -> None:
        self.home = home
        self.now_ms = now_ms
        self.config = config or home.load()
        self.team, self.team_config = self.config.team(team)
        home.team_dir(self.team).mkdir(parents=True, exist_ok=True)
        url = database_url()
        self._pooled: _PoolKey | None = None
        self._closed = False
        self.store: LogStore
        # Node-local tables (projection cache, log-file marks, ingestion cursors)
        # live next to the events, on the store's own connection.
        self.db: Database
        if url is None:
            sqlite_store = SQLiteEventStore(str(home.db_path(self.team)), now_ms=now_ms)
            self.store, self.db = sqlite_store, SQLiteDatabase(sqlite_store.conn)
        else:
            self._pooled = (url, postgres_schema(self.team), now_ms)
            pg_store = STORES.take(*self._pooled)
            self.store, self.db = pg_store, PostgresDatabase(pg_store.conn)
        reads = _reads.get()
        if reads is not None:
            reads.opened(self._where)
        self.emitter = Emitter(
            self.store,
            self.team,
            self.config.node,
            self.config.key,
            home.private_key(self.config, self.organization),
            self.team_config.person,
            now_ms,
        )
        self.log = LogRepo(home.log_dir(self.team), self.team_config.log_remote, self.config.node)

    @property
    def organization(self) -> str | None:
        """The project's organization, whose keys this node uses here (spec 08)."""
        return self.team_config.organization

    @property
    def _where(self) -> tuple[str, str]:
        return str(self.home.root), self.team

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        reads = _reads.get()
        if reads is not None:
            reads.closed(self._where, _state_key(self)[1])
        if self._pooled is not None:
            STORES.give(*self._pooled, self.store)
        else:
            self.store.close()

    def __enter__(self) -> TeamNode:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- events ----------------------------------------------------------------

    def submit(self, event: Mapping[str, Any] | bytes) -> AppendResult:
        """Store a fully signed event received from outside (web app, another tool)."""
        return self.store.append(event)

    def key_draft(self) -> dict[str, Any]:
        """The unsigned `key.registered` for this node's key, to be signed by its person."""
        return node_key_draft(self.home, self.config, self.team, self.team_config.person)

    def node_key_registered(self) -> bool:
        # The stored projection, not a new one: the background loop asks several
        # times a round (docs/decisions/0186).
        return self.config.key in fresh_state(self).doc["keys"]

    def encryption_key_registered(self) -> bool:
        return encryption_key_id_for(self.config.node) in fresh_state(self).doc["keys"]

    def encryption_key_draft(self) -> dict[str, Any]:
        """The unsigned `key.registered` for this node's encryption key."""
        return encryption_key_draft(self.home, self.config, self.team, self.team_config.person)

    def draft(
        self,
        type_: str,
        data: Mapping[str, Any],
        brief: str | None = None,
        person: str | None = None,
        doc: Mapping[str, Any] | None = None,
    ) -> drafts.Draft:
        """A person draft of `person` (by default this node's person), to be signed in
        the web flow; on a hosted node, of the person signed in (docs/decisions/0139).

        `brief` (a task's or an initiative's brief, a decision's rationale) is sealed
        with a key of the draft's scope (`drafts.content_scope`) and goes into the
        body as its `content`, so the passkey signs its hash (decision 0108). `doc`: the
        log's projection, when the caller read it already.
        """
        content = None
        if brief is not None:
            drafts.check_person_draft(type_, data)
            waiting = drafts.team_drafts(self.home, self.team)
            content = self._seal(type_, data, brief, waiting, doc)
        return drafts.create(
            self.home,
            self.store,
            self.team,
            self.config.node,
            person or self.team_config.person,
            type_,
            data,
            self.now_ms(),
            content,
        )

    def _seal(
        self,
        type_: str,
        data: Mapping[str, Any],
        text: str,
        waiting: list[drafts.Draft],
        doc: Mapping[str, Any] | None = None,
    ) -> dict[str, str]:
        from agatha_node.content import Content, ContentNotRecorded

        kind = drafts.CONTENT_KINDS.get(type_)
        if kind is None:
            raise drafts.DraftError(f"{type_} carries no brief or rationale")
        if not text.strip():
            raise drafts.DraftError("the brief is empty")
        doc = fresh_state(self).doc if doc is None else doc
        scope = drafts.content_scope(type_, data, doc, waiting)
        try:
            return Content(self, doc).seal(scope, {"kind": kind, "text": text})
        except ContentNotRecorded as exc:
            raise drafts.DraftError(str(exc)) from exc

    def _resealer(self, replaced: list[Mapping[str, Any]]) -> tuple[drafts.Reseal, Content]:
        """A rebuild's `reseal`: a rebuilt draft whose content's scope is renamed (a task
        in an initiative whose draft was rebuilt) is sealed again in the new scope;
        the contents it replaces go to `replaced`. With the readable content."""
        from agatha_node.content import Content

        doc = fresh_state(self).doc
        readable = Content(self, doc)

        def reseal(
            old: drafts.Draft, data: Mapping[str, Any], kept: list[drafts.Draft]
        ) -> Mapping[str, Any]:
            # Never raises: a failure here would leave the rebuild half done. Content
            # that cannot be sealed again stays as it was, readable by the readers
            # it was wrapped for.
            content: Mapping[str, Any] = old.body["content"]
            type_ = old.body["type"]
            try:
                scope = drafts.content_scope(type_, data, doc, kept)
                if readable.scope_of(str(content["key_scope"])) == scope:
                    return content
                opened = readable.text(content, drafts.CONTENT_KINDS[type_])
                if opened["state"] != "available":
                    return content
                sealed = self._seal(type_, data, opened["text"], kept, doc)
            except drafts.DraftError:
                return content
            replaced.append(content)
            return sealed

        return reseal, readable

    def discard(self, draft: drafts.Draft) -> drafts.Discarded:
        """Discard a team draft (`drafts.discard`), sealing rebuilt content again when
        its scope is renamed; local ciphertexts of discarded content are deleted. A
        draft kept by the person's account is discarded there (`agatha_node.account`)."""
        if draft.kept_by is not None:
            from agatha_node import account

            return account.discard(self, draft)

        replaced: list[Mapping[str, Any]] = []
        reseal, readable = self._resealer(replaced)
        result = drafts.discard(
            self.home, self.store, draft, self.config.node, self.now_ms(), reseal
        )
        dropped = [d.body["content"] for d in result.discarded if "content" in d.body]
        for content in replaced + dropped:
            readable.store.remove_blob(content)
        return result

    def rebase(self, person: str) -> list[tuple[str, drafts.Draft]]:
        """Rebuild `person`'s drafts on the current heads (`drafts.rebase`)."""
        replaced: list[Mapping[str, Any]] = []
        reseal, readable = self._resealer(replaced)
        rebuilt = drafts.rebase(
            self.home, self.store, self.team, person, self.config.node, self.now_ms(), reseal
        )
        for content in replaced:
            readable.store.remove_blob(content)
        return rebuilt

    # -- projection ------------------------------------------------------------

    def state(self, at: str | None = None) -> State:
        return project(self.store.valid_events(), until=at)

    def recheck_invalid(self) -> list[int]:
        """Check the stored invalid events again with this node's rules, and refresh the
        projection when one changed status (docs/decisions/0204). Returns their seqs."""
        changed = self.store.recheck_invalid()
        if changed:
            self.refresh()
        return changed

    def refresh(self) -> State:
        """Recompute the projection from the log and store it in the projection tables."""
        state = self.state()
        write_tables(self.db, state)
        _remember(self, state)
        reads = _reads.get()
        if reads is not None:
            reads.confirm(*_state_key(self))
        return state

    # -- sync ------------------------------------------------------------------

    def sync(self) -> SyncResult:
        """Events first, then separable content (suppressions are known by then)."""
        from agatha_node.content import ContentSync, content_unchanged, sync_content

        with self.log.locked():
            result = sync(self.store, self.log, self.db)
            # Neither the log, the remote content branch nor the local content changed:
            # the round reads no projection and pushes nothing (docs/decisions/0186).
            _, of = _state_key(self)
            if content_unchanged(self, of):
                result.content = ContentSync()
                return result
            # Recomputed only when the log changed: a round that found nothing new
            # costs no projection (docs/decisions/0182).
            state = fresh_state(self)
            result.content = sync_content(self, state.doc, head_of(self, state.doc))
        return result


def log_header(doc: Mapping[str, Any]) -> dict[str, Any]:
    """A log's `team` (a project or team log) or `organization` (an organization log):
    id, name, creator and WebAuthn origins; empty before the first event."""
    found = doc.get("team") or doc.get("organization") or {}
    return dict(found)


_refreshing: dict[tuple[str, str], threading.Lock] = {}
_refreshing_lock = threading.Lock()
# The projection last read or stored per team, as JSON with what it is of: parsing
# it gives each caller its own copy for a fraction of reading the tables.
_states: dict[tuple[str, str], tuple[tuple[Any, ...], str]] = {}


class _Reads:
    """What one request read of each log (docs/decisions/0184): the projections whose
    tables it confirmed, and each log as its last TeamNode left it. A request reads a
    log's projection again from memory, without a query, when no TeamNode of that log
    is open in it (one could have appended)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.confirmed: set[tuple[tuple[str, str], tuple[Any, ...]]] = set()
        self.latest: dict[tuple[str, str], tuple[Any, ...]] = {}
        self.open: dict[tuple[str, str], int] = {}

    def opened(self, where: tuple[str, str]) -> None:
        with self._lock:
            self.open[where] = self.open.get(where, 0) + 1

    def closed(self, where: tuple[str, str], of: tuple[Any, ...]) -> None:
        with self._lock:
            self.open[where] -= 1
            self.latest[where] = of

    def confirm(self, where: tuple[str, str], of: tuple[Any, ...]) -> None:
        with self._lock:
            self.confirmed.add((where, of))

    def known(self, where: tuple[str, str]) -> tuple[Any, ...] | None:
        """The log as this request left it, if no TeamNode of it is open and its
        projection was confirmed then."""
        with self._lock:
            of = self.latest.get(where)
            if self.open.get(where) or of is None or (where, of) not in self.confirmed:
                return None
            return of


_reads: ContextVar[_Reads | None] = ContextVar("agatha_request_reads", default=None)


@contextmanager
def request_reads() -> Iterator[None]:
    """Remember, for the code run inside (one HTTP request), which projections it read,
    so it reads each log's from memory and confirms its tables once
    (docs/decisions/0184). The HTTP app enters it for every request."""
    token = _reads.set(_Reads())
    try:
        yield
    finally:
        _reads.reset(token)


def team_doc(
    home: Home, config: Config, team: str, now_ms: Callable[[], int] = wall_ms
) -> dict[str, Any] | None:
    """The projection document of `team`, None when it is not on this node. Inside a
    request that read the log already, from memory; otherwise it opens the team."""
    if team not in config.teams:
        return None
    where = (str(home.root), team)
    reads = _reads.get()
    of = reads.known(where) if reads is not None else None
    cached = _states.get(where) if of is not None else None
    if cached is not None and cached[0] == of:
        found: dict[str, Any] = json.loads(cached[1])
        return found
    with TeamNode(home, team, config, now_ms) as node:
        return fresh_state(node).doc


# Each log's header (`log_header`) with the log state it is of.
_headers: dict[tuple[str, str], tuple[tuple[Any, ...], dict[str, Any]]] = {}


def team_header(
    home: Home, config: Config, team: str, now_ms: Callable[[], int] = wall_ms
) -> dict[str, Any]:
    """`log_header` of `team` (empty when it is not on this node), kept per log state: a
    loop over every team (WebAuthn origins, RP IDs) reads no projection of a log that
    did not change (docs/decisions/0184)."""
    if team not in config.teams:
        return {}
    where = (str(home.root), team)
    reads = _reads.get()
    of = reads.known(where) if reads is not None else None
    known = _headers.get(where)
    if of is not None and known is not None and known[0] == of:
        return dict(known[1])
    with TeamNode(home, team, config, now_ms) as node:
        _, of = _state_key(node)
        known = _headers.get(where)
        if known is not None and known[0] == of:
            return dict(known[1])
        header = log_header(fresh_state(node).doc)
    _headers[where] = (of, header)
    return dict(header)


# Values derived from a projection, per log, with the log state they are of: a
# request computes them again only after the log changed (docs/decisions/0184).
_derived: dict[tuple[str, tuple[str, str], Any], tuple[tuple[Any, ...], Any]] = {}
_derived_lock = threading.Lock()


def head_of(node: TeamNode, doc: Mapping[str, Any]) -> tuple[Any, ...] | None:
    """The state of the log `node` holds, when `doc` is its projection now; else None."""
    _, of = _state_key(node)
    found = (doc.get("projection_version"), doc.get("events"), doc.get("at"))
    return of if found == of else None


def of_head(
    node: TeamNode,
    doc: Mapping[str, Any],
    name: str,
    extra: Any,
    compute: Callable[[], Any],
) -> Any:
    """`compute()` over `doc`, kept per log for its current state and `extra` (what else
    it depends on, hashable). Computed and not kept when `doc` is not of the log's
    current state. The caller must not change what it gets back."""
    of = head_of(node, doc)
    if of is None:
        return compute()
    where = node._where
    key = (name, where, extra)
    with _derived_lock:
        found = _derived.get(key)
    if found is not None and found[0] == of:
        return found[1]
    value = compute()
    with _derived_lock:
        # One entry per log and name: an older `extra` of the same log goes.
        for old in [k for k in _derived if k[0] == name and k[1] == where and k != key]:
            del _derived[old]
        _derived[key] = (of, value)
    return value


def fresh_state(node: TeamNode) -> State:
    """The stored projection if it matches the log and this core, else a recomputed one.

    The process keeps the last one per team in memory, and one thread recomputes a
    team's projection at a time: requests arriving together after a new event wait
    for it and read what it stored, instead of each projecting the log and
    rewriting the same tables (docs/decisions/0182). Within a request, the tables
    are confirmed once per log state (`request_reads`)."""
    where, of = _state_key(node)
    reads = _reads.get()
    cached = _states.get(where)
    if (
        cached is not None
        and cached[0] == of
        and ((reads is not None and (where, of) in reads.confirmed) or _tables_of(node) == of)
    ):
        if reads is not None:
            reads.confirm(where, of)
        return State(json.loads(cached[1]))
    state = _fresh_state(node, where, of)
    if reads is not None:
        reads.confirm(where, _state_key(node)[1])
    return state


def _fresh_state(node: TeamNode, where: tuple[str, str], of: tuple[Any, ...]) -> State:
    stored = _stored_state(node, of)
    if stored is not None:
        return stored
    with _refreshing_lock:
        lock = _refreshing.setdefault(where, threading.Lock())
    with lock:
        stored = _stored_state(node, of)
        return stored if stored is not None else node.refresh()


def log_state(node: TeamNode) -> tuple[Any, ...]:
    """What the log `node` holds is, for telling whether it changed: projection
    version, number of valid events and the last one, from the store's index."""
    return _state_key(node)[1]


def _state_key(node: TeamNode) -> tuple[tuple[str, str], tuple[Any, ...]]:
    """Which team, and the log it matches: projection version, events, last event."""
    ids = node.store.canonical_ids()
    of = (PROJECTION_VERSION, len(ids), ids[-1] if ids else None)
    return (str(node.home.root), node.team), of


def _tables_of(node: TeamNode) -> tuple[Any, ...] | None:
    """What the stored projection is of, by one small query: tables another process
    dropped or wrote with another core are rebuilt even when memory has the state."""
    wanted = ("projection_version", "events", "at")
    try:
        rows = node.db.query(
            "SELECT key, value FROM projection_meta WHERE key IN (?, ?, ?)", wanted
        )
    except Exception:  # no projection tables
        return None
    found = {str(k): json.loads(v) for k, v in rows}
    return tuple(found.get(k) for k in wanted)


def _remember(node: TeamNode, state: State) -> None:
    where, _ = _state_key(node)
    doc = state.doc
    _states[where] = (
        (doc.get("projection_version"), doc.get("events"), doc.get("at")),
        json.dumps(doc),
    )


def _stored_state(node: TeamNode, of: tuple[Any, ...]) -> State | None:
    if not has_tables(node.db):  # no projection tables yet
        return None
    stored = read_tables(node.db)
    doc = stored.doc
    if (doc.get("projection_version"), doc.get("events"), doc.get("at")) != of:
        return None
    _remember(node, stored)
    return stored


def _organization_of(config: Config, team: str) -> str | None:
    found = config.teams.get(team)
    return found.organization if found is not None else None


def node_key_draft(home: Home, config: Config, team: str, person: str) -> dict[str, Any]:
    """Unsigned `key.registered` of a node key, signed later with the person's passkey.

    `data.node` makes the key valid for this node's system events and `person`
    for that person's agent events (docs/spec-questions/0004, item 3). In a project
    of an organization, the key is that organization's (spec 08).
    """
    org = _organization_of(config, team)
    return {
        "type": "key.registered",
        "team": team,
        "actor": {"kind": "person", "person": person},
        "data": {
            "key": config.key,
            "key_class": "node",
            "person": person,
            "public_key": home.public_key(config, org),
            "node": config.node,
        },
    }


def encryption_key_draft(home: Home, config: Config, team: str, person: str) -> dict[str, Any]:
    """Unsigned `key.registered` of this node's X25519 key (created if missing).

    Signed later with the person's passkey, like the node key: a person decides
    which machines can read the team's separable content (decision 0047).
    """
    key = home.ensure_encryption_key(config, _organization_of(config, team))
    return {
        "type": "key.registered",
        "team": team,
        "actor": {"kind": "person", "person": person},
        "data": {
            "key": encryption_key_id_for(config.node),
            "key_class": "encryption",
            "person": person,
            "public_key": b64url_encode(key.public_key().public_bytes_raw()),
            "node": config.node,
        },
    }


def _team_of_log(repo: LogRepo) -> str:
    """The team id of a cloned log: the team of its single root `team.created`, or the
    organization of an organization log's `organization.created`."""
    teams = set()
    for rel in repo.event_files():
        try:
            event = parse_json((repo.path / rel).read_bytes())
        except FormatError:
            continue
        if (
            isinstance(event, dict)
            and event.get("type") in ("team.created", "organization.created")
            and event.get("parents") == []
            and isinstance(event.get("team"), str)
        ):
            teams.add(event["team"])
    if not teams:
        raise ConfigError("the log has no team.created yet; the team must be created first")
    if len(teams) > 1:
        raise ConfigError(f"the log holds several teams: {', '.join(sorted(teams))}")
    return str(teams.pop())


def join(
    home: Home, log_remote: str, person: str, organization: str | None = None
) -> tuple[str, SyncResult]:
    """Clone a team log, add the team to the config and import its events.

    A project of an organization (`organization`, or the one its log names) uses
    that organization's keys on this node, created here when missing (spec 08).
    """
    config = home.load()
    if organization is not None:
        check_organization(organization)
    staging = home.root / "teams" / f".join-{secrets.token_hex(4)}"
    repo = LogRepo(staging / "log", log_remote, config.node)
    try:
        repo.ensure()
        team = _team_of_log(repo)
        if team in config.teams:
            raise ConfigError(f"team {team} is already in the config")
        target = home.team_dir(team)
        if target.exists():
            raise ConfigError(f"{target} exists; remove it or pick another home")
        target.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(target)
    except GitError as exc:
        raise SyncError(str(exc)) from exc
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    config.teams[team] = TeamConfig(log_remote=log_remote, person=person)
    if organization is not None:
        set_organization(home, config, team, organization)
    home.save(config)
    from agatha_node.login import registered_public_key

    with TeamNode(home, team, config) as node:
        result = node.sync()
        doc = node.state().doc
        # An organization log (its state has `organization`, no `team`) is its own
        # organization's: the node signs there with that organization's key too.
        named = doc["team"].get("organization") if "team" in doc else team
        own = doc["keys"].get(config.key)
        registered = registered_public_key(node, own) if own is not None else None
    if named is not None and named != organization:
        if organization is not None:
            raise ConfigError(f"the log of {team} names organization {named}, not {organization}")
        if registered == home.public_key(config):
            # The log registers this node's own key (a project linked to its
            # organization after the fact, spec 08): keep it rather than make a new one.
            adopt_keys(home, config, named)
        set_organization(home, config, team, named)
        home.save(config)
    return team, result


def set_organization(home: Home, config: Config, team: str, organization: str) -> None:
    """Put `team` in `organization` in `config` (not saved) and make sure this node has
    that organization's node key. The team's own key files are not touched."""
    check_organization(organization)
    config.teams[team].organization = organization
    home.ensure_node_key(config, organization)


@dataclass
class Upgraded:
    """What `upgrade` changed: the organization, the key files moved or copied and the
    `repo.toml` files rewritten."""

    organization: str
    keys: list[Path] = field(default_factory=list)
    links: list[Path] = field(default_factory=list)


def _held_by_another_org(home: Home, key: Path) -> bool:
    """Whether an organization already has this key file's key: two organizations
    never share a public key (spec 08), so it is not copied to a second one."""
    text = key.read_bytes()
    return any(other.read_bytes() == text for other in home.keys_dir().glob(f"org_*/{key.name}"))


def _key_pairs(home: Home, config: Config, organization: str) -> list[tuple[Path, Path]]:
    """(the node's own key file, the organization's) for the node and encryption keys."""
    return [
        (home.key_path(config.node), home.key_path(config.node, organization)),
        (
            home.encryption_key_path(config.node),
            home.encryption_key_path(config.node, organization),
        ),
    ]


def adopt_keys(home: Home, config: Config, organization: str) -> list[Path]:
    """Make the node's own keys (those of its teams without an organization) the keys of
    `organization` on this node, hard-linked under `keys/<org>/`; the organization files
    it links. A key file is never overwritten, and a key another organization holds
    is not linked to a second one (spec 08: two organizations never share a key)."""
    linked = []
    for old, new in _key_pairs(home, config, organization):
        if old.exists() and not new.exists() and not _held_by_another_org(home, old):
            new.parent.mkdir(parents=True, exist_ok=True)
            os.link(old, new)  # the same key: still registered in the team's log
            linked.append(new)
    return linked


def upgrade(home: Home, team: str) -> Upgraded:
    """Move a team on this node into the organization its log names (spec 08,
    "Migration", step 4), keeping its registered keys.

    The node's own key files become the organization's: moved under `keys/<org>/`,
    or copied when another team without an organization still uses them. A key is
    never overwritten: when the organization already has keys on this node (another
    of its projects), this team uses those, and they need registering here. When the
    team's log registers this node's key id with another key, that would leave the
    team signing with a key it does not know: refused (docs/decisions/0147).
    """
    from agatha_node.login import registered_public_key
    from agatha_node.repos import RepoLink, link_path, read_link, write_link

    config = home.load()
    _, team_config = config.team(team)
    with TeamNode(home, team, config) as node:
        doc = fresh_state(node).doc
        organization = doc["team"].get("organization")
        own = doc["keys"].get(config.key)
        registered = registered_public_key(node, own) if own is not None else None
    if organization is None:
        raise ConfigError(
            f"the log of {team} names no organization: sign team.organization_set first "
            "(`agatha team organization`), then `agatha sync`"
        )
    if team_config.organization == organization:
        raise ConfigError(f"{team} is already in {organization} on this node")
    if team_config.organization is not None:
        raise ConfigError(f"{team} is in {team_config.organization} on this node")
    org_key = home.key_path(config.node, organization)
    if (
        registered is not None
        and org_key.exists()
        and home.public_key(config, organization) != registered
    ):
        raise ConfigError(
            f"{organization} has a node key of its own on this node, but the log of {team} "
            f"registers {config.key} with this node's key: {team} would sign with a key "
            f"it does not know. Found {organization} with `agatha org create --adopt-keys` "
            "on the node of a team that will join it"
        )
    upgraded = Upgraded(organization)
    still_used = any(t.organization is None for name, t in config.teams.items() if name != team)
    pairs = _key_pairs(home, config, organization)
    upgraded.keys = adopt_keys(home, config, organization)
    config.teams[team].organization = organization
    home.ensure_node_key(config, organization)
    home.save(config)
    if not still_used:
        for old, new in pairs:
            if new.exists():
                old.unlink(missing_ok=True)
    for path in team_config.repos:
        root = Path(path)
        if not link_path(root).exists():
            continue
        link = read_link(root)
        if link.team == team and link.organization != organization:
            write_link(root, RepoLink(link.team, link.repo, link.forge, organization))
            upgraded.links.append(link_path(root))
    return upgraded


FOUNDER_ROLES = ("decider", "dev")  # the founder already holds admin (spec-questions/0004)


@dataclass
class Founded:
    """Outcome of a signed `team.created` or `organization.created`: the store's verdict
    and what followed."""

    team: str
    result: AppendResult
    sync_error: str | None = None
    drafts: list[drafts.Draft] = field(default_factory=list)


def check_new_team(home: Home, team: str, log_remote: str) -> None:
    """The team is not on this node yet and its log remote is reachable and empty."""
    config = home.load()
    if team in config.teams or home.team_dir(team).exists():
        raise ConfigError(f"team {team} is already on this node")
    if not remote_is_empty(log_remote, home.root):
        raise ConfigError(
            f"the log remote {log_remote} already has a main branch; "
            "a new team needs an empty repository (to join a team: `agatha team join`)"
        )


def found(
    home: Home,
    draft: drafts.Draft,
    event: Mapping[str, Any],
    now_ms: Callable[[], int] = wall_ms,
) -> Founded:
    """Start a log on this node from its founder's signed `team.created` or
    `organization.created`.

    The event is checked first in a scratch store; only a valid one creates the
    log: config entry, store, log clone pushed to the empty remote, and the
    founder's next drafts: in a team or project log the `decider` and `dev` roles,
    and in every log this node's key. An organization log and the project logs that
    name an organization use that organization's keys (spec 08); in a project whose
    organization log is on this node, the founder's keys registered there are
    replicated (`agatha_node.replicas`) instead of registered again.
    """
    assert draft.pending_team and draft.log_remote is not None
    team, person = draft.team, draft.person
    scratch = SQLiteEventStore(":memory:")
    try:
        verdict = scratch.append(event)
    finally:
        scratch.close()
    if verdict.status is not Status.VALID:
        return Founded(team, verdict)
    check_new_team(home, team, draft.log_remote)
    organization = (
        team if event["type"] == "organization.created" else event["data"].get("organization")
    )
    config = home.load()
    config.teams[team] = TeamConfig(log_remote=draft.log_remote, person=person)
    if organization is not None:
        set_organization(home, config, team, organization)
    home.save(config)
    with TeamNode(home, team, config, now_ms) as node:
        founded = Founded(team, node.submit(event))
        # The log exists on this node from here on. If a later step fails, the
        # founder recovers with `agatha sync`, `role grant` and `key register --node`.
        drafts.remove(home, draft)
        node.refresh()
        if event["type"] == "team.created":
            for role in FOUNDER_ROLES:
                grant = {"person": person, "role": role, "scope": "team"}
                founded.drafts.append(node.draft("role.granted", grant))
        replicated = []
        if organization is not None and organization != team and organization in config.teams:
            from agatha_node.replicas import draft_replicas

            replicated = draft_replicas(home, config, organization, person, [team], person, now_ms)
        founded.drafts += replicated
        if not any(d.body["data"]["key"] == config.key for d in replicated):
            founded.drafts.append(node.draft("key.registered", node.key_draft()["data"]))
        try:
            node.sync()
        except SyncError as exc:
            founded.sync_error = str(exc)
    return founded


def invalid_rows(node: TeamNode) -> list[dict[str, Any]]:
    """Stored events that failed the structural check, for listing."""
    return [
        {"seq": r.seq, "id": r.id, "type": r.type, "reason": r.reason, "detail": r.detail}
        for r in node.store.rows(Status.INVALID)
    ]
