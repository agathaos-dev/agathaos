"""The relay, node side (docs/specs/07-hosted.md, "Relay"; docs/decisions/0144).

The git log stays the source of truth (decision `41c05d08…`); the relay only
shortens the time between an event being written and other nodes seeing it.
A node whose team config names a relay (`agatha relay set <url>`) runs one
`RelayClient` per team inside `agatha serve`:

- it subscribes to `/api/t/{team}/events/stream` over WebSocket and stores each
  relayed event as it stores events read from git (`LogStore.append`: the same
  checks, idempotent by id; valid, pending or invalid, never dropped);
- it posts to `/api/t/{team}/events/relay` the valid events stored on this node
  since it started (by any process: CLI, hooks, MCP, web) that it neither
  received from the relay nor imported from git; the git sync still pushes them;
- while every relayed team is subscribed, `agatha serve` syncs git
  `SUBSCRIBED_SYNC_FACTOR` times less often. With the relay down a node loses
  only latency: the client retries and the git sync goes on as before.

Requests are authenticated by the node key (`auth_header`, `check_auth`): an
Ed25519 signature over the team, the method, the path and the time, by a node
key registered and not revoked in the team log. The relay carries events only,
never separable content.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urlsplit

import httpx2
from agatha_core.crypto import ed25519_public_key
from agatha_core.encoding import b64url_decode, b64url_encode
from agatha_core.ids import event_path
from agatha_core.store import LogStore, postgres_schema
from agatha_core.validate import Status
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from websockets.exceptions import WebSocketException
from websockets.sync.client import ClientConnection, connect

from agatha_node.config import ConfigError, Home
from agatha_node.emit import wall_ms
from agatha_node.sync import file_id
from agatha_node.team import TeamNode, database_url

SCHEME = "Agatha-Node"
SKEW_MS = 300_000  # a signed request is good for five minutes either way
STREAM_PATH = "/api/t/{team}/events/stream"
POST_PATH = "/api/t/{team}/events/relay"
SUBSCRIBED_SYNC_FACTOR = 5  # git sync every 5 minutes instead of every minute
POLL_S = 0.2  # how long a client waits for a relayed event before posting its own
RETRY_S = (1.0, 2.0, 5.0, 10.0, 30.0)  # reconnection backoff
POST_TIMEOUT_S = 5.0

log = logging.getLogger("agatha.relay")


class RelayAuthError(Exception):
    """A relay request is not signed by a registered, unrevoked node key of the team."""


def check_relay_url(url: str) -> str:
    """A relay base URL: http(s), a host, no path, query or fragment."""
    parts = urlsplit(url)
    if parts.scheme not in ("https", "http") or not parts.netloc:
        raise ConfigError(f"relay {url!r} must be an http(s) URL such as https://app.example.com")
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        raise ConfigError(f"relay {url!r} must be an origin, without a path")
    return f"{parts.scheme}://{parts.netloc}"


def stream_url(relay: str, team: str) -> str:
    parts = urlsplit(relay)
    scheme = "wss" if parts.scheme == "https" else "ws"
    return f"{scheme}://{parts.netloc}{STREAM_PATH.format(team=team)}"


# -- authentication ------------------------------------------------------------


def auth_message(team: str, method: str, path: str, key: str, ms: int) -> bytes:
    return f"agatha-relay\n{team}\n{method.upper()} {path}\n{key}\n{ms}".encode()


def auth_header(
    team: str, method: str, path: str, key: str, private_key: Ed25519PrivateKey, ms: int
) -> str:
    """The `Authorization` value of a relay request signed by a node key."""
    signature = private_key.sign(auth_message(team, method, path, key, ms))
    return f"{SCHEME} key={key}, ms={ms}, sig={b64url_encode(signature)}"


def parse_auth(value: str | None) -> tuple[str, int, bytes] | None:
    if value is None or not value.startswith(SCHEME + " "):
        return None
    fields: dict[str, str] = {}
    for part in value[len(SCHEME) + 1 :].split(","):
        name, sep, text = part.strip().partition("=")
        if not sep:
            return None
        fields[name] = text
    try:
        return fields["key"], int(fields["ms"]), b64url_decode(fields["sig"])
    except (KeyError, ValueError):
        return None


def check_auth(
    header: str | None,
    team: str,
    method: str,
    path: str,
    doc: Mapping[str, Any],
    store: LogStore,
    now_ms: int,
) -> str:
    """The node key that signed a relay request; raise RelayAuthError otherwise.

    The key must be a node key in the projection `doc` of `team`, not revoked,
    and the signature recent; its public key comes from the registering event.
    """
    parsed = parse_auth(header)
    if parsed is None:
        raise RelayAuthError(f"relay requests need Authorization: {SCHEME} key=, ms=, sig=")
    key, ms, signature = parsed
    if abs(now_ms - ms) > SKEW_MS:
        raise RelayAuthError("the signed time is too far from the server's clock")
    key_doc = doc["keys"].get(key)
    if key_doc is None or key_doc["key_class"] != "node" or "revoked_by" in key_doc:
        raise RelayAuthError(f"{key} is not a registered node key of team {team}")
    registered = store.get(key_doc["registered_by"])
    assert registered is not None and registered.event is not None
    public = ed25519_public_key(b64url_decode(registered.event["data"]["public_key"]))
    try:
        public.verify(signature, auth_message(team, method, path, key, ms))
    except InvalidSignature as exc:
        raise RelayAuthError("the relay signature does not verify") from exc
    return key


# -- the client ----------------------------------------------------------------


def _new_rows(node: TeamNode, after: int) -> list[tuple[int, str, bytes]]:
    """Valid rows stored after `after`, read from the database (other processes write)."""
    rows = node.db.query(
        "SELECT seq, id, body FROM events WHERE seq > ? AND status = ? ORDER BY seq",
        (after, Status.VALID.value),
    )
    return [(int(seq), str(id_), bytes(body)) for seq, id_, body in rows]


def _last_seq(node: TeamNode) -> int:
    rows = node.db.query("SELECT max(seq) FROM events")
    return int(rows[0][0] or 0)


def _from_git(node: TeamNode) -> set[str]:
    if not node.db.table_exists("node_log_files"):
        return set()
    return {row[0] for row in node.db.query("SELECT path FROM node_log_files")}


class LastSeq:
    """The last `seq` of a team's events, read on one connection kept open: a client
    polling for new events opens no TeamNode while nothing was stored
    (docs/decisions/0186). None when the database cannot be read; the caller then
    opens the team."""

    def __init__(self, home: Home, team: str) -> None:
        self.home = home
        self.team = team
        self._conn: Any = None

    def _open(self) -> Any:
        url = database_url()
        if url is None:
            path = self.home.db_path(self.team)
            return sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        import psycopg
        from psycopg import sql

        conn = psycopg.connect(url, autocommit=True)
        schema = sql.Identifier(postgres_schema(self.team))
        conn.execute(sql.SQL("SET search_path TO {}").format(schema))
        return conn

    def __call__(self) -> int | None:
        try:
            if self._conn is None:
                self._conn = self._open()
            row = self._conn.execute("SELECT max(seq) FROM events").fetchone()
            return int(row[0] or 0)
        except Exception:
            self.close()
            return None

    def close(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


class RelayClient:
    """Subscribes one team of a node to its relay and posts the node's new events."""

    def __init__(
        self,
        home: Home,
        team: str,
        now_ms: Callable[[], int] = wall_ms,
        http: httpx2.Client | None = None,
    ) -> None:
        self.home = home
        self.team = team
        self.now_ms = now_ms
        config = home.load()
        relay = config.teams[team].relay
        if relay is None:
            raise ConfigError(f"team {team} has no relay; run `agatha relay set <url>`")
        self.relay = check_relay_url(relay)
        self.key = config.key
        self._private = home.private_key(config)
        self._config = config
        self.http = http or httpx2.Client(base_url=self.relay, timeout=POST_TIMEOUT_S)
        self.subscribed = threading.Event()
        self.received: set[str] = set()  # ids relayed to this node: never posted back
        self.posted = 0
        with self._node() as node:
            self._watermark = _last_seq(node)
        self._last_seq = LastSeq(home, team)
        self._checked: int | None = None  # the last seq when post_new last read rows

    def _node(self) -> TeamNode:
        return TeamNode(self.home, self.team, self._config, self.now_ms)

    def _auth(self, method: str, path: str) -> str:
        return auth_header(self.team, method, path, self.key, self._private, self.now_ms())

    def store_relayed(self, body: bytes) -> Status:
        """Store an event read from the relay as one read from git."""
        with self._node() as node:
            result = node.submit(body)
            if result.status is Status.VALID and not result.duplicate:
                node.refresh()
        event_id = file_id(body)
        if event_id is not None and not result.duplicate:
            self.received.add(event_id)
        return result.status

    def post_new(self) -> int:
        """Post the valid events stored since the last call that came from neither the
        relay nor git; return how many. Raises httpx2.HTTPError when the relay is down."""
        path = POST_PATH.format(team=self.team)
        last = self._last_seq()
        if last is not None and last == self._checked:
            return 0  # nothing stored since the last call
        with self._node() as node:
            rows = _new_rows(node, self._watermark)
            from_git = _from_git(node) if rows else set()
        sent = 0
        for seq, event_id, body in rows:
            if event_id in self.received:
                self.received.discard(event_id)
            elif event_path(event_id) not in from_git:
                response = self.http.post(
                    path,
                    content=body,
                    headers={
                        "Authorization": self._auth("POST", path),
                        "Content-Type": "application/json",
                    },
                )
                if response.status_code == 401:
                    raise RelayAuthError(response.text)
                sent += 1
            self._watermark = seq
        self._checked = last
        self.posted += sent
        return sent

    def connect(self) -> ClientConnection:
        path = STREAM_PATH.format(team=self.team)
        return connect(
            stream_url(self.relay, self.team),
            additional_headers={"Authorization": self._auth("GET", path)},
            open_timeout=POST_TIMEOUT_S,
            proxy=None,
        )

    def run(self, stop: threading.Event) -> None:
        """Until `stop`: subscribe, store relayed events, post new ones; reconnect on failure."""
        failures = 0
        while not stop.is_set():
            try:
                with self.connect() as ws:
                    self.subscribed.set()
                    failures = 0
                    log.info("team %s: subscribed to the relay at %s", self.team, self.relay)
                    self.post_new()  # what was written while unsubscribed
                    while not stop.is_set():
                        try:
                            message = ws.recv(timeout=POLL_S)
                        except TimeoutError:
                            message = None
                        if message is not None:
                            body = message.encode() if isinstance(message, str) else message
                            self.store_relayed(body)
                        self.post_new()
            except (OSError, WebSocketException, httpx2.HTTPError, RelayAuthError) as exc:
                log.warning("team %s: relay at %s unavailable: %s", self.team, self.relay, exc)
            except Exception:
                log.exception("team %s: relay client failed", self.team)
            finally:
                self.subscribed.clear()
                self._last_seq.close()
            stop.wait(RETRY_S[min(failures, len(RETRY_S) - 1)])
            failures += 1


class RelayClients:
    """The relay clients of a node's teams that name a relay, each in its own thread."""

    def __init__(self, home: Home, now_ms: Callable[[], int] = wall_ms) -> None:
        config = home.load()
        self.clients = [
            RelayClient(home, team, now_ms)
            for team in sorted(config.teams)
            if config.teams[team].relay is not None
        ]
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        for client in self.clients:
            thread = threading.Thread(
                target=client.run, args=(self._stop,), name=f"relay-{client.team}", daemon=True
            )
            thread.start()
            self._threads.append(thread)

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=timeout)

    def all_subscribed(self) -> bool:
        """True when there are clients and every one is subscribed: git can wait longer."""
        return bool(self.clients) and all(c.subscribed.is_set() for c in self.clients)
