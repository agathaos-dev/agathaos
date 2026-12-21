"""`agatha-server`: the node API and web app in hosted mode, `/health`, the relay
(agatha_server.relay) and the sync loop with team join and repository checkouts
(server/README.md).

    agatha-server            serve (the container's command)
    agatha-server agatha ... the node CLI with the server's environment
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Sequence
from pathlib import Path

import anyio.to_thread
import uvicorn
from agatha_node import cli
from agatha_node.access import AccountSessions
from agatha_node.api import create_app
from agatha_node.config import ConfigError, Home
from agatha_node.serve import sync_loop, web_dir
from agatha_node.team import STORES, database_url
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from agatha_server import __version__, organization, relay
from agatha_server.bootstrap import Preparer, ensure_home, prepare_environment
from agatha_server.providers import LoginContext, LoginProvider, PasskeyProvider, PasswordProvider
from agatha_server.providers import install as install_providers
from agatha_server.settings import Settings, secret_values_in

log = logging.getLogger("agatha.server")

THREADS = 8  # requests that read the store at once (anyio's threadpool)


def check_health(home: Home) -> str | None:
    """None when the config loads and the event database last answered, else what
    failed. No connection is opened here: every check would start a Postgres
    backend on a small instance (docs/decisions/0186); the stores the server opens
    anyway say whether the database answers (`StorePool.failure`)."""
    try:
        home.load()
    except Exception as exc:  # reported as unhealthy, logged without the URL
        return type(exc).__name__
    if database_url() is not None and STORES.failure is not None:
        return STORES.failure
    return None


def create_server_app(
    home: Home,
    web: Path | None,
    providers: Sequence[LoginProvider] = (PasskeyProvider(), PasswordProvider()),
    logins: AccountSessions | None = None,
    hub: relay.Hub | None = None,
) -> FastAPI:
    """The node app with `/health`, the organization views, the login providers and
    the relay, which answer before the web app's catch-all."""
    logins = logins or AccountSessions.open(home, database_url())
    app = create_app(home, web_dir=web, logins=logins)
    before = len(app.router.routes)
    organization.add_routes(app, home, logins)
    install_providers(app, LoginContext(home, logins), providers)
    relay.add_routes(app, home, hub or relay.Hub())

    def health() -> JSONResponse:
        problem = check_health(home)
        if problem is not None:
            log.warning("health check failed: %s", problem)
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok", "version": __version__})

    app.add_api_route("/health", health, methods=["GET"], include_in_schema=False)

    async def cap_threads() -> None:
        # Each worker thread can hold a store and a projection: a small instance
        # keeps a few, not anyio's 40 (docs/decisions/0186).
        anyio.to_thread.current_default_thread_limiter().total_tokens = THREADS

    app.router.on_startup.append(cap_threads)
    # The web app is mounted at "/" and would answer first: move the server's routes ahead.
    added = app.router.routes[before:]
    del app.router.routes[before:]
    app.router.routes[0:0] = added
    return app


def serve(settings: Settings) -> None:
    home = ensure_home(settings)
    preparer = Preparer(settings, home)
    preparer.ensure_team()  # before serving, so the first page already has the team
    providers = (
        (PasskeyProvider(),) if settings.passkey_only else (PasskeyProvider(), PasswordProvider())
    )
    app = create_server_app(home, web_dir(None), providers)
    server = uvicorn.Server(
        uvicorn.Config(app, host=settings.listen, port=settings.port, log_level="info")
    )
    stop = threading.Event()
    syncer = threading.Thread(
        target=sync_loop,
        kwargs={
            "home": home,
            "stop": stop,
            "interval": settings.sync_interval,
            "ingest_interval": settings.ingest_interval,
            "prepare": preparer,
        },
        daemon=True,
    )
    syncer.start()
    log.info("serving %s on %s:%d", settings.origin, settings.listen, settings.port)
    try:
        server.run()
    finally:
        stop.set()
        syncer.join(timeout=settings.sync_interval)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        found = secret_values_in(os.environ)
        if found:
            raise ConfigError(
                f"secret values in the environment: {', '.join(found)}; "
                "pass files instead (the *_FILE variables, server/README.md)"
            )
        settings = Settings.from_env()
        prepare_environment(settings)
    except ConfigError as exc:
        print(f"agatha-server: {exc}", file=sys.stderr)
        return 2
    if args[:1] == ["agatha"]:
        return cli.main(args[1:])
    if args not in ([], ["serve"]):
        print("usage: agatha-server [serve | agatha <args>]", file=sys.stderr)
        return 2
    try:
        serve(settings)
    except ConfigError as exc:
        print(f"agatha-server: {exc}", file=sys.stderr)
        return 2
    return 0
