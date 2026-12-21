"""Node-local SQL tables on SQLite or Postgres, and the projection tables.

A node keeps caches next to its events: the projection tables, the log files
it imported and its ingestion cursors. `Database` runs their statements on
either backend (docs/decisions/0140). Statements use `?` placeholders and SQL
both backends accept (`ON CONFLICT ... DO UPDATE`, `ON CONFLICT DO NOTHING`).

On Postgres the database shares the event store's connection, so a team's
node tables sit in the team's schema next to its events.

The projection tables are created once and written as a diff against what they
hold (docs/decisions/0185): each write leaves a new token in `projection_meta`
(key `projection_writer`, not part of the State), and this process remembers
what it wrote under that token. Tables whose token it does not know (another
process wrote them, or they were read, dropped or written by an earlier core,
which drops the token with the table) get every row written.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from agatha_core.canonical import canonical_json
from agatha_core.projection import ENTITY_KINDS, State

if TYPE_CHECKING:
    import psycopg

Row = tuple[Any, ...]


@dataclass(frozen=True)
class _Written:
    """The projection rows a write left, by a digest of each row's value, and the
    token it left in `projection_meta`."""

    token: str
    entities: dict[tuple[str, str], bytes]
    meta: dict[str, bytes]


class Database:
    """Statements on a node's tables. `execute` outside `transaction` commits at once."""

    _has_tables = False  # once seen; `drop_tables` forgets it

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[Row]:
        raise NotImplementedError

    def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        raise NotImplementedError

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        raise NotImplementedError

    def script(self, sql: str) -> None:
        """Several statements without parameters (CREATE TABLE IF NOT EXISTS ...)."""
        raise NotImplementedError

    @contextmanager
    def transaction(self) -> Iterator[None]:
        raise NotImplementedError
        yield  # pragma: no cover

    def table_exists(self, name: str) -> bool:
        raise NotImplementedError

    def lock_writers(self, table: str) -> None:
        """Inside a transaction, keep other writers of `table` out until it ends."""
        raise NotImplementedError


class SQLiteDatabase(Database):
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self._depth = 0

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[Row]:
        return self.conn.execute(sql, params).fetchall()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        self.conn.execute(sql, params)
        if self._depth == 0:
            self.conn.commit()

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        self.conn.executemany(sql, rows)
        if self._depth == 0:
            self.conn.commit()

    def script(self, sql: str) -> None:
        self.conn.executescript(sql)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        if self._depth:
            yield
            return
        self.conn.commit()
        self.conn.execute("BEGIN")
        self._depth += 1
        try:
            yield
        except BaseException:
            self.conn.rollback()
            raise
        else:
            self.conn.commit()
        finally:
            self._depth -= 1

    def table_exists(self, name: str) -> bool:
        return bool(
            self.query("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,))
        )

    def lock_writers(self, table: str) -> None:
        # A write takes the database's write lock now, before anything is read.
        self.execute(f"UPDATE {table} SET rowid = rowid WHERE 0")


class PostgresDatabase(Database):
    """On a psycopg connection in autocommit, whose search_path is the team's schema."""

    def __init__(self, conn: psycopg.Connection[tuple[Any, ...]]) -> None:
        self.conn = conn

    @staticmethod
    def _sql(statement: str) -> str:
        return statement.replace("?", "%s")

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[Row]:
        return self.conn.execute(self._sql(sql), params).fetchall()

    def execute(self, sql: str, params: Sequence[Any] = ()) -> None:
        self.conn.execute(self._sql(sql), params)

    def executemany(self, sql: str, rows: Iterable[Sequence[Any]]) -> None:
        with self.conn.cursor() as cursor:
            cursor.executemany(self._sql(sql), list(rows))

    def script(self, sql: str) -> None:
        self.conn.execute(sql)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.conn.transaction():
            yield

    def table_exists(self, name: str) -> bool:
        return bool(
            self.query(
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_name = ?",
                (name,),
            )
        )

    def lock_writers(self, table: str) -> None:
        # EXCLUSIVE lets readers in (ACCESS SHARE), not other writers.
        self.execute(f"LOCK TABLE {table} IN EXCLUSIVE MODE")


def database(conn: Database | sqlite3.Connection) -> Database:
    return SQLiteDatabase(conn) if isinstance(conn, sqlite3.Connection) else conn


# -- projection tables ---------------------------------------------------------

PROJECTION_TABLES = ("projection_meta", "projection_entities")
_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS projection_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS projection_entities (
    kind TEXT NOT NULL, id TEXT NOT NULL, doc TEXT NOT NULL, PRIMARY KEY (kind, id));
"""
_TOKEN = "projection_writer"  # the meta row of the last write's token, as JSON text

# What this process wrote, by the token it left; a token is random, so tables
# holding one hold what is remembered under it. One entry per set of tables.
_WRITES: dict[str, _Written] = {}
_WRITES_LOCK = threading.Lock()
_WRITES_KEPT = 32


def drop_tables(conn: Database | sqlite3.Connection) -> None:
    """Drop the projection tables. The event log is untouched."""
    db = database(conn)
    db._has_tables = False
    with db.transaction():
        for table in PROJECTION_TABLES:
            db.execute(f"DROP TABLE IF EXISTS {table}")


def write_tables(conn: Database | sqlite3.Connection, state: State) -> None:
    """Make the projection tables hold a state, atomically.

    Only rows whose value changed are written when the tables hold what this
    process last wrote to them; otherwise every row is, and the tables are made
    when missing.
    """
    db = database(conn)
    doc = state.doc
    entities = {
        (kind, entity_id): entity
        for kind in ENTITY_KINDS
        for entity_id, entity in doc[kind].items()
    }
    meta = {key: value for key, value in doc.items() if key not in ENTITY_KINDS}
    written = _Written(
        secrets.token_hex(16),
        {k: _digest(v) for k, v in entities.items()},
        {k: _digest(v) for k, v in meta.items()},
    )
    try:
        previous = _write(db, written, entities, meta)
    except Exception:  # no tables, or some of them dropped: make them, write every row
        db.script(_TABLES_SQL)
        previous = _write(db, written, entities, meta, every_row=True)
    db._has_tables = True
    with _WRITES_LOCK:
        if previous is not None:
            _WRITES.pop(previous, None)
        _WRITES[written.token] = written
        while len(_WRITES) > _WRITES_KEPT:
            del _WRITES[next(iter(_WRITES))]


def _write(
    db: Database,
    written: _Written,
    entities: Mapping[tuple[str, str], Any],
    meta: Mapping[str, Any],
    every_row: bool = False,
) -> str | None:
    """One write of the tables, in a transaction; the token it replaced, if known."""
    with db.transaction():
        db.lock_writers("projection_meta")
        found = db.query("SELECT value FROM projection_meta WHERE key = ?", (_TOKEN,))
        with _WRITES_LOCK:
            previous = _WRITES.get(json.loads(found[0][0])) if found and not every_row else None
        if previous is None:
            for table in PROJECTION_TABLES:
                db.execute(f"DELETE FROM {table}")
            db.execute(
                "INSERT INTO projection_meta (key, value) VALUES (?, ?)",
                (_TOKEN, json.dumps(written.token)),
            )
        else:
            db.execute(
                "UPDATE projection_meta SET value = ? WHERE key = ?",
                (json.dumps(written.token), _TOKEN),
            )
        _write_diff(
            db,
            "projection_entities",
            ("kind", "id"),
            "doc",
            entities,
            previous.entities if previous is not None else {},
            written.entities,
            lambda key: key,
        )
        _write_diff(
            db,
            "projection_meta",
            ("key",),
            "value",
            meta,
            previous.meta if previous is not None else {},
            written.meta,
            lambda key: (key,),
        )
    return previous.token if previous is not None else None


def _write_diff[K](
    db: Database,
    table: str,
    keys: tuple[str, ...],
    column: str,
    values: Mapping[K, Any],
    before: Mapping[K, bytes],
    after: Mapping[K, bytes],
    columns: Callable[[K], tuple[Any, ...]],
) -> None:
    """Delete the rows gone since `before`, upsert those new or changed."""
    where = " AND ".join(f"{k} = ?" for k in keys)
    gone = [columns(k) for k in before if k not in after]
    if gone:
        db.executemany(f"DELETE FROM {table} WHERE {where}", gone)
    changed = [
        (*columns(k), canonical_json(values[k])) for k, d in after.items() if before.get(k) != d
    ]
    if changed:
        names = ", ".join((*keys, column))
        marks = ", ".join("?" * (len(keys) + 1))
        db.executemany(
            f"INSERT INTO {table} ({names}) VALUES ({marks}) ON CONFLICT ({', '.join(keys)})"
            f" DO UPDATE SET {column} = excluded.{column}",
            changed,
        )


def _digest(value: Any) -> bytes:
    """Of a JSON value, to tell whether it changed. `json` encodes in C, unlike the
    canonical form; equal text means equal values, and the same value with its keys
    in another order only costs one more write."""
    return hashlib.blake2b(_ENCODE(value).encode("utf-8"), digest_size=16).digest()


_ENCODE = json.JSONEncoder(separators=(",", ":"), check_circular=False).encode


def has_tables(conn: Database | sqlite3.Connection) -> bool:
    db = database(conn)
    if not db._has_tables:
        db._has_tables = all(db.table_exists(table) for table in PROJECTION_TABLES)
    return db._has_tables


def read_tables(conn: Database | sqlite3.Connection) -> State:
    """The state stored in the projection tables (see `has_tables`). The next
    `write_tables` writes every row, so tables changed by hand are repaired."""
    db = database(conn)
    doc: dict[str, Any] = {kind: {} for kind in ENTITY_KINDS}
    for kind, entity_id, entity in db.query(
        "SELECT kind, id, doc FROM projection_entities ORDER BY kind, id"
    ):
        doc[kind][entity_id] = json.loads(entity)
    for key, value in db.query("SELECT key, value FROM projection_meta ORDER BY key"):
        if key == _TOKEN:
            with _WRITES_LOCK:
                _WRITES.pop(json.loads(value), None)
        else:
            doc[key] = json.loads(value)
    return State(doc)
