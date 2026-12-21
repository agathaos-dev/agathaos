"""Localhost HTTP API of the node (docs/specs/02-node.md, "HTTP API").

Every team path is under `/api/t/{team}`; `/api/o/{org}` lists an organization's
projects on this node (spec 08). Reads come from the projection
computed by core (stored in the projection tables and recomputed when the log
moved); the API reshapes documents but never computes state itself. Reads from
loopback need no token; writes always need `Authorization: Bearer <api token>`.
The web page of a local node acts as the node's person with a local account
session (decision ec1fecee, `agatha_node.access`): `agatha open` prints a
one-use entry code once, the page exchanges it at `POST /api/web/session` for
an HttpOnly cookie, and every later visit to localhost carries it. A write with
that cookie carries no Origin but the node's own (another site, or another port
of localhost, is refused). The session reads, comments and drafts; a person
event still takes a passkey assertion over that event.

`POST /events` stores a fully signed event as received (valid, pending or
invalid: never dropped). `POST /agent/events` takes an unsigned agent or system
draft and signs it with the node key after checking the type is allowed for
that actor kind; person-only types are refused (CLAUDE.md, invariants 4 and 5).
Person drafts and passkey routes are in `agatha_node.passkeys`. The inbox of
a person is the projection's `inbox` filtered by its recipients, with the
entity and evidence documents, the events of each conflict and the person's
unsigned drafts that act on each item attached (`agatha_node.inbox`). A
decision, a task and an initiative are served with what the web's Decision and
Task views and initiative page show next to them (`agatha_node.decisions`,
`agatha_node.tasks`, `agatha_node.initiatives`); separable content (a task's
session summaries, a task's or an initiative's brief, a decision's rationale),
decrypted by the node, only to a request with the API token or an account
session (decision 0121). The members of a team, with their roles and keys, are served
for the Settings page (`agatha_node.members`), and so are its gates, with the
rule versions in force and the node keys a gate may list (`agatha_node.gates`).
The Board reads each initiative with its tasks and their computed states
(`agatha_node.board`); the History, the events touching a file or symbol with
the tasks and decisions they belong to (`agatha_node.history`).

A hosted node (config `[hosted] origin`, docs/decisions/0139) serves every
person of its teams: a person signs in with a passkey (`agatha_node.login`) and
the account session's cookie (`agatha_node.access.AccountSessions`, persisted,
30 days from its last use, renewed on each use) makes them the person their reads,
drafts, inbox and signatures act for; the API token acts for the node's own person. Loopback
grants nothing there (a reverse proxy connects from it), no entry code opens a
session, and a write carrying the cookie must come from the hosted origin.
Separable content is decrypted for a signed-in person only when they hold a
reader role in the team scope. A person invited by email (`agatha_node.invites`)
signs in from the link with no passkey yet; the inbox lists an admin's passkey
registrations to approve. A local node is unchanged.

The config is reloaded when config.toml changes, so a team created or joined
while `agatha serve` runs is served at once. With a web directory (the built
`web/dist`), the app is served at `/` and its pages at `/register`, `/sign`,
`/settings`, `/invite`, `/join`, `/board`, `/progress`, `/decisions`, `/history`,
`/t/{team}/decisions/{id}`, `/t/{team}/tasks/{id}` and `/t/{team}/initiatives/{id}`.
"""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

from agatha_core import decision_graph, progress
from agatha_core.canonical import FormatError, parse_json
from agatha_core.catalog import CATALOG
from agatha_core.validate import Status
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from agatha_node import (
    __version__,
    account,
    board,
    clickup,
    decisions,
    drafts,
    gates,
    history,
    inbox,
    initiatives,
    invites,
    keyrequest,
    login,
    members,
    onboarding,
    organizations,
    passkeys,
    returns,
    shortcut_picker,
    tasks,
)
from agatha_node.access import AccountSessions, Login, bearer_token
from agatha_node.config import Config, Home
from agatha_node.content import Content, readers
from agatha_node.emit import EmitRefused, check_draft, wall_ms
from agatha_node.team import (
    TeamNode,
    database_url,
    fresh_state,
    invalid_rows,
    request_reads,
    team_doc,
)

LOOPBACK = {"127.0.0.1", "::1", "localhost"}
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

STATUS_CODES = {Status.VALID: 201, Status.PENDING: 202, Status.INVALID: 422}
WEB_PAGES = (
    "start",
    "register",
    "sign",
    "settings",
    # One Settings area (P15.17), in seven sections since P15.21; `/settings` and
    # the paths of earlier versions (Team, Connections, Repos, `/organizations`)
    # redirect there in the web app.
    "settings/account",
    "settings/members",
    "settings/invitations",
    "settings/gates",
    "settings/organizations",
    "settings/setup",
    "settings/appearance",
    "settings/integrations",
    "settings/team",
    "settings/connections",
    "settings/repos",
    "invite",
    "join",
    "board",
    # The Progress page: initiatives by completion, dates and indicators.
    "progress",
    # The Decisions map: decisions as nodes on a timeline, read-only.
    "decisions",
    # The Create page for a task or an initiative (P15.25).
    "create",
    "history",
    "organizations",
    "t/{team}/decisions/{decision_id}",
    "t/{team}/tasks/{task_id}",
    "t/{team}/initiatives/{initiative_id}",
)
# The pages sign person events: no framing, no foreign scripts, no referrer.
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


# Responses smaller than this are sent as they are: compressing them saves nothing.
GZIP_MIN_BYTES = 1000
# Vite names the files under /assets by their content (`index-<hash>.js`).
IMMUTABLE = "public, max-age=31536000, immutable"


def cache_headers(path: str, response: Response) -> dict[str, str]:
    """How long a browser keeps a file of the web app: an asset (its name changes with
    its content) a year without asking; a page (index.html) only after asking again,
    so a new version is seen at once (docs/decisions/0184)."""
    if path.startswith("/assets/"):
        return {"Cache-Control": IMMUTABLE}
    if response.headers.get("content-type", "").startswith("text/html"):
        return {"Cache-Control": "no-cache"}
    return {}


class ConfigCache:
    """The node config, read again whenever config.toml changes."""

    def __init__(self, home: Home, config: Config | None = None) -> None:
        self.home = home
        self._lock = threading.Lock()
        self._config = config
        self._stamp = self._read_stamp() if config is not None else None

    def _read_stamp(self) -> tuple[int, int, int]:
        st = self.home.config_path.stat()
        return st.st_mtime_ns, st.st_size, st.st_ino

    def get(self) -> Config:
        with self._lock:
            stamp = self._read_stamp()
            if self._config is None or stamp != self._stamp:
                self._config = self.home.load()
                self._stamp = stamp
            return self._config


def summary(doc: dict[str, Any]) -> dict[str, Any]:
    by_state: dict[str, list[str]] = {}
    for task_id, task in sorted(doc["tasks"].items()):
        by_state.setdefault(task["state"], []).append(task_id)
    return {
        "team": doc.get("team"),
        "at": doc.get("at"),
        "events": doc["events"],
        "initiatives": {
            k: {"title": v.get("title"), "state": v["state"], "tasks": v.get("tasks", [])}
            for k, v in doc["initiatives"].items()
        },
        "tasks_by_state": by_state,
        # Merged PRs no task claims, such as a repository's history imported with
        # `agatha ingest git --since`: changes without a task.
        "changes_without_task": sorted(
            key for key, pr in doc["prs"].items() if pr["state"] == "merged" and not pr["tasks"]
        ),
        "conflicts": doc["conflicts"],
        "signals": {k: v for k, v in doc["signals"].items() if v.get("state") != "handled"},
        "invalid_by_authority": doc["invalid_by_authority"],
    }


def create_app(
    home: Home,
    config: Config | None = None,
    now_ms: Callable[[], int] = wall_ms,
    web_dir: Path | None = None,
    logins: AccountSessions | None = None,
    mailer: invites.Mailer | None = None,
) -> FastAPI:
    configs = ConfigCache(home, config or home.load())
    logins = logins or AccountSessions.open(home, database_url())
    links = invites.EmailLinks(logins)
    # A mailer passed in is an email provider; without one, mail waits in outbox/.
    emails = mailer is not None
    mailer = mailer or invites.OutboxMailer(home)
    if configs.get().hosted is not None:
        home.ensure_drafts_key()  # each person's drafts are sealed at rest (decision bc23c925)
    app = FastAPI(title="Agatha node", version=__version__)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        hosted = configs.get().hosted
        origin = request.headers.get("origin")
        own = hosted or f"http://{request.headers.get('host', '')}"
        if (
            request.method not in SAFE_METHODS
            and login.COOKIE in request.cookies
            and bearer_token(request) is None
            # A browser sends Origin with every write; on a local node a client
            # without one is no web page.
            and origin != own
            and (hosted is not None or origin is not None)
        ):
            response: Response = JSONResponse(
                {"detail": f"writes with the session cookie come from {own} only"},
                status_code=403,
            )
        else:
            request.state.renewed = False  # set by a use of the session that renewed it
            with request_reads():
                response = await call_next(request)
            token = request.cookies.get(login.COOKIE)
            # No database access here, on the event loop (docs/decisions/0184): the
            # session's use in the route said whether it renewed the session.
            if (
                token
                and request.url.path.startswith("/api/")
                and "set-cookie" not in response.headers
                and request.state.renewed
            ):
                # The cookie slides with the session it carries.
                login.set_cookie(response, token, logins.ttl_s, own)
        response.headers.update(SECURITY_HEADERS)
        if web_dir is not None and response.status_code == 200:
            response.headers.update(cache_headers(request.url.path, response))
        return response

    # Outermost, so it compresses what every route and the headers above make: the web
    # app's scripts and styles, and large JSON (docs/decisions/0184).
    app.add_middleware(GZipMiddleware, minimum_size=GZIP_MIN_BYTES)

    @contextmanager
    def open_team(team: str) -> Iterator[TeamNode]:
        config = configs.get()
        if team not in config.teams:
            raise HTTPException(404, f"team {team} is not on this node")
        node = TeamNode(home, team, config, now_ms)
        try:
            yield node
        finally:
            node.close()

    def bearer_ok(request: Request) -> bool:
        token = bearer_token(request)
        return token is not None and secrets.compare_digest(
            token.encode(), configs.get().api_token.encode()
        )

    def still_signed_in(found: Login) -> bool:
        """The login's person holds a role in its team and its key is an active presence
        key of theirs there: a key or role revoked in the log ends the session. A
        login by email (no key) needs the role only."""
        if found.team not in configs.get().teams:
            return False
        with open_team(found.team) as node:
            doc = fresh_state(node).doc
            keys = login.presence_keys(node, doc)
        by_email = found.key == "" and found.person in doc["persons"]
        return (by_email or keys.get(found.key, ("",))[0] == found.person) and any(
            doc["roles"].get(found.person, {}).values()
        )

    def node_person_stands() -> bool:
        """No team of this node revoked its key, or every role of its person there."""
        config = configs.get()
        for team in sorted(config.teams):
            doc = team_doc(home, config, team, now_ms) or {"keys": {}, "roles": {}}
            key = doc["keys"].get(config.key)
            if key is not None and "revoked_by" in key:
                return False
            roles = doc["roles"].get(config.teams[team].person)
            if roles is not None and not any(roles.values()):
                return False
        return True

    if logins.check is None:
        logins.check = still_signed_in
    if logins.local_check is None:
        logins.local_check = node_person_stands

    def local_session(request: Request) -> bool:
        """A local session of the node's person, checked once per request."""
        return logins.local_of_request(request, request.cookies.get(login.COOKIE))

    def login_of(request: Request, team: str | None = None) -> Login | None:
        """The login of a request to a hosted node in `team` (in any team: None), if any."""
        if configs.get().hosted is None:
            return None
        # Once per request: it reads the logs.
        found = logins.of_request(request, request.cookies.get(login.COOKIE))
        return next((x for x in found if team is None or x.team == team), None)

    def acting_person(request: Request, team: str) -> str | None:
        """Whose reads, drafts and signatures a request acts for in `team`: the node's
        person on a local node or with the API token; on a hosted node, the person
        signed in to that team."""
        config = configs.get()
        if team not in config.teams:
            return None
        if config.hosted is None or bearer_ok(request):
            return config.teams[team].person
        found = login_of(request, team)
        return found.person if found is not None else None

    def person_for(request: Request, team: str) -> str:
        person = acting_person(request, team)
        if person is None:
            raise HTTPException(401, "sign in with your passkey")
        return person

    def read_access(request: Request) -> None:
        if configs.get().hosted is not None:
            team = request.path_params.get("team")
            if bearer_ok(request) or login_of(request, team) is not None:
                return
            raise HTTPException(401, "sign in with your passkey")
        host = request.client.host if request.client else ""
        if host not in LOOPBACK and host != "testclient" and not bearer_ok(request):
            raise HTTPException(401, "reads from outside this machine need the API token")

    def write_access(request: Request) -> None:
        if not bearer_ok(request):
            raise HTTPException(401, "writes need Authorization: Bearer <api token>")

    reads = [Depends(read_access)]
    writes = [Depends(write_access)]

    def person_access(request: Request) -> bool:
        """The API token, or an account session: on a local node the node's person's
        (decision ec1fecee), on a hosted node a passkey login."""
        if bearer_ok(request):
            return True
        if configs.get().hosted is not None:
            return login_of(request) is not None
        return local_session(request)

    def draft_access(request: Request) -> None:
        if not person_access(request):
            hosted = configs.get().hosted is not None
            raise HTTPException(
                401,
                "sign in with your passkey"
                if hosted
                else "run agatha open once on this computer: it signs this browser in",
            )

    def readable(request: Request, node: TeamNode, doc: dict[str, Any]) -> Content | None:
        """Separable content, decrypted by the node, for this request, or None."""
        if not person_access(request):
            return None
        if configs.get().hosted is not None and not bearer_ok(request):
            person = acting_person(request, node.team)
            if person is None or person not in readers(doc, "team"):
                return None
        return Content(node, doc)

    def waiting_of(team: str, person: str) -> list[drafts.Draft]:
        """The unsigned drafts of `person` in `team`: on a hosted node each person's own."""
        return drafts.person_drafts(home, team, person)

    @app.get("/api")
    def node_info(request: Request) -> dict[str, Any]:
        config = configs.get()
        info: dict[str, Any] = {
            "node": config.node,
            "version": __version__,
            "teams": sorted(config.teams),
            "web": web_dir is not None,
            "hosted": config.hosted,
            # Which logs are projects and which organizations: the web lists projects
            # only (an organization log is reached from Settings → Organizations).
            "kinds": {t: log_kind(t) for t in sorted(config.teams)},
        }
        if config.hosted is None:
            read_access(request)
            return {
                **info,
                "persons": {t: config.teams[t].person for t in sorted(config.teams)},
                "organizations": config.organizations(),
                "signed_in": person_access(request),
            }
        # A signed-in person reads only the logs they are signed in to: no other
        # project's id reaches them (phase 10). Before a login, the ids are what the
        # login page offers (titles never are).
        persons = {t: p for t in sorted(config.teams) if (p := acting_person(request, t))}
        teams = sorted(persons) or info["teams"]
        kinds = {t: log_kind(t) for t in teams}
        return {**info, "teams": teams, "kinds": kinds, "persons": persons}

    def log_kind(team: str) -> str:
        return "organization" if CATALOG.is_organization_id(team) else "project"

    def org_projects(request: Request, org: str) -> list[str]:
        """The projects of `org` on this node this request may read (on a hosted node,
        those its login acts in); 404 when there are none."""
        config = configs.get()
        found = config.organizations().get(org, [])
        if config.hosted is not None and not bearer_ok(request):
            found = [t for t in found if acting_person(request, t) is not None]
        if not found:
            raise HTTPException(404, f"organization {org} is not on this node")
        return found

    @app.get("/api/o/{org}", dependencies=reads)
    def get_organization(request: Request, org: str) -> dict[str, Any]:
        """An organization's projects on this node (spec 08): each one's name, the
        node's person in it and its tasks by state. Nothing of another organization."""
        projects = {}
        for team in org_projects(request, org):
            if team == org:  # the organization log itself
                continue
            doc = team_doc(home, configs.get(), team, now_ms)
            if doc is None:
                raise HTTPException(404, f"team {team} is not on this node")
            projects[team] = {
                "name": doc["team"].get("name"),
                "person": acting_person(request, team),
                "tasks_by_state": summary(doc)["tasks_by_state"],
            }
        return {"organization": org, "projects": projects}

    @app.get("/api/t/{team}/state", dependencies=reads)
    def get_state(team: str) -> dict[str, Any]:
        with open_team(team) as node:
            return summary(fresh_state(node).doc)

    @app.get("/api/t/{team}/board", dependencies=reads)
    def get_board(team: str, request: Request) -> dict[str, Any]:
        """Initiatives with their tasks and computed states, read-only (decision 0109), and
        the acting person's queue (decision 0116)."""
        with open_team(team) as node:
            doc = fresh_state(node).doc
            return board.view(doc, node.store.canonical_ids(), person_for(request, team))

    @app.get("/api/t/{team}/progress", dependencies=reads)
    def get_progress(
        team: str,
        utc_offset: Annotated[int, Query(ge=-840, le=840, description="minutes")] = 0,
        stale_days: Annotated[int, Query(ge=1, le=365)] = 14,
        velocity_weeks: Annotated[int, Query(ge=1, le=26)] = 4,
    ) -> dict[str, Any]:
        """Initiatives by completion with their dates, tasks and indicators, read-only
        (decision 0194). The node's clock gives "now"; core computes the rest."""
        with open_team(team) as node:
            return progress.compute(
                fresh_state(node).doc,
                node.store.valid_events(),
                now_ms=now_ms(),
                utc_offset_minutes=utc_offset,
                stale_days=stale_days,
                velocity_weeks=velocity_weeks,
            )

    def graph_of(team: str) -> dict[str, Any]:
        with open_team(team) as node:
            return decision_graph.compute(fresh_state(node).doc, node.store.valid_events())

    @app.get("/api/t/{team}/decision-graph", dependencies=reads)
    def get_decision_graph(team: str) -> dict[str, Any]:
        """Decisions as nodes, their links, and their points among the merges, read-only
        (decision record 0195), with their areas and lineage (decision record 0198);
        core computes it all."""
        return graph_of(team)

    @app.get("/api/t/{team}/decisions/{decision_id}/led-to", dependencies=reads)
    def get_decision_led_to(team: str, decision_id: str) -> dict[str, Any]:
        """The decisions that led to a decision through `supersedes` and `builds_on`,
        nearest first, with the edges and files that reach each (decision record 0198)."""
        try:
            return decision_graph.led_to(graph_of(team), decision_id)
        except decision_graph.UnknownDecision:
            raise HTTPException(404, f"no decision {decision_id}") from None

    @app.get("/api/t/{team}/decisions/{decision_id}/after", dependencies=reads)
    def get_decision_after(team: str, decision_id: str) -> Any:
        """The merges after a decision's point, newest first, and those that cannot be
        reverted (decision record 0195). 409 with a `reason` when it has no point."""
        try:
            return decision_graph.after(graph_of(team), decision_id)
        except decision_graph.UnknownDecision:
            raise HTTPException(404, f"no decision {decision_id}") from None
        except decision_graph.NoPoint as exc:
            return JSONResponse({"detail": str(exc), "reason": exc.reason}, status_code=409)

    @app.get("/api/t/{team}/decisions/{decision_id}/return-plan", dependencies=reads)
    def get_return_plan(team: str, decision_id: str) -> Any:
        """What a return to a decision would undo and how, read-only (decision record
        0196): the merges after its point, newest first, and the plan as Markdown. 409
        with a `reason` when there is nothing to revert."""
        try:
            return returns.plan(graph_of(team), decision_id)
        except decision_graph.UnknownDecision:
            raise HTTPException(404, f"no decision {decision_id}") from None
        except (decision_graph.NoPoint, returns.NothingAfter) as exc:
            return JSONResponse({"detail": str(exc), "reason": exc.reason}, status_code=409)

    @app.get("/api/t/{team}/tasks/{task_id}", dependencies=reads)
    def get_task(team: str, task_id: str, request: Request) -> dict[str, Any]:
        with open_team(team) as node:
            doc = fresh_state(node).doc
            person = person_for(request, team)
            waiting = waiting_of(team, person)
            # Plaintext only behind a token: loopback reads need none (spec question 0006).
            shown = tasks.view(
                doc,
                node.store,
                task_id,
                person,
                waiting,
                readable(request, node, doc),
                node.config.node,
            )
        if shown is None:
            raise HTTPException(404, f"no task {task_id}")
        return shown

    @app.get("/api/t/{team}/decisions/{decision_id}", dependencies=reads)
    def get_decision(team: str, decision_id: str, request: Request) -> dict[str, Any]:
        with open_team(team) as node:
            doc = fresh_state(node).doc
            person = person_for(request, team)
            waiting = waiting_of(team, person)
            shown = decisions.view(
                doc,
                node.store,
                decision_id,
                person,
                waiting,
                node.config.node,
                readable(request, node, doc),
            )
        if shown is None:
            raise HTTPException(404, f"no decision {decision_id}")
        return shown

    @app.get("/api/t/{team}/initiatives/{initiative_id}", dependencies=reads)
    def get_initiative(team: str, initiative_id: str, request: Request) -> dict[str, Any]:
        with open_team(team) as node:
            doc = fresh_state(node).doc
            person = person_for(request, team)
            waiting = waiting_of(team, person)
            shown = initiatives.view(
                doc, node.store, initiative_id, person, waiting, readable(request, node, doc)
            )
        if shown is None:
            raise HTTPException(404, f"no initiative {initiative_id}")
        return shown

    @app.get("/api/t/{team}/gates", dependencies=reads)
    def get_gates(team: str, request: Request) -> dict[str, Any]:
        """Gates with their rules, latest results per target and disputes (decision 0087),
        and what the Settings page needs to configure one (decision 0089)."""
        with open_team(team) as node:
            doc = fresh_state(node).doc
            person = person_for(request, team)
            waiting = waiting_of(team, person)
            return gates.view_all(doc, node.store, person, node.config.node, waiting)

    @app.get("/api/t/{team}/gates/{gate_id}", dependencies=reads)
    def get_gate(team: str, gate_id: str) -> dict[str, Any]:
        with open_team(team) as node:
            shown = gates.view(fresh_state(node).doc, node.store, gate_id)
        if shown is None:
            raise HTTPException(404, f"no gate {gate_id}")
        return shown

    @app.get("/api/t/{team}/members", dependencies=reads)
    def get_members(team: str, request: Request) -> dict[str, Any]:
        with open_team(team) as node:
            doc = fresh_state(node).doc
            person = person_for(request, team)
            waiting = waiting_of(team, person)
            return members.view(doc, person, node.config, waiting, node.store)

    @app.get("/api/t/{team}/queue/{person}", dependencies=reads)
    def get_queue(team: str, person: str) -> dict[str, Any]:
        with open_team(team) as node:
            doc = fresh_state(node).doc
        if person not in doc["persons"]:
            raise HTTPException(404, f"no person {person}")
        queue = doc["queues"].get(person)
        confirmed = queue["proposal"] if queue else None
        return {
            "person": person,
            "queue": queue,
            "unconfirmed_proposals": {
                k: v
                for k, v in doc["queue_proposals"].items()
                if v["person"] == person and k != confirmed
            },
        }

    @app.get("/api/t/{team}/history", dependencies=reads)
    def get_history(
        team: str, anchor: Annotated[str, Query(description="JSON anchor")]
    ) -> dict[str, Any]:
        try:
            wanted = json.loads(anchor)
        except json.JSONDecodeError as exc:
            raise HTTPException(422, "anchor must be a JSON object") from exc
        if not isinstance(wanted, dict) or not wanted:
            raise HTTPException(422, "anchor must be a non-empty JSON object")
        with open_team(team) as node:
            return history.view(fresh_state(node).doc, node.store.valid_events(), wanted)

    @app.get("/api/t/{team}/inbox/{person}", dependencies=reads)
    def get_inbox(team: str, person: str, request: Request) -> dict[str, Any]:
        if configs.get().hosted is not None and person != person_for(request, team):
            raise HTTPException(403, "on a hosted node each person reads their own inbox")
        with open_team(team) as node:
            doc = fresh_state(node).doc
            if person not in doc["persons"]:
                raise HTTPException(404, f"no person {person}")
            items = inbox.items_of(doc, person)
            inbox.with_events(items, node.store, doc)
            gates.with_gates(items, doc, node.config.node)
        waiting = waiting_of(team, person)
        inbox.with_drafts(items, waiting, doc)
        return {
            "person": person,
            "at": doc.get("at"),
            "items": items,
            "registrations": registrations(team, person, waiting),
        }

    def registrations(team: str, person: str, waiting: list[drafts.Draft]) -> list[dict[str, Any]]:
        """Passkeys of other persons whose registration waits for `person`'s signature:
        one inbox item each, with the device the passkey was made on and its
        fingerprint (decision 9fbbca7d)."""
        names = {c.key: c.name for c in configs.get().credentials.values()}
        found = []
        for draft in waiting:
            data = draft.body["data"]
            if draft.body["type"] != "key.registered" or data.get("key_class") != "presence":
                continue
            if data["person"] == person:
                continue
            fields = (team, data["person"], data["key"], data["public_key"])
            found.append(
                {
                    "draft": draft.id,
                    "short": draft.short,
                    "phrase": draft.phrase,
                    "person": data["person"],
                    "key": data["key"],
                    "device": names.get(data["key"]),
                    "fingerprint": keyrequest.fingerprint(*fields),
                    "fingerprint_phrase": keyrequest.fingerprint_phrase(*fields),
                    "created_ms": draft.created_ms,
                }
            )
        return found

    @app.get("/api/t/{team}/invalid", dependencies=reads)
    def get_invalid(team: str) -> dict[str, Any]:
        """Stored events that failed the structural check, in arrival order (SPEC section 8)."""
        with open_team(team) as node:
            return {"events": invalid_rows(node)}

    # The two write routes read the body on the event loop and store the event in the
    # threadpool: no store is opened on the loop (docs/decisions/0184).

    @app.post("/api/t/{team}/events", dependencies=writes)
    async def post_event(team: str, request: Request) -> JSONResponse:
        body = await request.body()
        return await run_in_threadpool(stored_event, team, body)

    def stored_event(team: str, body: bytes) -> JSONResponse:
        with open_team(team) as node:
            result = node.submit(body)
            if result.status is Status.VALID and not result.duplicate:
                node.refresh()
        return JSONResponse(
            {
                "seq": result.seq,
                "status": result.status.value,
                "reason": result.reason,
                "detail": result.detail,
                "duplicate": result.duplicate,
            },
            status_code=200 if result.duplicate else STATUS_CODES[result.status],
        )

    @app.post("/api/t/{team}/agent/events", dependencies=writes)
    async def post_agent_event(team: str, request: Request) -> JSONResponse:
        try:
            draft = parse_json(await request.body())
        except FormatError as exc:
            raise HTTPException(422, f"draft is not canonical-compatible JSON: {exc}") from exc
        if not isinstance(draft, dict) or not isinstance(draft.get("data"), dict):
            raise HTTPException(422, "draft needs `type`, `actor` and a `data` object")
        type_, actor = draft.get("type"), draft.get("actor")
        if not isinstance(type_, str) or not isinstance(actor, dict):
            raise HTTPException(422, "draft needs `type`, `actor` and a `data` object")
        return await run_in_threadpool(emitted, team, draft, type_, actor)

    def emitted(
        team: str, draft: dict[str, Any], type_: str, actor: dict[str, Any]
    ) -> JSONResponse:
        with open_team(team) as node:
            emitter = node.emitter
            try:
                check_draft(type_, actor)
            except EmitRefused as exc:
                raise HTTPException(403, str(exc)) from exc
            if (
                actor.get("person", emitter.person) != emitter.person
                or actor.get("node", emitter.node) != emitter.node
            ):
                raise HTTPException(403, "this node signs only for its own person and node")
            if actor["kind"] == "agent":
                if not isinstance(actor.get("tool"), str):
                    raise HTTPException(422, "agent actor needs `tool`")
                role = actor.get("role")
                full = emitter.agent_actor(actor["tool"], role if isinstance(role, str) else None)
            else:
                if not isinstance(actor.get("source"), str):
                    raise HTTPException(422, "system actor needs `source`")
                full = emitter.system_actor(actor["source"])
            content = draft.get("content")
            try:
                event, result = emitter.emit(
                    type_, full, draft["data"], content if isinstance(content, dict) else None
                )
            except EmitRefused as exc:
                raise HTTPException(403, str(exc)) from exc
            except FormatError as exc:
                raise HTTPException(422, f"draft data: {exc}") from exc
            if result.status is Status.VALID:
                node.refresh()
        return JSONResponse(
            {
                "id": event["id"],
                "status": result.status.value,
                "reason": result.reason,
                "detail": result.detail,
            },
            status_code=STATUS_CODES[result.status],
        )

    chains = passkeys.add_routes(
        app, home, configs.get, open_team, logins, draft_access, now_ms, acting_person, links
    )
    for add_routes in (clickup.add_routes, shortcut_picker.add_routes):  # decisions 0188, 0192
        add_routes(
            app,
            home,
            configs.get,
            open_team,
            draft_access,
            acting_person,
            chains.held,
            lambda draft, doc: drafts.summary(home, draft, doc),
        )
    invites.add_routes(
        app,
        home,
        configs.get,
        open_team,
        logins,
        links,
        mailer,
        acting_person,
        lambda draft, docs: drafts.summary(home, draft, docs.get(draft.team)),
        emails,
    )
    organizations.add_routes(app, home, configs.get, open_team, draft_access, now_ms, acting_person)
    onboarding.add_routes(app, home, configs.get, open_team, read_access)
    login.add_routes(app, home, configs.get, open_team, logins)
    account.add_routes(app, home, configs.get, open_team, now_ms)

    if web_dir is not None:
        index = web_dir / "index.html"
        for page in WEB_PAGES:
            app.add_api_route(
                f"/{page}", lambda: FileResponse(index), include_in_schema=False, name=page
            )
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app
