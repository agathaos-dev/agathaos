"""Settings > Integrations > Shortcut: pick stories in the web and import them once
(docs/specs/06-web-queues-connectors-report.md, "Shortcut connector"; decision 0192).

As the ClickUp picker (`agatha_node.clickup`, decision 0188), for the Shortcut
connector (`agatha_node.shortcut`, decision 0123):

- **Token.** The connector's (`shortcut.read_token`): the team's, else the one
  every team falls back on. No route answers with it; Shortcut's errors are
  redacted before they are answered. The page learns whether one is configured and
  the name of the workspace it belongs to (a token belongs to one workspace).
- **Browse.** The workspace's teams (Shortcut's groups), epics and iterations, or
  a full-text search; the stories of the one chosen, filtered by workflow state,
  label, owner and "include done", a page at a time. Each story says whether a
  proposal already names it. Archived stories are never shown.
- **Import.** For a person who may create a task in the chosen initiative (`dev`,
  read from core), each chosen story becomes a system `task.proposed` (source
  `shortcut`) with its `tracker` anchor `{kind: tracker, system: shortcut, type:
  story, id, url}`, its name as title and its description, redacted, as the
  brief; then the person's `task.created` draft accepting it, signed in one batch
  on the Sign page. A story a proposal names already is refused (409), but for one
  only open proposals name and no draft of the person accepts yet (an import whose
  drafts were discarded, or a mapped epic's proposal waiting in the Inbox): its
  proposal is accepted, never proposed again. The connector's poll then follows
  the story's edits until its task is worked in Agatha (record 0191; the row says
  `worked`) and writes its `agatha:<state>` label, as for a mapped epic.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable, Mapping
from collections.abc import Set as AbstractSet
from contextlib import AbstractContextManager
from typing import Any

from agatha_core.ids import BATCH_MAX
from agatha_core.validate import Status
from agatha_shortcut import API, ShortcutClient, ShortcutError
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from agatha_node import drafts
from agatha_node.clickup import ImportRefused, may_import, worked_tasks
from agatha_node.config import Config, Home
from agatha_node.content import Content, ContentNotRecorded
from agatha_node.redact import env_secrets, redact
from agatha_node.shortcut import (
    BRIEF_KIND,
    SOURCE,
    Bookkeeping,
    brief_text,
    read_token,
    story_anchor,
    story_ids,
    story_title,
    tokens,
)
from agatha_node.team import TeamNode, fresh_state

BUDGET = 40  # requests per browse or import request
IMPORT_MAX = BATCH_MAX  # one passkey prompt signs the whole import
PAGE = 50  # stories of a team, an epic or an iteration shown at a time
SEARCH_PAGE = 25  # stories of a full-text search shown at a time
NOT_DONE = ["backlog", "unstarted", "started"]  # `SearchStories.workflow_state_types`
# Where the API is; only tests point it elsewhere (a fake Shortcut on loopback).
API_ENV = "AGATHA_SHORTCUT_API"

ClientFactory = Callable[[str], ShortcutClient]


def default_client(token: str) -> ShortcutClient:
    return ShortcutClient(token, base_url=os.environ.get(API_ENV) or API, budget=BUDGET)


def proposals_by_story(doc: Mapping[str, Any]) -> dict[int, list[str]]:
    """Shortcut story -> the proposals that name it, from core's projection."""
    found: dict[int, list[str]] = {}
    for proposal_id, proposal in doc["task_proposals"].items():
        for story in story_ids(proposal.get("tracker")):
            found.setdefault(story, []).append(proposal_id)
    return found


def import_stories(
    node: TeamNode,
    client: ShortcutClient,
    person: str,
    initiative: str,
    chosen: Iterable[int],
    secrets: list[str],
    source: str | None = None,
) -> list[drafts.Draft]:
    """Propose each chosen story and draft `person`'s acceptance of it: the drafts, in
    the order the stories were chosen. Nothing is emitted unless every chosen story
    may be imported (module docstring). `source` (`epic:500`, ...) remembers the
    initiative chosen for where the stories were picked."""
    ids = list(dict.fromkeys(int(s) for s in chosen))
    if not 1 <= len(ids) <= IMPORT_MAX:
        raise ImportRefused(422, f"import 1 to {IMPORT_MAX} stories at a time")
    doc = fresh_state(node).doc
    if initiative not in doc["initiatives"]:
        raise ImportRefused(409, f"no initiative {drafts.short_id(initiative)} in this team")
    if initiative not in may_import(doc, person):
        raise ImportRefused(
            403, f"{person} cannot create a task in initiative {drafts.short_id(initiative)}"
        )
    waiting = {
        str(d.body["data"].get("proposal"))
        for d in drafts.person_drafts(node.home, node.team, person)
        if d.body["type"] == "task.created"
    }
    reused: dict[int, tuple[str, str]] = {}  # story -> an open proposal to accept, its title
    refused = []
    for story_id, named in proposals_by_story(doc).items():
        if story_id not in ids:
            continue
        open_ = [p for p in named if doc["task_proposals"][p]["state"] == "proposed"]
        if len(open_) != len(named) or any(p in waiting for p in named):
            refused.append(story_id)
        else:
            reused[story_id] = (open_[0], str(doc["task_proposals"][open_[0]]["title"]))
    if refused:
        raise ImportRefused(409, f"already imported: {', '.join(map(str, sorted(refused)))}")
    if not node.node_key_registered():
        raise ImportRefused(409, "this node's key is not registered in the team yet")
    stories = []
    for story_id in ids:
        if story_id in reused:
            continue
        story = client.story(story_id)
        if story.get("archived"):
            raise ImportRefused(409, f"Shortcut story {story_id} is archived")
        stories.append(story)
    made: dict[int, tuple[str, str]] = dict(reused)
    content = Content(node, doc)
    for story in stories:
        text = brief_text(story, secrets)
        sealed = None
        if text:
            try:
                sealed = content.seal(initiative, {"kind": BRIEF_KIND, "text": text})
            except ContentNotRecorded as exc:
                raise ImportRefused(409, f"brief of {story['id']} not recorded: {exc}") from exc
        title = story_title(story)
        data = {"initiative": initiative, "title": title, "anchors": [story_anchor(story)]}
        actor = node.emitter.system_actor(SOURCE)
        event, result = node.emitter.emit("task.proposed", actor, data, sealed)
        if result.status is not Status.VALID:
            raise ImportRefused(
                422, f"task.proposed of {story['id']} {result.status.value}: {result.reason}"
            )
        made[int(story["id"])] = (str(event["id"]), title)
    if source:
        book = Bookkeeping.load(node.home, node.team)
        book.defaults[source] = initiative
        book.save(node.home, node.team)
    doc = node.refresh().doc
    return [
        node.draft(
            "task.created",
            {"initiative": initiative, "title": title, "proposal": proposal},
            None,
            person,
            doc,
        )
        for proposal, title in (made[s] for s in ids)
    ]


# -- browsing ----------------------------------------------------------------------


def story_row(
    story: Mapping[str, Any],
    known: Mapping[int, list[str]],
    states: Mapping[str, str],
    worked: AbstractSet[int] = frozenset(),
) -> dict[str, Any]:
    """A story as the picker shows it: no description, which waits for the import."""
    story_id = int(story["id"])
    return {
        "id": story_id,
        "name": story_title(story),
        "url": story.get("app_url") if isinstance(story.get("app_url"), str) else None,
        "state": story.get("workflow_state_id"),
        "done": bool(story.get("completed")),
        "labels": [
            str(label["name"])
            for label in story.get("labels", [])
            if isinstance(label, dict) and "name" in label
        ],
        "owners": [str(o) for o in story.get("owner_ids", []) if isinstance(o, str)],
        "epic": story.get("epic_id"),
        # Accepted or dismissed: never again. Proposed only: its acceptance is drafted.
        "imported": any(states.get(p) != "proposed" for p in known.get(story_id, [])),
        "proposed": story_id in known,
        # Its task is worked in Agatha (record 0191): no longer updated from Shortcut.
        "worked": story_id in worked,
    }


def _kept(story: Mapping[str, Any], state: int | None, label: str, owner: str, done: bool) -> bool:
    """The filters on a search result, which the full-text search does not take."""
    labels = [x.get("name") for x in story.get("labels", []) if isinstance(x, dict)]
    return (
        not story.get("archived")
        and (done or not story.get("completed"))
        and (state is None or story.get("workflow_state_id") == state)
        and (not label or label in labels)
        and (not owner or owner in story.get("owner_ids", []))
    )


class ImportIn(BaseModel):
    initiative: str
    stories: list[int]
    source: str | None = Field(default=None, max_length=80)


def add_routes(
    app: FastAPI,
    home: Home,
    config: Callable[[], Config],
    open_team: Callable[[str], AbstractContextManager[TeamNode]],
    draft_access: Callable[[Request], None],
    acting: Callable[[Request, str], str | None],
    held: Callable[[tuple[str, str]], AbstractContextManager[None]],
    summarize: Callable[[drafts.Draft, Mapping[str, Any]], dict[str, Any]],
    factory: ClientFactory | None = None,
) -> None:
    """Settings > Integrations > Shortcut, behind an account session or the API token:

        GET  /api/t/{team}/shortcut            configured, workspace, initiatives
        GET  /api/t/{team}/shortcut/workspace  its teams, epics, iterations, workflow
                                               states, labels and members
        GET  /api/t/{team}/shortcut/stories    a page of a team's, an epic's or an
                                               iteration's stories, or of a search
        POST /api/t/{team}/shortcut/import     {initiative, stories, source}: drafts

    Every route but the first is for a person who may create a task somewhere in the
    team. Shortcut's errors are answered as 502, redacted: never the token.
    """
    access = [Depends(draft_access)]
    make = factory or default_client

    def person_for(request: Request, team: str) -> str:
        if team not in config().teams:
            raise HTTPException(404, f"team {team} is not on this node")
        person = acting(request, team)
        if person is None:
            raise HTTPException(401, "sign in with your passkey")
        return person

    def token_of(team: str) -> str:
        token = read_token(home, team)
        if token is None:
            raise HTTPException(409, "no Shortcut token on this node: `agatha shortcut token`")
        return token

    def failed(exc: Exception, team: str) -> HTTPException:
        return HTTPException(502, redact(str(exc), tokens(home, team)))

    def importer(request: Request, team: str) -> Mapping[str, Any]:
        person = person_for(request, team)
        with open_team(team) as node:
            doc = fresh_state(node).doc
        if not may_import(doc, person):
            raise HTTPException(403, f"{person} cannot create tasks in this team (dev role)")
        return doc

    def browse(team: str, read: Callable[[ShortcutClient], dict[str, Any]]) -> dict[str, Any]:
        token = token_of(team)
        try:
            with make(token) as client:
                return read(client)
        except ShortcutError as exc:
            raise failed(exc, team) from None

    @app.get("/api/t/{team}/shortcut", dependencies=access)
    def status(team: str, request: Request) -> dict[str, Any]:
        person = person_for(request, team)
        with open_team(team) as node:
            doc = fresh_state(node).doc
        initiatives = [
            {"id": i, "title": doc["initiatives"][i].get("title") or i}
            for i in may_import(doc, person)
        ]
        found: dict[str, Any] = {
            "configured": False,
            "can_import": bool(initiatives),
            "initiatives": initiatives,
            "defaults": Bookkeeping.load(home, team).defaults,
            "import_max": IMPORT_MAX,
        }
        token = read_token(home, team)
        if token is None:
            return found
        found["configured"] = True
        if not initiatives:
            return found
        try:
            with make(token) as client:
                workspace = client.member().get("workspace2")
            found["workspace"] = (
                str(workspace.get("name", "")) if isinstance(workspace, dict) else ""
            )
        except ShortcutError as exc:
            found["error"] = redact(str(exc), tokens(home, team))
        return found

    @app.get("/api/t/{team}/shortcut/workspace", dependencies=access)
    def workspace(team: str, request: Request) -> dict[str, Any]:
        importer(request, team)

        def read(client: ShortcutClient) -> dict[str, Any]:
            states = [
                {
                    "id": state["id"],
                    "name": str(state.get("name", "")),
                    "type": str(state.get("type", "")),
                    "workflow": str(flow.get("name", "")),
                }
                for flow in client.workflows()
                for state in sorted(flow.get("states", []), key=lambda s: s.get("position", 0))
                if isinstance(state, dict) and "id" in state
            ]
            return {
                "teams": [
                    {"id": str(g["id"]), "name": str(g.get("name", ""))}
                    for g in client.groups()
                    if "id" in g and not g.get("archived")
                ],
                "epics": [
                    {
                        "id": e["id"],
                        "name": str(e.get("name", "")),
                        "done": bool(e.get("completed")),
                    }
                    for e in client.epics()
                    if "id" in e and not e.get("archived")
                ],
                "iterations": [
                    {
                        "id": i["id"],
                        "name": str(i.get("name", "")),
                        "status": str(i.get("status", "")),
                    }
                    for i in client.iterations()
                    if "id" in i
                ],
                "states": states,
                "labels": sorted(
                    {
                        str(x["name"])
                        for x in client.labels()
                        if "name" in x and not x.get("archived")
                    }
                ),
                "members": [
                    {
                        "id": str(m["id"]),
                        "name": str(
                            (m.get("profile") or {}).get("name")
                            or (m.get("profile") or {}).get("mention_name")
                            or m["id"]
                        ),
                    }
                    for m in client.members()
                    if "id" in m and not m.get("disabled")
                ],
            }

        return browse(team, read)

    @app.get("/api/t/{team}/shortcut/stories", dependencies=access)
    def stories(
        team: str,
        request: Request,
        group: str = "",
        epic: int | None = None,
        iteration: int | None = None,
        query: str = "",
        state: int | None = None,
        label: str = "",
        owner: str = "",
        include_done: bool = False,
        next: str = "",  # noqa: A002 (the page's own name for it)
    ) -> dict[str, Any]:
        chosen = [bool(group), epic is not None, iteration is not None, bool(query.strip())]
        if sum(chosen) != 1:
            raise HTTPException(422, "choose one team, epic, iteration or search")
        doc = importer(request, team)
        known = proposals_by_story(doc)
        states = {p: str(v["state"]) for p, v in doc["task_proposals"].items()}
        with open_team(team) as node:
            worked_ids = worked_tasks(doc, node.store.valid_events())
        worked = {
            story
            for story, named in known.items()
            if any(doc["task_proposals"][p].get("task") in worked_ids for p in named)
        }

        def read(client: ShortcutClient) -> dict[str, Any]:
            if query.strip():
                found, following = client.search(query.strip(), SEARCH_PAGE, next or None)
                kept = [s for s in found if _kept(s, state, label, owner, include_done)]
                rows = [story_row(s, known, states, worked) for s in kept]
                return {"stories": rows, "next": following}
            filters: dict[str, Any] = {"archived": False, "includes_description": False}
            if group:
                filters["group_ids"] = [group]
            elif epic is not None:
                filters["epic_ids"] = [epic]
            else:
                filters["iteration_ids"] = [iteration]
            if state is not None:
                filters["workflow_state_id"] = state
            if label:
                filters["label_name"] = label
            if owner:
                filters["owner_ids"] = [owner]
            if not include_done:
                filters["workflow_state_types"] = NOT_DONE
            found = sorted(client.query_stories(filters), key=lambda s: int(s["id"]))
            start = int(next) if next.isdigit() else 0
            page = found[start : start + PAGE]
            more = start + PAGE < len(found)
            return {
                "stories": [story_row(s, known, states, worked) for s in page],
                "next": str(start + PAGE) if more else None,
            }

        return browse(team, read)

    @app.post("/api/t/{team}/shortcut/import", dependencies=access, status_code=201)
    def import_route(team: str, body: ImportIn, request: Request) -> dict[str, Any]:
        person = person_for(request, team)
        token = token_of(team)
        with held((team, person)), open_team(team) as node:  # no signature in between
            try:
                with make(token) as client:
                    made = import_stories(
                        node,
                        client,
                        person,
                        body.initiative,
                        body.stories,
                        [token, *env_secrets()],
                        body.source,
                    )
            except ImportRefused as exc:
                raise HTTPException(exc.status, redact(str(exc), [token])) from exc
            except ShortcutError as exc:
                raise failed(exc, team) from None
            except drafts.DraftError as exc:
                raise HTTPException(422, str(exc)) from exc
            doc = fresh_state(node).doc
        return {"drafts": [summarize(d, doc) for d in made]}
