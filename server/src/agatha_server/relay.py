"""The relay, server side (docs/specs/07-hosted.md, "Relay"; docs/decisions/0144).

A node posts each event it writes to `POST /api/t/{team}/events/relay`; the
server stores it like any received event (core's structural and signature
checks; valid, pending or invalid, never dropped: invariant 2) and fans out over
`/api/t/{team}/events/stream` only what became valid: the event itself and the
pending events it resolved. Invalid and pending events are stored and flagged,
never fanned out. Both routes are authenticated by a node key of the team
(agatha_node.relay.check_auth).

The relay never orders, rewrites or drops events, and git stays the source of
truth: the server's own sync loop exports every valid event its clone lacks, so
a relayed event its writer never pushed reaches the git log at the next round.
The team plays the project until projects exist (phase 10).
"""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress

from agatha_core.validate import Status
from agatha_node.api import STATUS_CODES, ConfigCache
from agatha_node.config import Home
from agatha_node.emit import wall_ms
from agatha_node.relay import POST_PATH, STREAM_PATH, RelayAuthError, check_auth
from agatha_node.team import TeamNode, fresh_state
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

log = logging.getLogger("agatha.relay")

POLICY_VIOLATION = 1008  # WebSocket close code for a refused subscription


QUEUE_MAX = 256  # event bodies waiting for one subscriber (docs/decisions/0186)

# A subscriber's queue: event bodies, then None when its stream must end.
Subscription = asyncio.Queue[bytes | None]


class Hub:
    """Subscribers per team: one bounded queue of event bodies per WebSocket connection."""

    def __init__(self, queue_max: int = QUEUE_MAX) -> None:
        self.queue_max = queue_max
        self._subscribers: dict[str, set[Subscription]] = defaultdict(set)

    def subscribe(self, team: str) -> Subscription:
        queue: Subscription = asyncio.Queue(self.queue_max + 1)  # room for the end
        self._subscribers[team].add(queue)
        return queue

    def unsubscribe(self, team: str, queue: Subscription) -> None:
        self._subscribers[team].discard(queue)

    def subscribers(self, team: str) -> int:
        return len(self._subscribers[team])

    def publish(self, team: str, bodies: list[bytes]) -> None:
        """Hand valid events to every subscriber of the team (from the event loop). A
        subscriber `queue_max` events behind is dropped: its stream ends, so its node
        syncs over git again and subscribes anew, instead of the server holding an
        unbounded backlog for it."""
        for queue in list(self._subscribers[team]):
            for body in bodies:
                if queue.qsize() >= self.queue_max:
                    self.unsubscribe(team, queue)
                    while not queue.empty():
                        queue.get_nowait()
                    queue.put_nowait(None)
                    behind = self.queue_max
                    log.info("relay subscriber of %s dropped: %d events behind", team, behind)
                    break
                queue.put_nowait(body)


def valid_bodies(node: TeamNode, seqs: list[int]) -> list[bytes]:
    """The stored bodies of the rows among `seqs` that are valid, in arrival order."""
    if not seqs:
        return []
    marks = ", ".join("?" for _ in seqs)
    rows = node.db.query(
        f"SELECT body FROM events WHERE seq IN ({marks}) AND status = ? ORDER BY seq",
        (*seqs, Status.VALID.value),
    )
    return [bytes(row[0]) for row in rows]


def add_routes(app: FastAPI, home: Home, hub: Hub, now_ms: Callable[[], int] = wall_ms) -> None:
    """The relay routes. The caller moves them ahead of the web app's catch-all mount
    (create_server_app)."""
    configs = ConfigCache(home, home.load())

    @contextmanager
    def open_team(team: str) -> Iterator[TeamNode | None]:
        config = configs.get()
        if team not in config.teams:
            yield None
            return
        node = TeamNode(home, team, config, now_ms)
        try:
            yield node
        finally:
            node.close()

    def authorize(node: TeamNode, header: str | None, method: str, path: str) -> str:
        doc = fresh_state(node).doc
        return check_auth(header, node.team, method, path, doc, node.store, now_ms())

    # The routes read the body and talk to subscribers on the event loop; what reads
    # the store runs in the threadpool (docs/decisions/0184).

    @app.post(POST_PATH, include_in_schema=False)
    async def post_relayed(team: str, request: Request) -> JSONResponse:
        body = await request.body()
        response, fanned = await run_in_threadpool(stored, team, request, body)
        hub.publish(team, fanned)
        return response

    def stored(team: str, request: Request, body: bytes) -> tuple[JSONResponse, list[bytes]]:
        path = POST_PATH.format(team=team)
        with open_team(team) as node:
            if node is None:
                raise HTTPException(404, f"team {team} is not on this server")
            try:
                authorize(node, request.headers.get("authorization"), "POST", path)
            except RelayAuthError as exc:
                raise HTTPException(401, str(exc)) from exc
            result = node.submit(body)
            fanned: list[bytes] = []
            if not result.duplicate and (result.status is Status.VALID or result.resolved):
                node.refresh()
                fanned = valid_bodies(node, [result.seq, *result.resolved])
        response = JSONResponse(
            {
                "seq": result.seq,
                "status": result.status.value,
                "reason": result.reason,
                "detail": result.detail,
                "duplicate": result.duplicate,
                "relayed": len(fanned),
            },
            status_code=200 if result.duplicate else STATUS_CODES[result.status],
        )
        return response, fanned

    def refused(team: str, header: str | None) -> str | None:
        """Why a subscription to `team` is refused, or None."""
        path = STREAM_PATH.format(team=team)
        with open_team(team) as node:
            try:
                if node is None:
                    raise RelayAuthError(f"team {team} is not on this server")
                authorize(node, header, "GET", path)
            except RelayAuthError as exc:
                return str(exc)
        return None

    @app.websocket(STREAM_PATH)
    async def stream(websocket: WebSocket, team: str) -> None:
        reason = await run_in_threadpool(refused, team, websocket.headers.get("authorization"))
        if reason is not None:
            log.info("relay subscription to %s refused: %s", team, reason)
            await websocket.close(code=POLICY_VIOLATION)
            return
        queue = hub.subscribe(team)
        await websocket.accept()

        async def pump() -> None:
            while True:
                body = await queue.get()
                if body is None:  # dropped by the hub: too far behind
                    return
                await websocket.send_text(body.decode("utf-8"))

        async def drain() -> None:  # returns when the subscriber goes away
            with suppress(WebSocketDisconnect):
                while True:
                    await websocket.receive_text()

        tasks = [asyncio.create_task(pump()), asyncio.create_task(drain())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            hub.unsubscribe(team, queue)
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError, Exception):
                    await task
