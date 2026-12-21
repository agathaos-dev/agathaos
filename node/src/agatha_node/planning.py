"""What a node proposes about who does what next: queues and code-overlap dependencies.

Queues (decision 0116): core computes every person's order (`queue_orders`, the
algorithm `queue/1`) and says when a proposal is due (`agatha_core.queues.due`):
the order is not that of a current proposal of the person. A node proposes the
queue of its own person only, so two nodes never propose the same queue, as a
system `queue.proposed` whose `basis.events` are the heads it computed the order
on (they are also its parents). It never proposes an order twice, so syncing
adds nothing while nothing changes.

Code overlap (decision 0117): two tasks in the confirmed queues of different
people that touch the same files may collide, so the one that waits gets a
system `dependency.proposed` with `origin: code` and, as anchors, the files they
share. Files for now, not symbols. A task touches the files of the `file`
anchors of its sessions' steps and attempts, and the files the commits of its
pull requests change, read from the local clones of the team's linked
repositories (a commit missing there is skipped). Of the pair, the task further
along waits less: in review before in progress before the rest, then the older;
the other one is `from`. Only the node of the person whose queue holds `from`
proposes, once per pair of tasks: never again once any dependency between them
exists, whatever became of it (withdrawn, dismissed). Nothing is reassigned:
people confirm or dismiss the dependency in the inbox.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agatha_core.queues import ALGORITHM, due
from agatha_core.validate import Status

from agatha_node.config import ConfigError
from agatha_node.gitcmd import GitError, git
from agatha_node.repos import read_link
from agatha_node.team import TeamNode, fresh_state

SOURCE = "agatha"
ACTIVE = ("open", "in_progress", "blocked", "in_review")
# Further along waits less: the first of a pair is the `to` of the dependency.
PROGRESS = {"in_review": 0, "in_progress": 1}
MAX_ANCHORS = 20


class PlanError(Exception):
    """The node could not record what it proposes."""


def _emit(node: TeamNode, type_: str, data: Mapping[str, Any]) -> str:
    emitter = node.emitter
    event, result = emitter.emit(type_, emitter.system_actor(SOURCE), data)
    if result.status is not Status.VALID:
        raise PlanError(f"the {type_} is {result.status.value}: {result.reason} {result.detail}")
    return str(event["id"])


# -- queues --------------------------------------------------------------------------


def propose_queue(node: TeamNode) -> str | None:
    """A `queue.proposed` for this node's person when core says one is due; its id."""
    if not node.node_key_registered():
        return None
    doc = fresh_state(node).doc
    person = node.team_config.person
    tasks = due(doc, person)
    if tasks is None:
        return None
    basis = {"algorithm": ALGORITHM, "events": node.store.heads()}
    proposal = _emit(node, "queue.proposed", {"person": person, "tasks": tasks, "basis": basis})
    node.refresh()
    return proposal


# -- code overlap --------------------------------------------------------------------


@dataclass(frozen=True)
class Touched:
    """A file a task touched, and the commit it was seen at."""

    repo: str
    path: str
    commit: str

    def anchor(self) -> dict[str, str]:
        return {"kind": "file", "repo": self.repo, "path": self.path, "commit": self.commit}


def linked_repos(node: TeamNode) -> dict[str, Path]:
    """The team's linked clones on this node, by repository (`host/path`)."""
    found: dict[str, Path] = {}
    for entry in node.team_config.repos:
        path = Path(entry)
        try:
            found.setdefault(read_link(path).repo, path)
        except ConfigError:
            continue  # a clone that moved or lost its link: its files stay unknown
    return found


# What commits change, per clone and commit: a commit never changes, so `git diff-tree`
# runs once per commit and process (docs/decisions/0186). Bounded, oldest out.
_changed: dict[tuple[str, str], tuple[str, ...]] = {}
_CHANGED_MAX = 4096


def changed_files(clone: Path, sha: str) -> list[str]:
    """The paths a commit changes, read from a local clone; [] when it is not there."""
    key = (str(clone), sha)
    found = _changed.get(key)
    if found is not None:
        return list(found)
    try:
        out = git(clone, "diff-tree", "--no-commit-id", "--name-only", "-r", "--root", sha)
    except GitError:
        return []  # not kept: the clone may fetch it later
    paths = tuple(line for line in out.splitlines() if line)
    if len(_changed) >= _CHANGED_MAX:
        del _changed[next(iter(_changed))]
    _changed[key] = paths
    return list(paths)


def touched_files(
    doc: Mapping[str, Any],
    events: Iterable[Mapping[str, Any]],
    clones: Mapping[str, Path],
) -> dict[str, dict[tuple[str, str], Touched]]:
    """For each task of a confirmed queue that is not done, the files it touched: the
    `file` anchors of its sessions' steps and attempts (valid by authority; steps that
    only read, `access: read`, touch nothing: decision 0131), then the files its pull
    requests' commits change. Each file keeps the first commit it was seen at."""
    queued = {t for queue in doc["queues"].values() for t in queue["tasks"]}
    tasks = {t for t in queued if doc["tasks"].get(t, {}).get("state") in ACTIVE}
    invalid = {i["event"] for i in doc["invalid_by_authority"]}
    found: dict[str, dict[tuple[str, str], Touched]] = {t: {} for t in tasks}
    for event in events:
        if event["type"] not in ("step.recorded", "attempt.recorded") or event["id"] in invalid:
            continue
        if event["data"].get("access") == "read":
            continue
        session = doc["sessions"].get(event["data"]["session"])
        if session is None or session["task"] not in found:
            continue
        for anchor in event["data"]["anchors"]:
            if isinstance(anchor, Mapping) and anchor.get("kind") == "file":
                touched = Touched(anchor["repo"], anchor["path"], anchor["commit"])
                found[session["task"]].setdefault((touched.repo, touched.path), touched)
    for task in sorted(tasks):
        for pr in doc["tasks"][task]["prs"]:
            for commit in doc["prs"][f"pr:{pr['repo']}#{pr['number']}"]["commits"]:
                clone = clones.get(commit["repo"])
                if clone is None:
                    continue
                for path in changed_files(clone, commit["sha"]):
                    touched = Touched(commit["repo"], path, commit["sha"])
                    found[task].setdefault((touched.repo, path), touched)
    return found


def overlaps(
    doc: Mapping[str, Any],
    touched: Mapping[str, Mapping[tuple[str, str], Touched]],
    created: Iterable[str],
    person: str,
) -> list[dict[str, Any]]:
    """The `dependency.proposed` data this person's node proposes for code overlap, in
    the order of their `from` task's creation, then `to`'s."""
    position = {event_id: n for n, event_id in enumerate(created)}
    owner = {t: p for p, queue in doc["queues"].items() for t in queue["tasks"]}
    linked = {
        frozenset((d["from"], d["to"])) for d in doc["dependencies"].values()
    }  # any dependency between two tasks: never proposed again

    def rank(task: str) -> tuple[int, int]:
        return (PROGRESS.get(doc["tasks"][task]["state"], 2), position.get(task, -1))

    proposals = []
    tasks = sorted(touched, key=rank)
    for i, first in enumerate(tasks):
        for second in tasks[i + 1 :]:
            if owner.get(first) == owner.get(second) or owner.get(second) != person:
                continue
            if frozenset((first, second)) in linked:
                continue
            shared = sorted(set(touched[first]) & set(touched[second]))[:MAX_ANCHORS]
            if not shared:
                continue
            anchors = []
            for key in shared:
                for found in (touched[first][key], touched[second][key]):
                    if found.anchor() not in anchors:
                        anchors.append(found.anchor())
            proposals.append({"from": second, "to": first, "origin": "code", "anchors": anchors})
    return sorted(proposals, key=lambda d: (position[d["from"]], position[d["to"]]))


def propose_overlaps(node: TeamNode) -> list[str]:
    """Emit this node's code-overlap dependency proposals; their ids."""
    if not node.node_key_registered():
        return []
    doc = fresh_state(node).doc
    events = node.store.valid_events()
    touched = touched_files(doc, events, linked_repos(node))
    created = [e["id"] for e in events if e["type"] == "task.created"]
    emitted = [
        _emit(node, "dependency.proposed", data)
        for data in overlaps(doc, touched, created, node.team_config.person)
    ]
    if emitted:
        node.refresh()
    return emitted
