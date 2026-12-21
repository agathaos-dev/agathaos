"""First run (P15.5): where a person is on the way from an empty node to a first
signed decision.

The steps are read, never stored: the node's config (its logs, linked checkouts),
its unsigned drafts and core's projection of each log. A person who leaves and
comes back finds the step they were on, and so does another tab. Nothing here
writes: each step's form asks for a person draft through the routes that already
make it (`agatha_node.organizations`, `agatha_node.passkeys`), signed with a
passkey (CLAUDE.md, invariant 4), or shows a command for the terminal.

    organization  an organization log on this node (its creation waits: `waiting`)
    project       a project log of that organization on this node
    repository    a checkout linked to the project (`agatha repo link`)
    passkey       the person's passkey registered in the project log
    session       an agent session recorded in the project log
    decision      a decision signed in the project log

Route, behind the same read access as the other node routes:

    GET /api/onboarding   {hosted, steps: [{step, state, ...}], current}
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from agatha_core.members import presence_keys
from fastapi import Depends, FastAPI, Request

from agatha_node import drafts
from agatha_node.config import Config, Home
from agatha_node.team import TeamNode, fresh_state

STEPS = ("organization", "project", "repository", "passkey", "session", "decision")
OPEN_TASKS = ("open", "in_progress", "in_review")
SIGNED = ("signed", "superseded")


def _step(step: str, state: str, **fields: Any) -> dict[str, Any]:
    return {"step": step, "state": state, **fields}


def progress(
    home: Home, config: Config, open_team: Callable[[str], AbstractContextManager[TeamNode]]
) -> dict[str, Any]:
    """Each step's state (`todo`, `waiting` for a signature, `done`) and the first
    one not done, as `current` (None once all are)."""
    waiting = drafts.all_drafts(home)
    orgs = {o: logs for o, logs in config.organizations().items() if o in config.teams}
    org = next(iter(orgs), None)
    steps: list[dict[str, Any]] = []
    if org is None:
        creation = next((d for d in waiting if d.body["type"] == "organization.created"), None)
        if creation is None:
            steps.append(_step("organization", "todo"))
        else:
            steps.append(
                _step(
                    "organization",
                    "waiting",
                    organization=creation.team,
                    page="sign" if creation.ready else "register",
                )
            )
        return _done(steps)
    projects = [log for log in orgs[org] if log != org]
    # The founder's roles and node key follow the creation, in the same log.
    founding = [d for d in waiting if d.team == org and d.body["type"] != "project.created"]
    if founding and not projects:
        steps.append(_step("organization", "waiting", organization=org, page="sign"))
        return _done(steps)
    steps.append(_step("organization", "done", organization=org))
    if not projects:
        drafted = any(
            d.body["type"] == "project.created" or (d.pending_team and d.team != org)
            for d in waiting
        )
        steps.append(
            _step(
                "project",
                "waiting" if drafted else "todo",
                organization=org,
                page="register" if any(not d.ready for d in waiting) else "sign",
            )
        )
        return _done(steps)
    project = projects[0]
    team_config = config.teams[project]
    with open_team(org) as node:
        repos = fresh_state(node).doc["projects"].get(project, {}).get("repos", [])
    with open_team(project) as node:
        doc = fresh_state(node).doc
    steps.append(_step("project", "done", organization=org, project=project))
    steps.append(
        _step(
            "repository",
            "done" if team_config.repos else "todo",
            project=project,
            repos=list(repos),
            linked=list(team_config.repos),
        )
    )
    person = team_config.person
    keys = presence_keys(doc, person)
    steps.append(_step("passkey", "done" if keys else "todo", person=person, keys=keys))
    tasks = [t for t, task in doc["tasks"].items() if task["state"] in OPEN_TASKS]
    initiatives = [
        {"id": i, "title": initiative["title"]} for i, initiative in doc["initiatives"].items()
    ]
    steps.append(
        _step(
            "session",
            "done" if doc["sessions"] else "todo",
            project=project,
            task=tasks[0] if tasks else None,
            initiatives=initiatives,
            sessions=sorted(doc["sessions"]),
        )
    )
    signed = [d for d, decision in doc["decisions"].items() if decision["state"] in SIGNED]
    proposed = [d for d, decision in doc["decisions"].items() if decision["state"] == "proposed"]
    steps.append(
        _step(
            "decision",
            "done" if signed else ("waiting" if proposed else "todo"),
            project=project,
            proposed=sorted(proposed),
        )
    )
    return _done(steps)


def _done(steps: list[dict[str, Any]]) -> dict[str, Any]:
    """The steps not reached yet are `todo`; `current` is the first not done."""
    reached = {s["step"] for s in steps}
    steps = [*steps, *(_step(s, "todo") for s in STEPS if s not in reached)]
    current = next((s["step"] for s in steps if s["state"] != "done"), None)
    return {"steps": steps, "current": current}


def add_routes(
    app: FastAPI,
    home: Home,
    config: Callable[[], Config],
    open_team: Callable[[str], AbstractContextManager[TeamNode]],
    read_access: Callable[[Request], None],
) -> None:
    @app.get("/api/onboarding", dependencies=[Depends(read_access)])
    def onboarding() -> dict[str, Any]:
        current = config()
        if current.hosted is not None:
            # An organization is founded on its founder's own node; a server is
            # added to it from there (Settings, Add a server).
            return {"hosted": True, **_done([])}
        return {"hosted": False, **progress(home, current, open_team)}
