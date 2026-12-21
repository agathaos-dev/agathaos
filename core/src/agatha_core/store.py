"""Event store: the append-only local log (docs/specs/01-core.md, "Store").

Rows are never deleted and their content never changes; SQLite triggers abort
any attempt. Only `status`, `reason` and `detail` may change: a pending row's to
valid or invalid, and an invalid row's to valid or pending when the node's
current rules check it again (`recheck_invalid`, docs/decisions/0204): a node
upgraded past rules that rejected an event accepts it then. A valid row never
changes. Invalid events are stored and listed, never dropped.

Rows are keyed by arrival (`seq`) and deduplicated by the digest of their
stored bytes, so a forged copy of an event (same id, other bytes) cannot block
the real one. At most one row per event id is valid.

Keys, team origins and team RP IDs used by the structural check are those
registered in the event's causal history
(docs/spec-questions/0003-history-for-structural-checks.md): origins of
`team.created` and of `team.origin_added`, RP IDs of `team.rp_id_added`.

`LogStore` holds these rules once; `SQLiteEventStore` and `PostgresEventStore`
only run its SQL (docs/decisions/0140). Postgres enforces the same append-only
rules with a trigger, and keeps each team in its own schema.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from agatha_core.canonical import FormatError, canonical_bytes, parse_json
from agatha_core.order import CanonicalOrder
from agatha_core.validate import (
    KeyInfo,
    Reason,
    Status,
    Verdict,
    check_structure,
    keys_declared_by,
    origins_declared_by,
    rp_ids_declared_by,
)

if TYPE_CHECKING:
    import psycopg

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    digest TEXT NOT NULL UNIQUE,
    id TEXT,
    body BLOB NOT NULL,
    type TEXT,
    received_at INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('valid', 'pending', 'invalid')),
    reason TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS events_valid_id ON events(id) WHERE status = 'valid';
CREATE INDEX IF NOT EXISTS events_id ON events(id);
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_rewrite
BEFORE UPDATE OF seq, digest, id, body, type, received_at ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
-- Replaces events_status_once, which let only pending rows change (decision 0204).
-- Both statements are idempotent: processes opening the database at once agree.
DROP TRIGGER IF EXISTS events_status_once;
CREATE TRIGGER IF NOT EXISTS events_status_moves
BEFORE UPDATE OF status, reason, detail ON events
WHEN NOT (
    (OLD.status = 'pending' AND NEW.status IN ('valid', 'invalid'))
    OR (OLD.status = 'invalid' AND NEW.status IN ('valid', 'pending'))
)
BEGIN SELECT RAISE(ABORT, 'only pending events change status, once'); END;
"""

# The same table and rules on Postgres (14 or later, for CREATE OR REPLACE TRIGGER).
POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    digest TEXT NOT NULL UNIQUE,
    id TEXT,
    body BYTEA NOT NULL,
    type TEXT,
    received_at BIGINT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('valid', 'pending', 'invalid')),
    reason TEXT NOT NULL,
    detail TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS events_valid_id ON events(id) WHERE status = 'valid';
CREATE INDEX IF NOT EXISTS events_id ON events(id);
CREATE OR REPLACE FUNCTION events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION 'events are append-only';
    END IF;
    IF (NEW.seq, NEW.digest, NEW.id, NEW.body, NEW.type, NEW.received_at)
        IS DISTINCT FROM (OLD.seq, OLD.digest, OLD.id, OLD.body, OLD.type, OLD.received_at) THEN
        RAISE EXCEPTION 'events are append-only';
    END IF;
    IF (NEW.status, NEW.reason, NEW.detail) IS DISTINCT FROM (OLD.status, OLD.reason, OLD.detail)
        AND NOT (
            (OLD.status = 'pending' AND NEW.status IN ('valid', 'invalid'))
            OR (OLD.status = 'invalid' AND NEW.status IN ('valid', 'pending'))
        ) THEN
        RAISE EXCEPTION 'only pending events change status, once';
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER events_guard BEFORE UPDATE OR DELETE ON events
FOR EACH ROW EXECUTE FUNCTION events_guard();
CREATE OR REPLACE TRIGGER events_no_truncate BEFORE TRUNCATE ON events
FOR EACH STATEMENT EXECUTE FUNCTION events_guard();
"""
_SCHEMA_NAME = re.compile(r"[a-z_][a-z0-9_]{0,62}")

_DUPLICATE = Verdict(Status.INVALID, Reason.DUPLICATE_ID, "another signature of an accepted event")


@dataclass(frozen=True)
class StoredEvent:
    seq: int
    id: str | None
    event: dict[str, Any] | None
    body: bytes
    type: str | None
    received_at: int
    status: Status
    reason: str
    detail: str


@dataclass(frozen=True)
class AppendResult:
    seq: int
    status: Status
    reason: str
    detail: str
    duplicate: bool = False
    resolved: tuple[int, ...] = field(default_factory=tuple)  # pending rows that changed


class EventStore(Protocol):
    def append(self, event: Mapping[str, Any] | bytes) -> AppendResult: ...
    def append_many(self, events: Iterable[Mapping[str, Any] | bytes]) -> list[AppendResult]: ...
    def get(self, event_id: str) -> StoredEvent | None: ...
    def rows(self, status: Status | None = None) -> Iterator[StoredEvent]: ...
    def valid_events(self) -> list[dict[str, Any]]: ...
    def heads(self) -> list[str]: ...


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _stored_bytes(event: Mapping[str, Any] | bytes) -> tuple[bytes, Any]:
    """Bytes to store (canonical when possible) and the parsed value, if any."""
    if isinstance(event, bytes):
        try:
            parsed = parse_json(event)
        except FormatError:
            return event, None
    else:
        parsed = event
    try:
        return canonical_bytes(parsed), parsed
    except FormatError:
        if isinstance(event, bytes):
            return event, parsed
        text = json.dumps(parsed, ensure_ascii=False, sort_keys=True, default=repr)
        return text.encode("utf-8"), parsed


class LogStore:
    """The store's rules on any SQL backend; subclasses run the statements.

    Statements use `?` placeholders. A subclass opens its connection and
    creates its schema, then calls `_start`.
    """

    def _start(self, now_ms: Callable[[], int]) -> None:
        self._now_ms = now_ms
        self._valid: dict[str, dict[str, Any]] = {}
        self._rows: dict[str, tuple[int, int]] = {}  # valid id -> (seq, received_at)
        self._digests: set[bytes] = set()  # of every row, so a copy is known without SQL
        self._order = CanonicalOrder()
        self._heads: set[str] = set()
        self._registrations: dict[str, list[str]] = defaultdict(list)  # key id -> event ids
        # Valid events declaring origins or RP IDs (origins_declared_by, rp_ids_declared_by).
        self._origins: list[str] = []
        # The declaring events (keys, origins, RP IDs) each valid event has in its causal
        # history or is, one bit per declaring event: the history check is a lookup.
        self._bits: dict[str, int] = {}  # declaring event -> its bit
        self._reach: dict[str, int] = {}
        self._waiting: dict[str, set[int]] = defaultdict(set)  # missing parent -> pending seqs
        self._depth = 0  # open append_many transactions
        self._load()

    # -- reading -------------------------------------------------------------

    def _row(self, row: tuple[Any, ...]) -> StoredEvent:
        seq, id_, body, type_, received_at, status, reason, detail = row
        try:
            event = parse_json(body)
        except FormatError:
            event = None
        return StoredEvent(
            seq=seq,
            id=id_,
            event=event if isinstance(event, dict) else None,
            body=bytes(body),
            type=type_,
            received_at=received_at,
            status=Status(status),
            reason=reason,
            detail=detail,
        )

    _COLUMNS = "seq, id, body, type, received_at, status, reason, detail"

    # -- backend ---------------------------------------------------------------

    def _fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        raise NotImplementedError

    def _fetchone(self, sql: str, params: tuple[Any, ...] = ()) -> tuple[Any, ...] | None:
        rows = self._fetchall(sql, params)
        return rows[0] if rows else None

    def _insert(self, sql: str, params: tuple[Any, ...]) -> int | None:
        """Run an INSERT in its own transaction (or the batch's); return the new row's
        `seq`, or None when it inserted nothing (ON CONFLICT DO NOTHING)."""
        raise NotImplementedError

    def _update(self, sql: str, params: tuple[Any, ...]) -> None:
        """Run an UPDATE in its own transaction."""
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def rows(self, status: Status | None = None) -> Iterator[StoredEvent]:
        """Stored rows in arrival order, optionally only those with a status."""
        if status is None:
            rows = self._fetchall(f"SELECT {self._COLUMNS} FROM events ORDER BY seq")
        else:
            rows = self._fetchall(
                f"SELECT {self._COLUMNS} FROM events WHERE status = ? ORDER BY seq",
                (status.value,),
            )
        for row in rows:
            yield self._row(row)

    def get(self, event_id: str) -> StoredEvent | None:
        """The valid row for an id, else the latest row claiming that id."""
        known = self._from_memory(event_id)
        if known is not None:
            return known
        row = self._fetchone(
            f"SELECT {self._COLUMNS} FROM events WHERE id = ? "
            "ORDER BY status = 'valid' DESC, seq DESC LIMIT 1",
            (event_id,),
        )
        return None if row is None else self._row(row)

    def _from_memory(self, event_id: str) -> StoredEvent | None:
        """The valid row of an id from the index: a valid row's body is its event's
        canonical bytes (`_stored_bytes`). None when the id is not valid here."""
        event = self._valid.get(event_id)
        if event is None:
            return None
        try:
            body = canonical_bytes(event)
        except FormatError:  # stored as received; read it back
            return None
        seq, received_at = self._rows[event_id]
        return StoredEvent(
            seq=seq,
            id=event_id,
            event=parse_json(body),  # a copy: callers may change it
            body=body,
            type=_text_or_none(event, "type"),
            received_at=received_at,
            status=Status.VALID,
            reason=Reason.NONE.value,
            detail="",
        )

    def valid_events(self) -> list[dict[str, Any]]:
        """Valid events in canonical order."""
        return [self._valid[i] for i in self._order.ids()]

    def canonical_ids(self) -> list[str]:
        return self._order.ids()

    def heads(self) -> list[str]:
        """Valid events without valid children: the parents of the next emitted event."""
        return sorted(self._heads)

    def __len__(self) -> int:
        row = self._fetchone("SELECT count(*) FROM events")
        assert row is not None
        return int(row[0])

    _STAMP = (
        "SELECT count(*), coalesce(max(seq), 0),"
        " coalesce(sum(CASE WHEN status = 'valid' THEN 1 ELSE 0 END), 0),"
        " coalesce(sum(CASE WHEN status = 'pending' THEN 1 ELSE 0 END), 0) FROM events"
    )

    def stamp(self) -> tuple[int, ...]:
        """Changes whenever a row is added or a row's status changes, by this store or
        another: one cheap query telling whether the in-memory index is still current."""
        row = self._fetchone(self._STAMP)
        assert row is not None
        return tuple(int(v) for v in row)

    def reload(self) -> None:
        """Read the index again from every row."""
        self._start(self._now_ms)

    def catch_up(self, known: tuple[int, ...]) -> tuple[int, ...]:
        """Bring the index up to the rows, given the stamp it last matched, and return
        the stamp it matches now. When rows were only added since, it reads just those;
        when a status changed or the table is another one, it reads every row again."""
        stamp = self.stamp()
        if stamp == known:
            return stamp
        added = [
            self._row(r)
            for r in self._fetchall(
                f"SELECT {self._COLUMNS} FROM events WHERE seq > ? ORDER BY seq", (known[1],)
            )
        ]
        stamp = self.stamp()
        valid = [r for r in added if r.status is Status.VALID and r.event is not None]
        pending = [r for r in added if r.status is Status.PENDING]
        expected = (
            known[0] + len(added),
            max([known[1], *(r.seq for r in added)]),
            known[2] + len(valid),
            known[3] + len(pending),
            *known[4:],
        )
        if stamp != expected or not self._accept_all(valid):
            self.reload()
            return stamp
        self._digests.update(_digest(r.body) for r in added)
        for row in pending:
            if row.event is None:
                continue
            for parent in row.event.get("parents", ()):
                if parent not in self._valid:
                    self._waiting[parent].add(row.seq)
        return stamp

    def _accept_all(self, rows: list[StoredEvent]) -> bool:
        """Accept valid rows (with their event), parents first; False when one's
        parents are not all valid (the index then needs every row again)."""
        waiting = [(r, r.event) for r in rows if r.event is not None]
        waiting = [(r, e) for r, e in waiting if e["id"] not in self._valid]
        while waiting:
            ready = [(r, e) for r, e in waiting if all(p in self._valid for p in e["parents"])]
            if not ready:
                return False
            for row, event in ready:
                self._accept(event, row.seq, row.received_at)
            waiting = [(r, e) for r, e in waiting if e["id"] not in self._valid]
        return True

    # -- writing -------------------------------------------------------------

    def append(self, event: Mapping[str, Any] | bytes) -> AppendResult:
        """Store an event as received and check it; resolve pending events it unblocks.

        A copy of a stored row costs one query, and a new event one statement: its
        insert does nothing when another store added the same bytes first."""
        body, parsed = _stored_bytes(event)
        raw = _digest(body)
        digest = raw.hex()
        if raw in self._digests:
            existing = self._existing(digest)
            if existing is not None:
                return existing

        event_dict = parsed if isinstance(parsed, dict) else None
        verdict = (
            self._check(event_dict)
            if event_dict is not None
            else Verdict(Status.INVALID, Reason.ENVELOPE_INVALID, "event is not a JSON object")
        )
        claimed_id = event_dict.get("id") if event_dict is not None else None
        if verdict.status is Status.VALID and claimed_id in self._valid:
            verdict = _DUPLICATE
        received_at = self._now_ms()
        inserted = self._insert(
            "INSERT INTO events (digest, id, body, type, received_at, status, reason, detail)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (digest) DO NOTHING",
            (
                digest,
                claimed_id if isinstance(claimed_id, str) else None,
                body,
                _text_or_none(event_dict, "type"),
                received_at,
                verdict.status.value,
                verdict.code.value,
                verdict.message,
            ),
        )
        self._digests.add(raw)
        if inserted is None:  # another store added these bytes since this index was read
            existing = self._existing(digest)
            assert existing is not None
            return existing
        seq = inserted
        resolved: list[int] = []
        if verdict.status is Status.VALID:
            assert event_dict is not None
            self._accept(event_dict, seq, received_at)
            resolved = self._resolve_pending(event_dict["id"])
        elif verdict.status is Status.PENDING:
            for parent in verdict.missing:
                self._waiting[parent].add(seq)
        return AppendResult(
            seq, verdict.status, verdict.code.value, verdict.message, False, tuple(resolved)
        )

    def append_many(self, events: Iterable[Mapping[str, Any] | bytes]) -> list[AppendResult]:
        """`append` each event, in one transaction."""
        with self._batch():
            return [self.append(event) for event in events]

    @contextmanager
    def _batch(self) -> Iterator[None]:
        """One transaction for the writes inside; the index is read again if it fails."""
        if self._depth:
            yield
            return
        self._depth += 1
        try:
            with self._transaction():
                yield
        except BaseException:
            self._depth -= 1
            self.reload()
            raise
        self._depth -= 1

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        raise NotImplementedError
        yield  # pragma: no cover

    def _existing(self, digest: str) -> AppendResult | None:
        row = self._fetchone(
            "SELECT seq, status, reason, detail FROM events WHERE digest = ?", (digest,)
        )
        if row is None:
            return None
        seq, status, reason, detail = row
        return AppendResult(seq, Status(status), reason, detail, duplicate=True)

    def _check(self, event: dict[str, Any]) -> Verdict:
        keys: dict[str, list[KeyInfo]] = {}
        origins: list[str] = []
        rp_ids: list[str] = []
        parents = event.get("parents")
        if isinstance(parents, list) and all(
            isinstance(p, str) and p in self._valid for p in parents
        ):
            keys, origins, rp_ids = self._history_context(event)
        return check_structure(event, self._valid, keys, origins, rp_ids)

    def _history_context(
        self, event: dict[str, Any]
    ) -> tuple[dict[str, list[KeyInfo]], list[str], list[str]]:
        """Keys (for the event's signing key), origins and RP IDs registered in its
        causal history. Its parents are valid."""
        history = self._reached(event["parents"])
        signature = event.get("signature")
        key_id = signature.get("key") if isinstance(signature, Mapping) else None
        keys: dict[str, list[KeyInfo]] = {}
        if isinstance(key_id, str):
            for registration in self._registrations.get(key_id, ()):
                if history >> self._bits[registration] & 1:
                    declared = keys_declared_by(self._valid[registration])
                    keys.setdefault(key_id, []).append(declared[key_id])
        declaring = [e for e in self._origins if history >> self._bits[e] & 1]
        origins = [o for e in declaring for o in origins_declared_by(self._valid[e])]
        rp_ids = [r for e in declaring for r in rp_ids_declared_by(self._valid[e])]
        return keys, origins, rp_ids

    def _reached(self, parents: Iterable[str]) -> int:
        """The declaring events in the history of an event with these (valid) parents."""
        found = 0
        for parent in parents:
            found |= self._reach[parent]
        return found

    def _accept(self, event: dict[str, Any], seq: int, received_at: int) -> None:
        event_id = event["id"]
        self._valid[event_id] = event
        self._rows[event_id] = (seq, received_at)
        self._order.insert(event)
        self._heads.difference_update(event["parents"])
        self._heads.add(event_id)
        self._index(event)

    def _index(self, event: dict[str, Any]) -> None:
        """Declarations and reach of a valid event whose parents are indexed."""
        event_id = event["id"]
        reach = self._reached(event["parents"])
        declared = keys_declared_by(event)
        for key_id in declared:
            self._registrations[key_id].append(event_id)
        if origins_declared_by(event) or rp_ids_declared_by(event):
            self._origins.append(event_id)
        elif not declared:
            self._reach[event_id] = reach
            return
        self._bits[event_id] = bit = len(self._bits)
        self._reach[event_id] = reach | 1 << bit

    def _resolve_pending(self, new_valid: str) -> list[int]:
        resolved: list[int] = []
        queue = [new_valid]
        while queue:
            parent = queue.pop()
            for stored in self._rows_at(sorted(self._waiting.pop(parent, ()))):
                seq = stored.seq
                if stored.status is not Status.PENDING or stored.event is None:
                    continue
                verdict = self._check(stored.event)
                if verdict.status is Status.PENDING:
                    for missing in verdict.missing:
                        self._waiting[missing].add(seq)
                    continue
                if verdict.status is Status.VALID and stored.event["id"] in self._valid:
                    verdict = _DUPLICATE
                self._update(
                    "UPDATE events SET status = ?, reason = ?, detail = ? WHERE seq = ?",
                    (verdict.status.value, verdict.code.value, verdict.message, seq),
                )
                resolved.append(seq)
                if verdict.status is Status.VALID:
                    self._accept(stored.event, seq, stored.received_at)
                    queue.append(stored.event["id"])
        return resolved

    def recheck_invalid(self) -> list[int]:
        """Check every invalid row again with this node's rules; return the seqs whose
        status changed, the pending rows they resolve included.

        A verdict comes from the rules of the node that stored the row: a node that ran
        an older core rejected events its catalog did not know yet, and every event
        after them stayed pending. Run after an upgrade (docs/decisions/0204). A row
        still invalid keeps its first reason; a second signature of an accepted event
        stays a duplicate."""
        changed: list[int] = []
        with self._batch():
            for row in list(self.rows(Status.INVALID)):
                event = row.event
                if event is None or row.reason == Reason.DUPLICATE_ID.value:
                    continue
                if not isinstance(event.get("id"), str) or event["id"] in self._valid:
                    continue
                verdict = self._check(event)
                if verdict.status is Status.INVALID:
                    continue
                self._update(
                    "UPDATE events SET status = ?, reason = ?, detail = ? WHERE seq = ?",
                    (verdict.status.value, verdict.code.value, verdict.message, row.seq),
                )
                changed.append(row.seq)
                if verdict.status is Status.VALID:
                    self._accept(event, row.seq, row.received_at)
                    changed += self._resolve_pending(event["id"])
                else:
                    for parent in verdict.missing:
                        self._waiting[parent].add(row.seq)
        return changed

    def _rows_at(self, seqs: list[int]) -> list[StoredEvent]:
        """The rows with these seqs, in that order, read in one query."""
        if not seqs:
            return []
        marks = ", ".join("?" * len(seqs))
        found = {
            r[0]: self._row(r)
            for r in self._fetchall(
                f"SELECT {self._COLUMNS} FROM events WHERE seq IN ({marks})", tuple(seqs)
            )
        }
        return [found[seq] for seq in seqs]

    def _load(self) -> None:
        self._digests = {bytes.fromhex(d) for (d,) in self._fetchall("SELECT digest FROM events")}
        referenced: set[str] = set()
        for row in self.rows(Status.VALID):
            if row.event is None:
                continue
            self._valid[row.event["id"]] = row.event
            self._rows[row.event["id"]] = (row.seq, row.received_at)
            referenced.update(row.event["parents"])
        self._order = CanonicalOrder.from_events(self._valid.values())
        self._heads = set(self._valid) - referenced
        for event_id in self._order.ids():
            self._index(self._valid[event_id])
        for row in self.rows(Status.PENDING):
            if row.event is None:
                continue
            for parent in row.event.get("parents", ()):
                if parent not in self._valid:
                    self._waiting[parent].add(row.seq)


class SQLiteEventStore(LogStore):
    """EventStore on SQLite. `path` may be ":memory:"."""

    def __init__(self, path: str = ":memory:", now_ms: Callable[[], int] = _now_ms) -> None:
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)
        self._start(now_ms)

    def _fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        return self.conn.execute(sql, params).fetchall()

    def _insert(self, sql: str, params: tuple[Any, ...]) -> int | None:
        if self._depth:
            cursor = self.conn.execute(sql, params)
        else:
            with self.conn:
                cursor = self.conn.execute(sql, params)
        if cursor.rowcount == 0:
            return None
        assert cursor.lastrowid is not None
        return cursor.lastrowid

    def _update(self, sql: str, params: tuple[Any, ...]) -> None:
        if self._depth:
            self.conn.execute(sql, params)
            return
        with self.conn:
            self.conn.execute(sql, params)

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with self.conn:
            yield

    def close(self) -> None:
        self.conn.close()


def postgres_schema(team: str) -> str:
    """The Postgres schema of a team: its id when that is a plain identifier, else a digest."""
    if _SCHEMA_NAME.fullmatch(team):
        return team
    return "t_" + hashlib.sha256(team.encode("utf-8")).hexdigest()[:24]


class PostgresEventStore(LogStore):
    """EventStore on Postgres, in schema `schema` (created when missing).

    `url` is a libpq connection string or URI. Needs the `postgres` extra
    (psycopg). The connection runs in autocommit, so each write is its own
    transaction, as with SQLite.
    """

    def __init__(self, url: str, schema: str, now_ms: Callable[[], int] = _now_ms) -> None:
        if not _SCHEMA_NAME.fullmatch(schema):
            raise ValueError(f"not a plain Postgres schema name: {schema!r}")
        try:
            import psycopg
            from psycopg import sql
        except ImportError as exc:  # pragma: no cover - depends on the install
            raise RuntimeError("PostgresEventStore needs psycopg: agathaos-core[postgres]") from exc
        self.schema = schema
        self.conn: psycopg.Connection[tuple[Any, ...]] = psycopg.connect(url, autocommit=True)
        try:
            with self.conn.transaction():
                # Two processes starting at once must not race on CREATE ... IF NOT EXISTS.
                self.conn.execute("SELECT pg_advisory_xact_lock(hashtext('agatha_core.store'))")
                self.conn.execute(
                    sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema))
                )
                # A plain SET outlives the transaction once it commits.
                self.conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))
                self.conn.execute(POSTGRES_SCHEMA)
        except BaseException:
            self.conn.close()
            raise
        self._start(now_ms)

    @staticmethod
    def _sql(statement: str) -> str:
        return statement.replace("?", "%s")

    def _fetchall(self, sql: str, params: tuple[Any, ...] = ()) -> list[tuple[Any, ...]]:
        return self.conn.execute(self._sql(sql), params).fetchall()

    def _insert(self, sql: str, params: tuple[Any, ...]) -> int | None:
        row = self.conn.execute(self._sql(sql) + " RETURNING seq", params).fetchone()
        return None if row is None else int(row[0])

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        with self.conn.transaction():
            yield

    def _update(self, sql: str, params: tuple[Any, ...]) -> None:
        self.conn.execute(self._sql(sql), params)

    # The table's oid too: a schema dropped and made again is another log.
    _STAMP = LogStore._STAMP.replace(
        " FROM events", ", 'events'::regclass::oid::bigint FROM events"
    )

    def close(self) -> None:
        self.conn.close()


def _digest(body: bytes) -> bytes:
    return hashlib.sha256(body).digest()


def _text_or_none(event: Mapping[str, Any] | None, name: str) -> str | None:
    value = event.get(name) if event is not None else None
    return value if isinstance(value, str) else None
