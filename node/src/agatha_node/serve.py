"""`agatha serve`: the HTTP API and web app on loopback, a log sync every minute
and, every five minutes, `ingest git` and `ingest ci` for the linked
repositories (docs/decisions/0037), a poll of the mapped Shortcut epics
(agatha_node.shortcut, decision 0123) and one of the imported ClickUp tasks
(agatha_node.clickup, decision 0188). After each sync the node proposes its
person's queue when the computed order changed, and the dependencies its
person's queued tasks have on others' through shared files (agatha_node.planning,
decisions 0116 and 0117); then it evaluates the close gates whose results it sets
on the tasks whose PRs are all merged and whose CI runs are ingested, when what
they read changed (agatha_node.gates.evaluate_close_gates, decision 0119).
Teams that name an account push their person's drafts to it after each sync
and mirror the drafts it keeps (agatha_node.account, decision bc23c925).
A round opens each team once, and a round in which nothing changed costs one
`git ls-remote` per log and a few small queries (docs/decisions/0186).
Teams that name a relay are subscribed to it (agatha_node.relay, decision 0144);
while all of them are, the log sync runs `SUBSCRIBED_SYNC_FACTOR` times less often.

The server listens on 127.0.0.1 and, when the machine has IPv6, on ::1 at the
same port, so `http://localhost:7340` answers whichever address the browser
tries first. The web app must be opened at `localhost`: browsers refuse an IP
address as WebAuthn RP ID (docs/spec-questions/0002).
"""

from __future__ import annotations

import errno
import logging
import os
import socket
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import uvicorn

from agatha_node import account
from agatha_node.api import create_app
from agatha_node.clickup import poll_all as poll_clickup
from agatha_node.config import Config, ConfigError, Home
from agatha_node.drafts import DraftError
from agatha_node.gates import evaluate_close_gates
from agatha_node.gateway import flush_outboxes
from agatha_node.github import ClientFactory
from agatha_node.ingest import Ingestor, IngestReport, ci_running
from agatha_node.planning import propose_overlaps, propose_queue
from agatha_node.relay import SUBSCRIBED_SYNC_FACTOR, RelayClients
from agatha_node.repos import read_link
from agatha_node.shortcut import poll_all
from agatha_node.sync import SyncError
from agatha_node.team import TeamNode, log_state

HOST = "127.0.0.1"  # never another interface: reads need no token from loopback
HOST6 = "::1"
SYNC_INTERVAL_S = 60.0
INGEST_INTERVAL_S = 300.0
# A checkout of this repository: <root>/node/src/agatha_node/serve.py -> <root>/web/dist.
WORKSPACE_WEB = Path(__file__).resolve().parents[3] / "web" / "dist"

log = logging.getLogger("agatha.serve")


def sync_all(home: Home) -> dict[str, str]:
    """Sync every team once; return an error message per team that failed."""
    config = home.load()
    errors: dict[str, str] = {}
    for team in sorted(config.teams):
        try:
            flush_outboxes(home, team)
            with TeamNode(home, team, config) as node:
                node.sync()
        except (SyncError, ConfigError) as exc:
            errors[team] = str(exc)
            log.warning("sync of team %s failed: %s", team, exc)
    return errors


def ingest_all(home: Home, github: ClientFactory | None = None) -> dict[str, str]:
    """`ingest git` and `ingest ci` once for every linked repository of every team.

    Teams whose node key is not registered yet are skipped. Returns an error
    message per team and repository that failed; the others still run.
    """
    config = home.load()
    errors: dict[str, str] = {}
    for team in sorted(config.teams):
        if not config.teams[team].repos:
            continue
        report = IngestReport()
        try:
            with TeamNode(home, team, config) as node:
                if not node.node_key_registered():
                    continue
                ingestor = Ingestor(node, github)
                ingestor.retry_deferred(report)
                for repo in config.teams[team].repos:
                    try:
                        path = Path(repo)
                        ingestor.git_repo(path, report)
                        link = read_link(path)
                        if link.forge == "github":
                            ingestor.github_repo(link, report, path)
                            ingestor.ci_repo(link, report)
                    except Exception as exc:  # offline, API or git errors: next repository
                        errors[f"{team} {repo}"] = str(exc) or type(exc).__name__
                        log.warning("ingestion of %s in team %s failed: %r", repo, team, exc)
                node.refresh()
        except Exception as exc:
            errors[team] = str(exc) or type(exc).__name__
            log.warning("ingestion of team %s failed: %r", team, exc)
        if report.total:
            log.info("team %s: %s", team, report.describe())
    return errors


def plan_all(home: Home) -> dict[str, str]:
    """For every team: this node's person's queue proposal when one is due, then its
    code-overlap dependency proposals. Returns an error message per team that failed."""
    config = home.load()
    errors: dict[str, str] = {}
    for team in sorted(config.teams):
        try:
            with TeamNode(home, team, config) as node:
                proposed = [propose_queue(node), *propose_overlaps(node)]
        except Exception as exc:  # the next sync tries again
            errors[team] = str(exc) or type(exc).__name__
            log.warning("planning for team %s failed: %r", team, exc)
            continue
        if any(proposed):
            log.info("team %s: proposed %s", team, ", ".join(p for p in proposed if p))
    return errors


def close_all(home: Home) -> dict[str, str]:
    """For every team: the close-gate evaluations due from this node, emitted. Returns
    an error message per team that failed; the next sync tries again."""
    config = home.load()
    errors: dict[str, str] = {}
    for team in sorted(config.teams):
        try:
            with TeamNode(home, team, config) as node:
                emitted = evaluate_close_gates(node, ci_running(node))
        except Exception as exc:  # the next sync tries again
            errors[team] = str(exc) or type(exc).__name__
            log.warning("close-gate evaluation for team %s failed: %r", team, exc)
            continue
        if emitted:
            log.info("team %s: %d close-gate evaluations", team, len(emitted))
    return errors


# Teams whose invalid events this process checked again. Once per process: an upgrade
# restarts it, and only a new core can change a stored verdict (docs/decisions/0204).
_rechecked: set[str] = set()


def team_round(
    home: Home, config: Config, team: str, planned: dict[str, Any], ingested: bool
) -> dict[str, str]:
    """One team's share of a loop round, on one TeamNode: flush its outboxes, sync,
    check its invalid events again on the process's first round (an upgrade may
    accept them, docs/decisions/0204), push drafts to the person's account, then
    propose queues and dependencies and evaluate close gates. Those last read only
    the log, the ingested CI runs and the linked clones, so they run only when the
    log changed since they last ran
    (`planned` keeps what it was, per team) or ingestion ran this round
    (docs/decisions/0186). Returns an error message per step that failed."""
    errors: dict[str, str] = {}
    try:
        flush_outboxes(home, team, config)
    except Exception as exc:
        errors["outbox"] = str(exc) or type(exc).__name__
        log.warning("outboxes of team %s not flushed: %r", team, exc)
    with TeamNode(home, team, config) as node:
        try:
            node.sync()
        except (SyncError, ConfigError) as exc:
            errors["sync"] = str(exc)
            log.warning("sync of team %s failed: %s", team, exc)
        if team not in _rechecked:
            try:
                changed = node.recheck_invalid()
            except Exception as exc:  # the next round tries again
                errors["recheck"] = str(exc) or type(exc).__name__
                log.warning("invalid events of team %s not checked again: %r", team, exc)
            else:
                _rechecked.add(team)
                if changed:
                    log.info("team %s: %d events changed status on a new check", team, len(changed))
        if node.team_config.account is not None:
            try:
                account.sync(node)
            except (account.AccountError, ConfigError, DraftError) as exc:
                errors["account"] = str(exc)
                log.warning("drafts of team %s did not reach the account: %s", team, exc)
        if not ingested and planned.get(team) == log_state(node):
            return errors
        try:
            proposed = [propose_queue(node), *propose_overlaps(node)]
            if any(proposed):
                log.info("team %s: proposed %s", team, ", ".join(p for p in proposed if p))
            emitted = evaluate_close_gates(node, ci_running(node))
            if emitted:
                log.info("team %s: %d close-gate evaluations", team, len(emitted))
        except Exception as exc:  # the next round tries again
            errors["plan"] = str(exc) or type(exc).__name__
            log.warning("planning or close gates of team %s failed: %r", team, exc)
            planned.pop(team, None)
        else:
            planned[team] = log_state(node)
    return errors


def round_all(home: Home, planned: dict[str, Any], ingested: bool) -> dict[str, str]:
    """`team_round` for every team; an error message per team and step that failed."""
    config = home.load()
    errors: dict[str, str] = {}
    for team in sorted(config.teams):
        try:
            failed = team_round(home, config, team, planned, ingested)
        except Exception as exc:  # the loop must outlive any failure
            failed = {"round": str(exc) or type(exc).__name__}
            log.warning("round of team %s failed: %r", team, exc)
        errors.update({f"{team} {step}": message for step, message in failed.items()})
    return errors


def sync_loop(
    home: Home,
    stop: threading.Event,
    interval: float = SYNC_INTERVAL_S,
    ingest_interval: float = 0.0,
    clock: Callable[[], float] = time.monotonic,
    prepare: Callable[[], None] | None = None,
    subscribed: Callable[[], bool] | None = None,
) -> None:
    """Until `stop` is set: `prepare` (the server joins its team and updates its
    repository checkouts there, agatha_server), then ingest and poll Shortcut and
    ClickUp when
    due (never if `ingest_interval` is 0), then `round_all`: per team, sync, push
    drafts to the person's account (agatha_node.account), propose queues and
    dependencies and evaluate close gates; then wait `interval` seconds, or up to
    `SUBSCRIBED_SYNC_FACTOR` times that while `subscribed()` says every relayed
    team gets new events from its relay. These steps share this thread, so they
    never write the same store at once.
    """
    next_ingest = clock()
    planned: dict[str, Any] = {}
    while not stop.is_set():
        started = time.monotonic()
        ingested = False
        if prepare is not None:
            try:
                prepare()
            except Exception:
                log.exception("preparing the round failed")
        if ingest_interval > 0 and clock() >= next_ingest:
            try:
                ingest_all(home)
            except Exception:  # the loop must outlive any failure (an unreadable config, ...)
                log.exception("ingestion failed")
            try:
                poll_all(home)
            except Exception:
                log.exception("Shortcut poll failed")
            try:
                poll_clickup(home)
            except Exception:
                log.exception("ClickUp poll failed")
            next_ingest = clock() + ingest_interval
            ingested = True
        try:
            round_all(home, planned, ingested)
        except Exception:
            log.exception("sync failed")
        # The loop's cost in the log, one line a round (docs/decisions/0182).
        log.info(
            "sync round: %d ms%s; next in %g s",
            (time.monotonic() - started) * 1000,
            " with ingestion" if ingested else "",
            interval,
        )
        # While subscribed, wait up to SUBSCRIBED_SYNC_FACTOR intervals, checked each
        # interval: a relay that goes down brings the git sync back within one.
        waited = 0
        while not stop.wait(interval):
            waited += 1
            if waited >= SUBSCRIBED_SYNC_FACTOR or subscribed is None or not subscribed():
                break


def web_dir(flag: str | None, environ: Mapping[str, str] | None = None) -> Path | None:
    """The built web app: `--web-dir`, else `AGATHA_WEB_DIR`, else this checkout's `web/dist`."""
    env = os.environ if environ is None else environ
    value = flag or env.get("AGATHA_WEB_DIR")
    path = Path(value) if value else WORKSPACE_WEB
    if (path / "index.html").is_file():
        return path
    if value:
        raise ConfigError(f"{path} has no index.html; build the web app (web/README.md)")
    return None


IN_USE = (
    "{address} is already in use by another process: is `agatha serve` running? "
    "If not, do not sign on a page at that port (docs/spec-questions/0006); "
    "find it with `lsof -nP -iTCP:{port} -sTCP:LISTEN`"
)


def bind(port: int) -> list[socket.socket]:
    """Listening sockets on 127.0.0.1 and, if the machine has IPv6, ::1, on the same port.

    If another process holds either address, `localhost` could reach it instead
    of the node, so serving stops with a ConfigError.
    """
    v4 = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        v4.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        v4.bind((HOST, port))
    except OSError as exc:
        v4.close()
        if exc.errno == errno.EADDRINUSE:
            raise ConfigError(IN_USE.format(address=f"{HOST}:{port}", port=port)) from exc
        raise
    sockets = [v4]
    port = v4.getsockname()[1]
    if socket.has_ipv6:
        v6 = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        try:
            v6.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            v6.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            v6.bind((HOST6, port))
            sockets.append(v6)
        except OSError as exc:
            v6.close()
            if exc.errno == errno.EADDRINUSE:
                v4.close()
                raise ConfigError(IN_USE.format(address=f"[{HOST6}]:{port}", port=port)) from exc
            log.warning("not listening on [%s]:%s: %s", HOST6, port, exc)  # no IPv6 here
    return sockets


def make_server(home: Home, port: int, web: Path | None = None) -> uvicorn.Server:
    app = create_app(home, web_dir=web)
    return uvicorn.Server(uvicorn.Config(app, host=HOST, port=port, log_level="info"))


def serve(
    home: Home,
    port: int,
    interval: float = SYNC_INTERVAL_S,
    web: Path | None = None,
    ingest_interval: float = INGEST_INTERVAL_S,
) -> None:
    server = make_server(home, port, web)
    sockets = bind(port)
    stop = threading.Event()
    relays = RelayClients(home)
    syncer = threading.Thread(
        target=sync_loop,
        args=(home, stop, interval, ingest_interval),
        kwargs={"subscribed": relays.all_subscribed},
        daemon=True,
    )
    relays.start()
    syncer.start()
    try:
        server.run(sockets=sockets)
    finally:
        stop.set()
        relays.stop()
        syncer.join(timeout=interval)
