"""ClickUp connector (docs/specs/06-web-queues-connectors-report.md, "ClickUp
connector"; decision 0188).

A person picks ClickUp tasks in the web (Settings > Integrations > ClickUp) and
imports them once; after that the node follows their edits. New ClickUp tasks
never enter on their own.

- **Token.** A local secret, mode 0600, outside the config, the log and the
  repository: `secrets/clickup-<team>.token` (`agatha clickup token`), else
  `secrets/clickup.token`, which a hosted server copies from
  `AGATHA_CLICKUP_TOKEN_FILE`. No route answers with it, no event or log line
  carries it: the page learns only whether one is configured and which
  workspaces it sees.
- **Browse.** Workspace > Space > Folder > List, folderless lists included, then
  a list's tasks a page at a time, with the status, tag, assignee and "include
  closed" filters. Each task says whether a proposal already names it.
- **Import.** For a person who may create a task in the chosen initiative (`dev`,
  read from core), each chosen task becomes a system `task.proposed` (source
  `clickup`) with its `tracker` anchor `{kind: tracker, system: clickup, type:
  task, id, url}`, its name as title and its markdown description, redacted, as
  the brief; then the person's `task.created` draft accepting it. The person
  signs the drafts in one batch on the Sign page: their choice is the
  confirmation. A ClickUp task that a proposal names already is refused: the
  tracker anchor is the key, read from the log, so it holds whatever local state
  is lost.
- **Updates.** For each imported task whose proposal was accepted, a changed
  name or description gives a system `task.updated` with the new title in
  `changes` and the new description as its brief, when it differs from the
  connector's own last import into that task (as for Shortcut), until the task
  is worked in Agatha (`worked_tasks`: a person's `task.updated`, a session, a
  PR or a state past open): from then on ClickUp's edits are not followed, and
  the picker marks the task as worked. A poll reads each newly accepted task
  once (`GET task`), then, per list holding followed tasks, the tasks updated
  since that list's cursor (`date_updated_gt`): one request per list when
  nothing changed, none for a team with no imported task. At most `BUDGET`
  requests a poll; a 429 ends it.
- **Status in ClickUp.** A person may choose, per list, one of the list's
  statuses ("in progress", say) in Settings > Integrations (Agatha decision
  `sha256:325da99f…`). Once a task of that list is worked in Agatha, the poll
  sets the ClickUp task to that status (`PUT task`), once: when ClickUp answers
  with it, the task is recorded as written and never written again, so a person
  who moves it elsewhere in ClickUp keeps their choice. A 429 or a refusal is
  tried again at the next poll. A list with no status chosen gets no write. This
  is the only thing the connector writes to ClickUp.

The connector's bookkeeping (each list's cursor and chosen status, the list of
each imported task, the tasks read after acceptance and those whose status was
written, the initiative last chosen per list) is in `teams/<team>/clickup.json`;
losing it costs requests and the statuses not written yet, never a status
written twice: a worked task whose list is no longer known is not written.
"""

from __future__ import annotations

import json
import logging
import os
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from collections.abc import Set as AbstractSet
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from typing import Any

from agatha_clickup import (
    API,
    BudgetSpent,
    ClickUpClient,
    ClickUpError,
    RateLimited,
    TaskFilter,
)
from agatha_core.ids import BATCH_MAX
from agatha_core.task_view import CREATE_TASK, initiative_actions
from agatha_core.validate import Status
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from pydantic import BaseModel

from agatha_node import drafts
from agatha_node.config import Config, ConfigError, Home, write_private
from agatha_node.content import Content, ContentNotRecorded
from agatha_node.redact import env_secrets, redact
from agatha_node.shortcut import fit_brief
from agatha_node.team import TeamNode, fresh_state

SOURCE = "clickup"
BRIEF_KIND = "task.brief"
TRUNCATED = "\n\n[Truncated: the full description is in ClickUp.]"
BUDGET = 40  # requests per poll and per browse request
IMPORT_MAX = BATCH_MAX  # one passkey prompt signs the whole import
PARENTS_MAX = 10  # parents of subtasks read to show their names, per page
# Where the API is; only tests point it elsewhere (a fake ClickUp on loopback).
API_ENV = "AGATHA_CLICKUP_API"

log = logging.getLogger("agatha.clickup")

ClientFactory = Callable[[str], ClickUpClient]


def default_client(token: str) -> ClickUpClient:
    return ClickUpClient(token, base_url=os.environ.get(API_ENV) or API, budget=BUDGET)


def task_anchor(task: Mapping[str, Any]) -> dict[str, Any]:
    """The task's `tracker` anchor; its `url` is the task in ClickUp's app."""
    anchor: dict[str, Any] = {
        "kind": "tracker",
        "system": SOURCE,
        "type": "task",
        "id": str(task["id"]),
    }
    if isinstance(task.get("url"), str):
        anchor["url"] = task["url"]
    return anchor


def task_ids(anchors: Any) -> list[str]:
    """The ClickUp tasks that `tracker` anchors name."""
    return [
        a["id"]
        for a in (anchors if isinstance(anchors, list) else ())
        if isinstance(a, dict)
        and a.get("system") == SOURCE
        and a.get("type") == "task"
        and isinstance(a.get("id"), str)
    ]


def task_title(task: Mapping[str, Any]) -> str:
    name = task.get("name")
    title = unicodedata.normalize("NFC", name.strip()) if isinstance(name, str) else ""
    return title or f"ClickUp task {task['id']}"


def brief_text(task: Mapping[str, Any], secrets: list[str]) -> str:
    """The task's markdown description (its plain one without it), redacted and cut
    to fit a plaintext; "" without one."""
    description = task.get("markdown_description")
    if not isinstance(description, str) or not description.strip():
        description = task.get("description")
    return fit_brief(description, secrets, TRUNCATED)


def _list_of(task: Mapping[str, Any]) -> str | None:
    found = task.get("list")
    return str(found["id"]) if isinstance(found, dict) and "id" in found else None


def _updated(task: Mapping[str, Any]) -> int | None:
    value = str(task.get("date_updated", ""))
    return int(value) if value.isdigit() else None


# -- configuration -------------------------------------------------------------


def set_token(home: Home, team: str | None, token: str) -> None:
    token = token.strip()
    if not token:
        raise ConfigError("the ClickUp token is empty")
    write_private(home.clickup_token_path(team), token + "\n")


def read_token(home: Home, team: str) -> str | None:
    """The team's token, else the one every team falls back on; None without one."""
    for path in (home.clickup_token_path(team), home.clickup_token_path()):
        if path.exists():
            home.check_private(path)
            token = path.read_text(encoding="utf-8").strip()
            if token:
                return token
    return None


@dataclass
class Bookkeeping:
    """The connector's local record for a team (`teams/<team>/clickup.json`)."""

    cursors: dict[str, int] = field(default_factory=dict)  # list -> latest date_updated seen
    lists: dict[str, str] = field(default_factory=dict)  # imported task -> its list
    accepted: set[str] = field(default_factory=set)  # tasks read after acceptance
    defaults: dict[str, str] = field(default_factory=dict)  # list -> initiative last chosen
    working: dict[str, str] = field(default_factory=dict)  # list -> status set once worked
    written: set[str] = field(default_factory=set)  # tasks whose status was set in ClickUp

    @classmethod
    def load(cls, home: Home, team: str) -> Bookkeeping:
        path = home.team_dir(team) / "clickup.json"
        if not path.exists():
            return cls()
        doc = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            cursors={str(k): int(v) for k, v in doc.get("cursors", {}).items()},
            lists={str(k): str(v) for k, v in doc.get("lists", {}).items()},
            accepted={str(t) for t in doc.get("accepted", [])},
            defaults={str(k): str(v) for k, v in doc.get("defaults", {}).items()},
            working={str(k): str(v) for k, v in doc.get("working", {}).items()},
            written={str(t) for t in doc.get("written", [])},
        )

    def save(self, home: Home, team: str) -> None:
        doc = {
            "cursors": dict(sorted(self.cursors.items())),
            "lists": dict(sorted(self.lists.items())),
            "accepted": sorted(self.accepted),
            "defaults": dict(sorted(self.defaults.items())),
            "working": dict(sorted(self.working.items())),
            "written": sorted(self.written),
        }
        write_private(home.team_dir(team) / "clickup.json", json.dumps(doc, indent=1) + "\n")


# A task in one of these states, with no session and no PR, has seen no work yet.
UNWORKED_STATES = ("open", "blocked")


def worked_tasks(doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]]) -> set[str]:
    """The Agatha tasks worked in Agatha (Agatha decision `sha256:a1d394b6…`): a
    valid `task.updated` by a person, a session, a PR, or a computed state past
    open. All of it is read from core's projection and the log's valid events."""
    invalid = {i["event"] for i in doc["invalid_by_authority"]}
    found = {
        task_id
        for task_id, task in doc["tasks"].items()
        if task["sessions"] or task["prs"] or task["state"] not in UNWORKED_STATES
    }
    for event in events:
        if (
            event["type"] == "task.updated"
            and event["actor"].get("kind") == "person"
            and event["id"] not in invalid
            and event["data"].get("task") in doc["tasks"]
        ):
            found.add(event["data"]["task"])
    return found


def proposals_by_task(doc: Mapping[str, Any]) -> dict[str, list[str]]:
    """ClickUp task -> the proposals that name it, from core's projection."""
    found: dict[str, list[str]] = {}
    for proposal_id, proposal in doc["task_proposals"].items():
        for task in task_ids(proposal.get("tracker")):
            found.setdefault(task, []).append(proposal_id)
    return found


# -- import ----------------------------------------------------------------------


class ImportRefused(Exception):
    """An import that is not made; `status` is the HTTP status to answer."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def may_import(doc: Mapping[str, Any], person: str) -> list[str]:
    """The initiatives where `person` may create a task (`dev` there, read from core)."""
    return sorted(
        i for i in doc["initiatives"] if CREATE_TASK in initiative_actions(doc, i, person)
    )


def import_tasks(
    node: TeamNode,
    client: ClickUpClient,
    person: str,
    list_id: str,
    initiative: str,
    chosen: Iterable[str],
    secrets: list[str],
) -> list[drafts.Draft]:
    """Propose each chosen task of `list_id` and draft `person`'s acceptance of it:
    the drafts, in the order the tasks were chosen. Nothing is emitted unless every
    chosen task may be imported. A task named by a proposal is refused, but for one
    that only open proposals name and no draft of `person` accepts yet (an import
    whose drafts were discarded): its proposal is accepted, never proposed again."""
    ids = list(dict.fromkeys(str(t) for t in chosen))
    if not 1 <= len(ids) <= IMPORT_MAX:
        raise ImportRefused(422, f"import 1 to {IMPORT_MAX} tasks at a time")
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
    reused: dict[str, tuple[str, str]] = {}  # task -> an open proposal to accept, its title
    refused = []
    for task_id, named in proposals_by_task(doc).items():
        if task_id not in ids:
            continue
        open_ = [p for p in named if doc["task_proposals"][p]["state"] == "proposed"]
        if len(open_) != len(named) or any(p in waiting for p in named):
            refused.append(task_id)
        else:
            reused[task_id] = (open_[0], str(doc["task_proposals"][open_[0]]["title"]))
    if refused:
        raise ImportRefused(409, f"already imported: {', '.join(sorted(refused))}")
    if not node.node_key_registered():
        raise ImportRefused(409, "this node's key is not registered in the team yet")
    tasks = []
    book = Bookkeeping.load(node.home, node.team)
    for task_id in ids:
        if task_id in reused:
            book.lists.setdefault(task_id, list_id)
            continue  # proposed by an import whose drafts were never signed
        task = client.task(task_id)
        if _list_of(task) != list_id:
            raise ImportRefused(409, f"ClickUp task {task_id} is not in list {list_id}")
        tasks.append(task)
    made: dict[str, tuple[str, str]] = dict(reused)
    content = Content(node, doc)
    for task in tasks:
        text = brief_text(task, secrets)
        sealed = None
        if text:
            try:
                sealed = content.seal(initiative, {"kind": BRIEF_KIND, "text": text})
            except ContentNotRecorded as exc:
                raise ImportRefused(409, f"brief of {task['id']} not recorded: {exc}") from exc
        title = task_title(task)
        data = {"initiative": initiative, "title": title, "anchors": [task_anchor(task)]}
        actor = node.emitter.system_actor(SOURCE)
        event, result = node.emitter.emit("task.proposed", actor, data, sealed)
        if result.status is not Status.VALID:
            raise ImportRefused(
                422, f"task.proposed of {task['id']} {result.status.value}: {result.reason}"
            )
        made[str(task["id"])] = (str(event["id"]), title)
        book.lists[str(task["id"])] = list_id
        updated = _updated(task)
        if updated is not None and (list_id not in book.cursors or updated > book.cursors[list_id]):
            book.cursors[list_id] = updated
    book.defaults[list_id] = initiative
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
        for proposal, title in (made[t] for t in ids)
    ]


# -- updates ---------------------------------------------------------------------


@dataclass
class PollReport:
    updated: int = 0
    statuses: int = 0
    requests: int = 0
    notes: list[str] = field(default_factory=list)

    def describe(self) -> str:
        line = (
            f"{self.updated} tasks updated, {self.statuses} statuses set in ClickUp, "
            f"{self.requests} ClickUp requests"
        )
        return "\n".join([line, *self.notes])


@dataclass
class _Imported:
    """What the connector last imported into a task: its title and brief content."""

    clickup: str
    title: str
    content: Mapping[str, Any] | None


class Connector:
    """One poll of one team's imported tasks (module docstring)."""

    def __init__(
        self, node: TeamNode, client: ClickUpClient, secrets: list[str] | None = None
    ) -> None:
        self.node = node
        self.client = client
        self.secrets = env_secrets() if secrets is None else secrets
        self.book = Bookkeeping.load(node.home, node.team)
        self.report = PollReport()
        self.doc: Mapping[str, Any] = {}
        self.imported: dict[str, _Imported] = {}  # Agatha task -> the connector's last import
        self.tasks: dict[str, list[str]] = {}  # ClickUp task -> its accepted Agatha tasks
        self.worked: set[str] = set()  # ClickUp tasks with an accepted task worked in Agatha

    def poll(self) -> PollReport:
        try:
            self._refresh()
            if self.tasks:
                self._read_accepted()
                for list_id in sorted(
                    {self.book.lists[t] for t in self.tasks if t in self.book.lists}
                ):
                    self._list(list_id)
            self._write_statuses()
        except (BudgetSpent, RateLimited) as exc:
            self.report.notes.append(f"stopped: {exc}")
        finally:
            self.book.save(self.node.home, self.node.team)
            self.report.requests = self.client.requests
        return self.report

    def _refresh(self) -> None:
        self.doc = self.node.refresh().doc
        invalid = {i["event"] for i in self.doc["invalid_by_authority"]}
        events = self.node.store.valid_events()
        by_id = {e["id"]: e for e in events}
        self.imported, self.tasks, self.worked = {}, {}, set()
        worked = worked_tasks(self.doc, events)
        for proposal_id, proposal in self.doc["task_proposals"].items():
            task = proposal.get("task")
            named = task_ids(proposal.get("tracker"))
            if (
                proposal["proposed_by"].get("source") != SOURCE
                or proposal["state"] != "accepted"
                or task not in self.doc["tasks"]
                or not named
            ):
                continue
            if task in worked:
                self.worked.add(named[0])
                continue
            event = by_id[proposal_id]
            self.imported[task] = _Imported(named[0], event["data"]["title"], event.get("content"))
            self.tasks.setdefault(named[0], []).append(task)
        for event in events:
            imported = self.imported.get(event["data"].get("task", ""))
            if (
                event["type"] != "task.updated"
                or imported is None
                or event["id"] in invalid
                or event["actor"].get("source") != SOURCE
            ):
                continue
            if "title" in event["data"]["changes"]:
                imported.title = event["data"]["changes"]["title"]
            if "content" in event:
                imported.content = event["content"]

    def _read_accepted(self) -> None:
        """Each task accepted since the last poll, read once: an edit made while its
        proposal waited gives its update, and its list is learned."""
        for clickup_id in sorted(self.tasks):
            if clickup_id in self.book.accepted and clickup_id in self.book.lists:
                continue
            try:
                task = self.client.task(clickup_id)
            except (BudgetSpent, RateLimited):
                raise
            except ClickUpError as exc:
                self.report.notes.append(f"task {clickup_id}: {exc}")
                continue
            list_id = _list_of(task)
            if list_id is not None:
                self.book.lists[clickup_id] = list_id
                self.book.cursors.setdefault(list_id, _updated(task) or 0)
            if self._update(task):
                self.book.accepted.add(clickup_id)

    def _list(self, list_id: str) -> None:
        """The list's tasks updated since its cursor: one request when none was."""
        since = self.book.cursors.get(list_id)
        done, latest, page = True, since, 0
        while True:
            found = self.client.tasks(
                list_id, page, TaskFilter(include_closed=True), updated_after_ms=since
            )
            for task in found.tasks:
                if str(task.get("id")) in self.tasks:
                    done = self._update(task) and done
                updated = _updated(task)
                if updated is not None and (latest is None or updated > latest):
                    latest = updated
            if found.last_page:
                break
            page += 1
        if done and latest is not None:
            self.book.cursors[list_id] = latest

    def _update(self, task: Mapping[str, Any]) -> bool:
        """A `task.updated` for each accepted task of the ClickUp task whose title or
        brief differs from the connector's last import; False to try again later."""
        clickup_id = str(task["id"])
        ok = True
        for task_id in self.tasks.get(clickup_id, []):
            imported = self.imported[task_id]
            changes: dict[str, Any] = {}
            title = task_title(task)
            if title != imported.title:
                changes["title"] = title
            text = brief_text(task, self.secrets)
            content = None
            if text and text != self._text(imported.content):
                initiative = str(self.doc["tasks"][task_id]["initiative"])
                try:
                    content = Content(self.node, self.doc).seal(
                        initiative, {"kind": BRIEF_KIND, "text": text}
                    )
                except ContentNotRecorded as exc:
                    self.report.notes.append(f"task {clickup_id}: brief not recorded: {exc}")
                    ok = False
            if not changes and content is None:
                continue
            data = {"task": task_id, "changes": changes, "anchors": [task_anchor(task)]}
            actor = self.node.emitter.system_actor(SOURCE)
            _, result = self.node.emitter.emit("task.updated", actor, data, content)
            if result.status is Status.VALID:
                self.report.updated += 1
                imported.title = changes.get("title", imported.title)
                imported.content = content or imported.content
            else:
                self.report.notes.append(
                    f"task {clickup_id}: task.updated {result.status.value}: {result.reason}"
                )
                ok = False
        return ok

    def _write_statuses(self) -> None:
        """Each worked task whose list has a status chosen and that was not written
        yet: set to that status, once (module docstring)."""
        for clickup_id in sorted(self.worked - self.book.written):
            list_id = self.book.lists.get(clickup_id)
            status = self.book.working.get(list_id) if list_id is not None else None
            if status is None:
                continue
            try:
                answered = self.client.set_status(clickup_id, status)
            except (BudgetSpent, RateLimited):
                raise
            except ClickUpError as exc:
                self.report.notes.append(f"task {clickup_id}: status not set: {exc}")
                continue
            found = answered.get("status")
            name = found.get("status") if isinstance(found, dict) else None
            if not isinstance(name, str) or name.lower() != status.lower():
                self.report.notes.append(
                    f"task {clickup_id}: ClickUp answered status {name!r}, not {status!r}"
                )
                continue
            self.book.written.add(clickup_id)
            self.report.statuses += 1

    def _text(self, content: Mapping[str, Any] | None) -> str | None:
        if content is None:
            return None
        opened = Content(self.node, self.doc).text(content, BRIEF_KIND)
        return str(opened["text"]) if opened["state"] == "available" else None


def poll_team(home: Home, team: str, factory: ClientFactory | None = None) -> PollReport | None:
    """One poll of a team; None when it has no token or no imported task."""
    token = read_token(home, team)
    if token is None:
        return None
    with TeamNode(home, team, home.load()) as node:
        doc = node.refresh().doc
        imported = any(
            p["proposed_by"].get("source") == SOURCE and p["state"] == "accepted"
            for p in doc["task_proposals"].values()
        )
        if not imported:
            return None
        if not node.node_key_registered():
            raise ConfigError("this node's key is not registered in the team yet")
        client = (factory or default_client)(token)
        try:
            return Connector(node, client, [token, *env_secrets()]).poll()
        finally:
            client.close()


def poll_all(home: Home, factory: ClientFactory | None = None) -> dict[str, str]:
    """One poll of every team with a token and imported tasks, as `agatha serve` runs
    it. Returns an error message per team that failed; the next poll tries again."""
    errors: dict[str, str] = {}
    for team in sorted(home.load().teams):
        try:
            report = poll_team(home, team, factory)
        except Exception as exc:  # offline, API or config errors: the next team still runs
            errors[team] = redact(str(exc) or type(exc).__name__, _tokens(home, team))
            log.warning("ClickUp poll of team %s failed: %s", team, errors[team])
            continue
        if report is not None and (report.updated or report.statuses):
            log.info("team %s: %s", team, report.describe())
    return errors


def _tokens(home: Home, team: str) -> list[str]:
    try:
        token = read_token(home, team)
    except ConfigError:
        token = None
    return [token, *env_secrets()] if token else env_secrets()


# -- browsing (the web's picker) -------------------------------------------------------


def _named(items: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    return [{"id": str(i["id"]), "name": str(i.get("name", ""))} for i in items if "id" in i]


def task_row(
    task: Mapping[str, Any],
    known: Mapping[str, list[str]],
    states: Mapping[str, str],
    parents: Mapping[str, str],
    worked: AbstractSet[str] = frozenset(),
) -> dict[str, Any]:
    """A task as the picker shows it: no description, which waits for the import."""
    status = task.get("status")
    parent = task.get("parent")
    row: dict[str, Any] = {
        "id": str(task["id"]),
        "name": task_title(task),
        "status": str(status.get("status", "")) if isinstance(status, dict) else "",
        "closed": isinstance(status, dict) and status.get("type") == "closed",
        "url": task.get("url") if isinstance(task.get("url"), str) else None,
        "tags": [
            str(t["name"]) for t in task.get("tags", []) if isinstance(t, dict) and "name" in t
        ],
        "assignees": [
            str(a.get("username") or a.get("email") or a.get("id"))
            for a in task.get("assignees", [])
            if isinstance(a, dict)
        ],
        # Accepted or dismissed: never again. Proposed only: its acceptance is drafted.
        "imported": any(states.get(p) != "proposed" for p in known.get(str(task["id"]), [])),
        "proposed": str(task["id"]) in known,
        # Worked in Agatha: ClickUp's edits are no longer followed.
        "worked": str(task["id"]) in worked,
    }
    if isinstance(parent, str) and parent:
        row["parent"] = {"id": parent, "name": parents.get(parent)}
    return row


class WorkingIn(BaseModel):
    status: str | None


class ImportIn(BaseModel):
    list_id: str
    initiative: str
    tasks: list[str]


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
    """Settings > Integrations > ClickUp, behind an account session or the API token:

        GET  /api/t/{team}/clickup                    configured, workspaces, initiatives
        GET  /api/t/{team}/clickup/workspaces/{id}    its spaces
        GET  /api/t/{team}/clickup/spaces/{id}        its folders with their lists, its
                                                      folderless lists and its tags
        GET  /api/t/{team}/clickup/lists/{id}         its statuses and members
        GET  /api/t/{team}/clickup/lists/{id}/tasks   a page of its tasks (filters)
        PUT  /api/t/{team}/clickup/lists/{id}/working {status}: the status a task of
                                                      the list is set to once worked in
                                                      Agatha; null for none
        POST /api/t/{team}/clickup/import             {list_id, initiative, tasks}: drafts

    Every route but the first is for a person who may create a task somewhere in the
    team. ClickUp's errors are answered as 502, redacted: never the token.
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
            raise HTTPException(409, "no ClickUp token on this node: `agatha clickup token`")
        return token

    def failed(exc: Exception, team: str) -> HTTPException:
        return HTTPException(502, redact(str(exc), _tokens(home, team)))

    def importer(request: Request, team: str) -> tuple[str, list[str]]:
        person = person_for(request, team)
        with open_team(team) as node:
            doc = fresh_state(node).doc
        allowed = may_import(doc, person)
        if not allowed:
            raise HTTPException(403, f"{person} cannot create tasks in this team (dev role)")
        return person, allowed

    def browse(team: str, read: Callable[[ClickUpClient], dict[str, Any]]) -> dict[str, Any]:
        token = token_of(team)
        try:
            with make(token) as client:
                return read(client)
        except ClickUpError as exc:
            raise failed(exc, team) from None

    @app.get("/api/t/{team}/clickup", dependencies=access)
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
                found["workspaces"] = _named(client.workspaces())
        except ClickUpError as exc:
            found["error"] = redact(str(exc), _tokens(home, team))
        return found

    @app.get("/api/t/{team}/clickup/workspaces/{workspace}", dependencies=access)
    def spaces(team: str, workspace: str, request: Request) -> dict[str, Any]:
        importer(request, team)
        return browse(team, lambda c: {"spaces": _named(c.spaces(workspace))})

    @app.get("/api/t/{team}/clickup/spaces/{space}", dependencies=access)
    def space(team: str, space: str, request: Request) -> dict[str, Any]:
        importer(request, team)

        def read(client: ClickUpClient) -> dict[str, Any]:
            folders = [
                {**f, "lists": _named(client.folder_lists(f["id"]))}
                for f in _named(client.folders(space))
            ]
            return {
                "folders": folders,
                "lists": _named(client.folderless_lists(space)),
                "tags": [str(t["name"]) for t in client.tags(space) if "name" in t],
            }

        return browse(team, read)

    @app.get("/api/t/{team}/clickup/lists/{list_id}", dependencies=access)
    def list_view(team: str, list_id: str, request: Request) -> dict[str, Any]:
        importer(request, team)

        def read(client: ClickUpClient) -> dict[str, Any]:
            info = client.list_info(list_id)
            statuses = [
                {"status": str(s.get("status", "")), "type": str(s.get("type", ""))}
                for s in info.get("statuses", [])
                if isinstance(s, dict)
            ]
            members = [
                {"id": str(m["id"]), "name": str(m.get("username") or m.get("email") or m["id"])}
                for m in client.members(list_id)
                if "id" in m
            ]
            return {"statuses": statuses, "members": members}

        book = Bookkeeping.load(home, team)
        return {
            **browse(team, read),
            "default_initiative": book.defaults.get(list_id),
            "working_status": book.working.get(list_id),
        }

    @app.put("/api/t/{team}/clickup/lists/{list_id}/working", dependencies=access)
    def set_working(team: str, list_id: str, body: WorkingIn, request: Request) -> dict[str, Any]:
        importer(request, team)
        status = body.status
        if status is not None:

            def read(client: ClickUpClient) -> dict[str, Any]:
                return client.list_info(list_id)

            names = [
                str(s.get("status", ""))
                for s in browse(team, read).get("statuses", [])
                if isinstance(s, dict)
            ]
            if status not in names:
                raise HTTPException(422, f"list {list_id} has no status {status!r}")
        book = Bookkeeping.load(home, team)
        if status is None:
            book.working.pop(list_id, None)
        else:
            book.working[list_id] = status
        book.save(home, team)
        return {"working_status": status}

    @app.get("/api/t/{team}/clickup/lists/{list_id}/tasks", dependencies=access)
    def list_tasks(
        team: str,
        list_id: str,
        request: Request,
        page: int = 0,
        include_closed: bool = False,
        status: list[str] = Query(default=[]),  # noqa: B008 (FastAPI's query lists)
        tag: list[str] = Query(default=[]),  # noqa: B008
        assignee: list[str] = Query(default=[]),  # noqa: B008
    ) -> dict[str, Any]:
        importer(request, team)
        with open_team(team) as node:
            doc = fresh_state(node).doc
            worked_ids = worked_tasks(doc, node.store.valid_events())
        known = proposals_by_task(doc)
        states = {p: str(v["state"]) for p, v in doc["task_proposals"].items()}
        worked = {
            clickup_id
            for clickup_id, named in known.items()
            if any(doc["task_proposals"][p].get("task") in worked_ids for p in named)
        }
        filters = TaskFilter(status, tag, assignee, include_closed)
        page = max(page, 0)

        def read(client: ClickUpClient) -> dict[str, Any]:
            found = client.tasks(list_id, page, filters)
            names = {str(t["id"]): task_title(t) for t in found.tasks}
            missing = sorted(
                {str(t["parent"]) for t in found.tasks if t.get("parent")} - set(names)
            )
            for parent in missing[:PARENTS_MAX]:
                try:
                    names[parent] = task_title(client.task(parent))
                except (BudgetSpent, RateLimited):
                    raise
                except ClickUpError:
                    continue  # shown by id
            return {
                "tasks": [task_row(t, known, states, names, worked) for t in found.tasks],
                "page": page,
                "last_page": found.last_page,
            }

        return browse(team, read)

    @app.post("/api/t/{team}/clickup/import", dependencies=access, status_code=201)
    def import_route(team: str, body: ImportIn, request: Request) -> dict[str, Any]:
        person = person_for(request, team)
        token = token_of(team)
        with held((team, person)), open_team(team) as node:  # no signature in between
            try:
                with make(token) as client:
                    made = import_tasks(
                        node,
                        client,
                        person,
                        body.list_id,
                        body.initiative,
                        body.tasks,
                        [token, *env_secrets()],
                    )
            except ImportRefused as exc:
                raise HTTPException(exc.status, redact(str(exc), [token])) from exc
            except ClickUpError as exc:
                raise failed(exc, team) from None
            except drafts.DraftError as exc:
                raise HTTPException(422, str(exc)) from exc
            doc = fresh_state(node).doc
        return {"drafts": [summarize(d, doc) for d in made]}
