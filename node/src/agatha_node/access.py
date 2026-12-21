"""Entry and invitation codes, and account sessions (docs/decisions/0036, 0160).

Access and signing are separate (decision 5f7c3535): an account session lets a
person read, comment and draft for 30 days after its last use; only a passkey
assertion over the event decides.

A local node is entered once (decision ec1fecee): `agatha open` (and `inbox`,
`sign`, `settings`, the draft commands) prints `http://localhost:7340/<page>#s=<code>`
with a one-use entry code. Browsers never send the fragment to the server; the
page exchanges it once, at `POST /api/web/session`, for a local account session
of the node's person, carried by an HttpOnly cookie: later visits to localhost,
in any tab and after a restart, need no link until it ends. The node's API
token never leaves config.toml.

Codes are kept as files named by their SHA-256 under `web-codes/`, so the CLI
can issue them while `agatha serve` runs in another process. Redeeming deletes
the file: a code works once.

An invitation (decision 0066) is a code bound to one person of one team: the
Settings page issues it and the person opens
`http://localhost:7340/invite#c=<code>`. It is exchanged at
`POST /api/web/invitation` for an invitation session, which reaches only the
passkey registration of that person, once; an invitation code opens no account
session and an entry code no invitation.

A key request (decision 0129) is an invitation of this node's person to
themselves, made by `agatha key request --presence`: the passkey it creates is
registered by an admin on another node, from the request token, so nothing is
drafted here. On a hosted node it may be made for any person of the team.

A hosted node (docs/decisions/0139) opens no session from a code: a person signs
in with a passkey (`agatha_node.login`), which opens an account session for
that person in each of their teams.

`AccountSessions` keeps both kinds persisted, as the SHA-256 of an opaque token,
in a node-wide table (SQLite next to config.toml, or Postgres in the schema
`agatha_node`), never in the log: a session slides for 30 days of use, survives
a restart, is revocable from Settings, and ends at once when the log revokes its
person's key or roles.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import asdict, dataclass
from typing import Any

from agatha_core.sqldb import Database, PostgresDatabase, SQLiteDatabase
from fastapi import Request

from agatha_node.config import Home, write_private

CODE_TTL_MS = 15 * 60 * 1000
SESSION_TTL_S = 60 * 60  # an invitation session
# An account session slides: each use renews it for this long (decision 5f7c3535).
ACCOUNT_TTL_MS = 30 * 24 * 60 * 60 * 1000
TOUCH_MS = 60 * 1000  # a use renews the stored session at most once a minute
MAX_DEVICE = 200  # characters of the User-Agent kept to name a signed-in device
SESSIONS_SCHEMA = "agatha_node"  # Postgres schema of the node-wide tables


def bearer_token(request: Request) -> str | None:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token if scheme.lower() == "bearer" and token else None


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Invitation:
    """Who an invitation code or session is for: a person of a team, and who invited them.

    `request`: a key request of this node's person (decision 0129).
    """

    team: str
    person: str
    invited_by: str
    request: bool = False


def _issue(home: Home, now_ms: int, ttl_ms: int, extra: dict[str, Any]) -> str:
    folder = home.codes_dir
    if folder.is_dir():
        for path in folder.glob("*.json"):
            try:
                expires = json.loads(path.read_text(encoding="utf-8"))["expires_ms"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if isinstance(expires, int) and expires <= now_ms:
                path.unlink(missing_ok=True)
    code = secrets.token_urlsafe(24)
    doc = {"expires_ms": now_ms + ttl_ms, **extra}
    write_private(folder / f"{_digest(code)}.json", json.dumps(doc))
    return code


def issue_code(home: Home, now_ms: int, ttl_ms: int = CODE_TTL_MS) -> str:
    """A fresh one-use entry code (`agatha open`); expired codes are removed on the way."""
    return _issue(home, now_ms, ttl_ms, {})


def issue_invitation(
    home: Home, now_ms: int, invitation: Invitation, ttl_ms: int = CODE_TTL_MS
) -> str:
    """A fresh one-use invitation code for `invitation.person`, and its record."""
    code = _issue(home, now_ms, ttl_ms, {"invitation": asdict(invitation)})
    record = {**asdict(invitation), "issued_ms": now_ms, "expires_ms": now_ms + ttl_ms}
    write_private(home.invitations_dir / f"{_digest(code)}.json", json.dumps(record))
    return code


def _mark_used(home: Home, code: str, now_ms: int) -> None:
    path = home.invitations_dir / f"{_digest(code)}.json"
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if isinstance(record, dict):
        write_private(path, json.dumps({**record, "used_ms": now_ms}))


def invitation_states(home: Home, team: str, now_ms: int) -> dict[str, dict[str, Any]]:
    """The latest invitation of each person of `team` an admin invited (key requests
    are not theirs to follow): `sent`, `used` or `expired`, with when. Node-local,
    like the codes: the log records the passkey once its registration is signed.
    """
    latest: dict[str, dict[str, Any]] = {}
    folder = home.invitations_dir
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            person, issued = str(record["person"]), int(record["issued_ms"])
            expires = int(record["expires_ms"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if record.get("team") != team or record.get("request") is True:
            continue
        if person in latest and latest[person]["issued_ms"] >= issued:
            continue
        used = record.get("used_ms")
        state = "used" if isinstance(used, int) else "expired" if expires <= now_ms else "sent"
        latest[person] = {
            "person": person,
            "invited_by": str(record.get("invited_by", "")),
            "state": state,
            "issued_ms": issued,
            "expires_ms": expires,
            **({"used_ms": used} if isinstance(used, int) else {}),
        }
    return dict(sorted(latest.items()))


def _redeem(home: Home, code: str, now_ms: int) -> dict[str, Any] | None:
    """The document of a code that was issued and has not expired; `_take` uses it up.

    Read before it is taken, so a code of the other kind is left in place.
    """
    if not code or len(code) > 256:
        return None
    path = home.codes_dir / f"{_digest(code)}.json"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        expires = doc["expires_ms"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(doc, dict):
        return None
    return doc if isinstance(expires, int) and now_ms < expires else None


def _take(home: Home, code: str) -> bool:
    try:
        (home.codes_dir / f"{_digest(code)}.json").unlink()  # the first caller to unlink wins
    except OSError:
        return False
    return True


def redeem_code(home: Home, code: str, now_ms: int) -> bool:
    """True once for an entry code that was issued and has not expired (not an invitation)."""
    doc = _redeem(home, code, now_ms)
    if doc is None or "invitation" in doc:
        return False
    return _take(home, code)


def redeem_invitation(home: Home, code: str, now_ms: int) -> Invitation | None:
    """The invitation of a code that was issued and has not expired, once."""
    doc = _redeem(home, code, now_ms)
    if doc is None or "invitation" not in doc:
        return None
    found = doc["invitation"]
    try:
        invitation = Invitation(
            str(found["team"]),
            str(found["person"]),
            str(found["invited_by"]),
            found.get("request") is True,
        )
    except (KeyError, TypeError, AttributeError):
        return None
    if not _take(home, code):
        return None
    _mark_used(home, code, now_ms)
    return invitation


class InvitationSessions:
    """Invitation sessions: a token reaches one person's passkey registration, once."""

    def __init__(
        self, ttl_s: float = SESSION_TTL_S, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self.ttl_s = ttl_s
        self._clock = clock
        self._tokens: dict[str, tuple[float, Invitation]] = {}
        self._lock = threading.Lock()

    def mint(self, invitation: Invitation) -> str:
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock()
            self._tokens = {t: v for t, v in self._tokens.items() if v[0] > now}
            self._tokens[_digest(token)] = (now + self.ttl_s, invitation)
        return token

    def get(self, token: str) -> Invitation | None:
        with self._lock:
            found = self._tokens.get(_digest(token))
            return found[1] if found is not None and found[0] > self._clock() else None

    def end(self, token: str) -> None:
        with self._lock:
            self._tokens.pop(_digest(token), None)


@dataclass(frozen=True)
class Login:
    """Who a login session is for: a person of a team, signed in with a passkey."""

    team: str
    person: str
    key: str
    password: bool = False  # opened with a password: reads and drafts, never sets one


def wall_ms() -> int:
    return time.time_ns() // 1_000_000


_TABLE = """
CREATE TABLE IF NOT EXISTS account_sessions (
    id TEXT PRIMARY KEY,
    digest TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    logins TEXT NOT NULL,
    device TEXT NOT NULL,
    created_ms BIGINT NOT NULL,
    used_ms BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS email_invitations (
    id TEXT PRIMARY KEY,
    digest TEXT NOT NULL UNIQUE,
    team TEXT NOT NULL,
    person TEXT NOT NULL,
    email TEXT NOT NULL,
    invited_by TEXT NOT NULL,
    issued_ms BIGINT NOT NULL,
    expires_ms BIGINT NOT NULL,
    used_ms BIGINT
);
CREATE TABLE IF NOT EXISTS email_links (
    digest TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    expires_ms BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS account_passwords (
    person TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    key TEXT NOT NULL,
    hash TEXT NOT NULL
);
"""


def _logins_json(logins: tuple[Login, ...]) -> str:
    return json.dumps([asdict(x) for x in logins], sort_keys=True)


def _logins_of(text: str) -> tuple[Login, ...]:
    try:
        return tuple(
            Login(str(x["team"]), str(x["person"]), str(x["key"]), x.get("password") is True)
            for x in json.loads(text)
        )
    except (ValueError, KeyError, TypeError):
        return ()


class AccountSessions:
    """Account sessions, persisted as digests (decisions 5f7c3535 and ec1fecee).

    A `login` session (hosted node): one passkey sign-in opens it in every team its
    passkey belongs to (decision 438e6989), so it holds one `Login` per team; it
    ends, through `check`, as soon as none of its logins is a person with a role
    and an active presence key in the log. A `local` session (local node, from an
    entry code) is the node's person in every team of the node; it ends, through
    `local_check`, when the log revokes the node's key or the person's roles.
    Either ends `ttl_ms` after its last use, or when its person signs out or
    revokes it from Settings. A session never signs: a person event still takes a
    passkey assertion over that event.
    """

    def __init__(
        self,
        connect: Callable[[], AbstractContextManager[Database]],
        now_ms: Callable[[], int] = wall_ms,
        ttl_ms: int = ACCOUNT_TTL_MS,
        check: Callable[[Login], bool] | None = None,
    ) -> None:
        # The table is reached on first use, so a node starts while its database is
        # down (the server's `/health` reports it).
        self._connect = connect
        self.now_ms = now_ms
        self.ttl_ms = ttl_ms
        # Is this login still a person with a role and an active key? `api.create_app`
        # sets it from the log when it is None.
        self.check = check
        # Is the node's person still its person: node key and roles not revoked?
        self.local_check: Callable[[], bool] | None = None
        self._lock = threading.Lock()
        self._ready = False

    @classmethod
    def open(
        cls, home: Home, url: str | None = None, now_ms: Callable[[], int] = wall_ms
    ) -> AccountSessions:
        """The node's sessions: in Postgres at `url` (schema `agatha_node`, a connection
        per use, as the event stores), else in `sessions.db` next to config.toml,
        readable by its owner only."""
        if url is None:
            path = home.root / "sessions.db"
            kept: list[Database] = []

            @contextmanager
            def sqlite() -> Iterator[Database]:
                if not kept:
                    home.root.mkdir(parents=True, exist_ok=True)
                    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
                    kept.append(SQLiteDatabase(sqlite3.connect(path, check_same_thread=False)))
                yield kept[0]

            return cls(sqlite, now_ms)

        opened: list[Any] = []

        @contextmanager
        def postgres() -> Iterator[Database]:
            # One connection, reused: every use holds the sessions' lock already, and
            # connecting to a small Postgres costs more than the query
            # (docs/decisions/0182). A broken one is replaced on the next use.
            import psycopg
            from psycopg import sql

            if opened and (opened[0].closed or opened[0].broken):
                opened.clear()
            if not opened:
                pg = psycopg.connect(url, autocommit=True)
                pg.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(SESSIONS_SCHEMA)))
                opened.append(pg)
            try:
                yield PostgresDatabase(opened[0])
            except psycopg.OperationalError:
                opened.pop().close()
                raise

        return cls(postgres, now_ms)

    @contextmanager
    def _locked(self) -> Iterator[Database]:
        with self._lock, self._connect() as db:
            if not self._ready:
                if isinstance(db, PostgresDatabase):
                    with db.transaction():
                        db.execute("SELECT pg_advisory_xact_lock(hashtext('agatha_node.sessions'))")
                        db.execute(f"CREATE SCHEMA IF NOT EXISTS {SESSIONS_SCHEMA}")
                        db.execute(f"SET search_path TO {SESSIONS_SCHEMA}")
                        db.script(_TABLE)
                else:
                    db.script(_TABLE)
                self._ready = True
            with db.transaction():
                yield db

    def database(self) -> AbstractContextManager[Database]:
        """The node-wide database, in one transaction under the sessions' lock: the
        email invitations and sign-in links of `agatha_node.invites` live beside the
        sessions."""
        return self._locked()

    @property
    def ttl_s(self) -> int:
        return self.ttl_ms // 1000

    def mint(self, *logins: Login, device: str = "") -> str:
        """A login session for `logins` (hosted node)."""
        if not logins:
            raise ValueError("a login session needs at least one login")
        return self._mint("login", logins, device)

    def mint_local(self, device: str = "") -> str:
        """A local session of the node's person (local node, from an entry code)."""
        return self._mint("local", (), device)

    def _mint(self, kind: str, logins: tuple[Login, ...], device: str) -> str:
        token = secrets.token_urlsafe(32)
        now = self.now_ms()
        with self._locked() as db:
            db.execute("DELETE FROM account_sessions WHERE used_ms <= ?", (now - self.ttl_ms,))
            db.execute(
                "INSERT INTO account_sessions "
                "(id, digest, kind, logins, device, created_ms, used_ms) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    "as_" + secrets.token_hex(8),
                    _digest(token),
                    kind,
                    _logins_json(logins),
                    device[:MAX_DEVICE],
                    now,
                    now,
                ),
            )
        return token

    def _row(self, db: Database, token: str) -> tuple[str, str, tuple[Login, ...], int] | None:
        rows = db.query(
            "SELECT id, kind, logins, used_ms FROM account_sessions WHERE digest = ?",
            (_digest(token),),
        )
        if not rows:
            return None
        session_id, kind, logins, used = rows[0]
        return str(session_id), str(kind), _logins_of(str(logins)), int(used)

    def _standing(
        self, db: Database, session_id: str, kind: str, logins: tuple[Login, ...]
    ) -> tuple[Login, ...] | None:
        """What still stands of a session: its logins (none for a local session), or
        None when it ended. A login that fails `check` is removed for good, and a
        session left with none, or a local one failing `local_check`, is deleted: a
        key or role revoked in the log ends it at once."""
        return self._settle(db, session_id, logins, self._kept(kind, logins))

    def _kept(self, kind: str, logins: tuple[Login, ...]) -> tuple[Login, ...] | None:
        """The logins of a session that still stand in the logs (`()` for a local
        session that stands), None when none does. It reads the logs, so `_use` calls
        it outside the lock (docs/decisions/0182)."""
        if kind == "local":
            return () if self.local_check is None or self.local_check() else None
        kept = tuple(x for x in logins if self.check is None or self.check(x))
        return kept or None

    def _settle(
        self,
        db: Database,
        session_id: str,
        logins: tuple[Login, ...],
        kept: tuple[Login, ...] | None,
    ) -> tuple[Login, ...] | None:
        """Store what `_kept` found: delete an ended session, drop fallen logins."""
        if kept is None:
            db.execute("DELETE FROM account_sessions WHERE id = ?", (session_id,))
            return None
        if kept and kept != logins:
            db.execute(
                "UPDATE account_sessions SET logins = ? WHERE id = ?",
                (_logins_json(kept), session_id),
            )
        return kept

    def _use(self, token: str | None, kind: str) -> tuple[tuple[Login, ...] | None, bool]:
        """The standing logins of a live session of `kind`, None otherwise; renews it.
        With whether this use renewed it (its cookie is then renewed too)."""
        if not token:
            return None, False
        now = self.now_ms()
        with self._locked() as db:
            found = self._row(db, token)
            if found is None or found[1] != kind:
                return None, False
            session_id, _, logins, used = found
            if used <= now - self.ttl_ms:
                db.execute("DELETE FROM account_sessions WHERE id = ?", (session_id,))
                return None, False
        # Reading the logs takes the longest: concurrent requests must not wait on it
        # under the lock, which every signed-in request takes.
        kept = self._kept(kind, logins)
        with self._locked() as db:
            now_found = self._row(db, token)
            if now_found is None:  # ended meanwhile
                return None, False
            if kept:  # a login another request removed meanwhile stays removed
                kept = tuple(x for x in kept if x in now_found[2]) or None
            logins = now_found[2]
            kept = self._settle(db, session_id, logins, kept)
            renewed = kept is not None and now - used >= TOUCH_MS
            if renewed:
                db.execute(
                    "UPDATE account_sessions SET used_ms = ? WHERE id = ?", (now, session_id)
                )
            return kept, renewed

    def all(self, token: str | None) -> tuple[Login, ...]:
        """The standing logins of a login session; this use renews it."""
        return self.all_renewed(token)[0]

    def all_renewed(self, token: str | None) -> tuple[tuple[Login, ...], bool]:
        """`all`, with whether this use renewed the session (its cookie slides then)."""
        kept, renewed = self._use(token, "login")
        return kept or (), renewed

    def local(self, token: str | None) -> bool:
        """True for a live local session of the node's person; this use renews it."""
        return self.local_renewed(token)[0]

    def local_renewed(self, token: str | None) -> tuple[bool, bool]:
        """`local`, with whether this use renewed the session."""
        kept, renewed = self._use(token, "local")
        return kept is not None, renewed

    def of_request(self, request: Request, token: str | None) -> tuple[Login, ...]:
        """`all` for a request's session, checked once per request. A renewal is noted
        in `request.state.renewed`, so the cookie slides with no database access after
        the route (docs/decisions/0184)."""
        if not hasattr(request.state, "logins"):
            found, renewed = self.all_renewed(token)
            request.state.logins = found
            if renewed:
                request.state.renewed = True
        logins: tuple[Login, ...] = request.state.logins
        return logins

    def local_of_request(self, request: Request, token: str | None) -> bool:
        """`local` for a request's session, checked once per request, as `of_request`."""
        if not hasattr(request.state, "local"):
            local, renewed = self.local_renewed(token)
            request.state.local = local
            if renewed:
                request.state.renewed = True
        return bool(request.state.local)

    def get(self, token: str | None, team: str | None = None) -> Login | None:
        """The login of `team` in this session (any team's, the first, when None)."""
        return next((x for x in self.all(token) if team is None or x.team == team), None)

    def end(self, token: str | None) -> None:
        if token:
            with self._locked() as db:
                db.execute("DELETE FROM account_sessions WHERE digest = ?", (_digest(token),))

    def _mine(
        self, db: Database, token: str
    ) -> list[tuple[str, tuple[Login, ...], str, int, int, bool]]:
        """Live sessions of the person this session is: every local session for a local
        one, the login sessions of the same persons (in their team) for a login one."""
        own = self._row(db, token)
        if own is None:
            return []
        who = {(x.team, x.person) for x in own[2]}
        now = self.now_ms()
        found = []
        for session_id, kind, logins, device, created, used, digest in db.query(
            "SELECT id, kind, logins, device, created_ms, used_ms, digest "
            "FROM account_sessions ORDER BY used_ms DESC, id"
        ):
            parsed = _logins_of(str(logins))
            if int(used) <= now - self.ttl_ms or kind != own[1]:
                continue
            if kind == "login" and not who & {(x.team, x.person) for x in parsed}:
                continue
            kept = self._standing(db, str(session_id), str(kind), parsed)
            if kept is not None:
                found.append(
                    (
                        str(session_id),
                        kept,
                        str(device),
                        int(created),
                        int(used),
                        digest == _digest(token),
                    )
                )
        return found

    def listed(self, token: str | None) -> list[dict[str, Any]]:
        """The signed-in devices of this session's person, most recently used first."""
        if not (self.all(token) or self.local(token)):
            return []
        assert token is not None
        with self._locked() as db:
            return [
                {
                    "id": session_id,
                    "device": device,
                    "logins": [asdict(x) for x in logins],
                    "created_ms": created,
                    "used_ms": used,
                    "expires_ms": used + self.ttl_ms,
                    "current": current,
                }
                for session_id, logins, device, created, used, current in self._mine(db, token)
            ]

    def revoke(self, token: str | None, session_id: str) -> bool:
        """End one session of this session's person (this one included); False when
        there is no such session."""
        if not (self.all(token) or self.local(token)):
            return False
        assert token is not None
        with self._locked() as db:
            if session_id not in {found[0] for found in self._mine(db, token)}:
                return False
            db.execute("DELETE FROM account_sessions WHERE id = ?", (session_id,))
            return True
