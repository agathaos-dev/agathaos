"""Dogfood metrics: what a team log shows per day, read from the projected State.

Read-only and deterministic: the result depends only on the valid events, the
UTC offset that sets where a day starts, and the window. Entity states (a task
done, a session's tool, a decision's outcome, a signal handled) come from the
State that `project` computes; the events give their clocks and the delivery
facts the State does not keep: the commits of each PR as last observed, its
merge commit, and which commits were delivered with an `Agatha-Session` trailer
(ingestion emits a `commit` delivery only for those). Nothing here changes the
State or decides an entity's state. Decision record 0057.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields
from typing import Any

from agatha_core.order import order
from agatha_core.projection import DONE_STATES, PR_KINDS, project

DAY_MS = 86_400_000
# Event types counted on their day, and the field of `Counts` they add to.
_COUNTED = {
    "decision.proposed": "decisions_proposed",
    "decision.signed": "decisions_signed",
    "decision.rejected": "decisions_rejected",
    "signal.raised": "signals_raised",
    "signal.handled": "signals_handled",
}

Commit = tuple[str, str]  # (repo, sha)


def day_of(ms: int, utc_offset_minutes: int = 0) -> int:
    """Days since 1970-01-01 of a clock time, at the given UTC offset."""
    return (ms + utc_offset_minutes * 60_000) // DAY_MS


@dataclass
class Counts:
    """What happened on one day (or in total)."""

    sessions_started: Counter[str] = field(default_factory=Counter)  # by tool
    sessions_ended: Counter[str] = field(default_factory=Counter)  # by tool
    pr_commits: int = 0  # commits of PRs merged that day, as merged
    pr_commits_with_trailer: int = 0
    merge_commits: int = 0  # their merge (squash) commits on the base branch
    merge_commits_with_trailer: int = 0
    commits_outside_prs: int = 0  # delivered with a trailer, never seen in a PR
    commits_replaced_in_prs: int = 0  # delivered with a trailer, dropped from its PR (rebase)
    tasks_done: int = 0
    decisions_proposed: int = 0
    decisions_signed: int = 0
    decisions_rejected: int = 0
    signals_raised: int = 0
    signals_handled: int = 0

    def add(self, other: Counts) -> None:
        for f in fields(self):
            setattr(self, f.name, getattr(self, f.name) + getattr(other, f.name))


@dataclass(frozen=True)
class TaskDone:
    task: str
    title: str
    day: int  # of the event that made it done: its last PR merge or close gate
    prs: tuple[str, ...]  # "repo#number"
    commits: int  # of its PRs, as merged
    commits_with_trailer: int


@dataclass(frozen=True)
class Outcome:
    """A decision proposed or a signal raised in the window, and how it ended."""

    id: str
    label: str  # subject or reason
    day: int
    state: str
    minutes: int | None  # to the first signature or rejection, or to handling


@dataclass(frozen=True)
class OpenSession:
    session: str
    task: str
    tool: str
    day: int  # started


@dataclass(frozen=True)
class PrCommits:
    prs: int = 0
    commits: int = 0
    commits_with_trailer: int = 0


@dataclass
class Metrics:
    days: dict[int, Counts]
    tasks_done: list[TaskDone]
    decisions: list[Outcome]
    signals: list[Outcome]
    open_sessions: list[OpenSession]  # at the end of the window
    before_first_session: PrCommits  # PRs first seen before any session existed
    open_prs: PrCommits  # at the end of the window
    events: int
    at: str | None

    @property
    def total(self) -> Counts:
        total = Counts()
        for counts in self.days.values():
            total.add(counts)
        return total


@dataclass
class _Pr:
    first: int  # position of its first observation
    commits: tuple[Commit, ...] = ()  # as last observed, without the merge commit
    merged_at: int | None = None
    merge_commit: str | None = None
    closed: bool = False


def compute(
    events: Iterable[Mapping[str, Any]],
    *,
    utc_offset_minutes: int = 0,
    first_day: int | None = None,
    last_day: int | None = None,
) -> Metrics:
    """Metrics of the days from `first_day` to `last_day` (inclusive, None = the log's).

    States are those at the end of `last_day`: the log is cut there before it is
    projected. Canonical order never goes back in `clock.ms`, so the cut is a prefix.
    """
    by_id = {e["id"]: dict(e) for e in events}

    def day(event: Mapping[str, Any]) -> int:
        return day_of(event["clock"]["ms"], utc_offset_minutes)

    log = [by_id[i] for i in order(by_id.values())]
    if last_day is not None:
        log = [e for e in log if day(e) <= last_day]
    if not log:
        return Metrics({}, [], [], [], [], PrCommits(), PrCommits(), 0, None)
    doc = project(log).doc
    rejected = {entry["event"] for entry in doc["invalid_by_authority"]}
    pos = {e["id"]: n for n, e in enumerate(log)}
    start = day(log[0]) if first_day is None else first_day
    end = day(log[-1]) if last_day is None else last_day
    days = {d: Counts() for d in range(start, end + 1)}

    def counts(at: int) -> Counts | None:
        """The counts of the day of the event at position `at`, if in the window."""
        return days.get(day(log[at]))

    def tool(actor: Mapping[str, Any]) -> str:
        return str(actor.get("tool", actor["kind"]))

    first_session: int | None = None
    trailers: dict[Commit, int] = {}  # commit -> position of its first `commit` delivery
    prs: dict[tuple[str, int], _Pr] = {}
    seen_in_prs: set[Commit] = set()  # in any observation of a PR
    for n, event in enumerate(log):
        if event["id"] in rejected:
            continue
        type_, data, c = event["type"], event["data"], counts(n)
        if type_ == "session.started":
            first_session = n if first_session is None else first_session
            if c is not None:
                c.sessions_started[tool(event["actor"])] += 1
        elif type_ == "session.ended" and c is not None:
            c.sessions_ended[tool(doc["sessions"][data["session"]]["actor"])] += 1
        elif type_ in _COUNTED and c is not None:
            name = _COUNTED[type_]
            setattr(c, name, getattr(c, name) + 1)
        elif type_ == "delivery.observed" and data["kind"] == "commit":
            if isinstance(data["ref"], str):
                trailers.setdefault((data["repo"], data["ref"]), n)
        elif type_ == "delivery.observed" and data["kind"] in PR_KINDS:
            pr = prs.setdefault((data["repo"], data["ref"]), _Pr(first=n))
            if data["kind"] == "pr_closed":
                pr.closed = True
            elif pr.merged_at is None:
                merge = data.get("merge_commit")
                pr.commits = tuple(
                    (a["repo"], a["sha"])
                    for a in data["anchors"]
                    if a["kind"] == "commit" and (a["repo"], a["sha"]) != (data["repo"], merge)
                )
                seen_in_prs.update(pr.commits)
                if data["kind"] == "pr_merged":
                    pr.merged_at, pr.merge_commit = n, merge

    def with_trailer(commits: Iterable[Commit]) -> int:
        return sum(1 for key in commits if key in trailers)

    before = PrCommits()
    open_prs = PrCommits()
    delivered: set[Commit] = set()
    for (repo, _), pr in prs.items():
        delivered.update(pr.commits)
        if pr.merge_commit is not None:
            delivered.add((repo, pr.merge_commit))
        if pr.merged_at is None and pr.closed:
            continue  # closed without merge: it delivered nothing
        stats = PrCommits(1, len(pr.commits), with_trailer(pr.commits))
        if first_session is None or pr.first < first_session:
            if counts(pr.first if pr.merged_at is None else pr.merged_at) is not None:
                before = _plus(before, stats)
        elif pr.merged_at is None:
            open_prs = _plus(open_prs, stats)
        elif (c := counts(pr.merged_at)) is not None:
            c.pr_commits += stats.commits
            c.pr_commits_with_trailer += stats.commits_with_trailer
            if pr.merge_commit is not None:
                c.merge_commits += 1
                c.merge_commits_with_trailer += with_trailer([(repo, pr.merge_commit)])
    for key, n in trailers.items():
        if key in delivered or (c := counts(n)) is None:
            continue
        if key in seen_in_prs:
            c.commits_replaced_in_prs += 1
        else:
            c.commits_outside_prs += 1

    close_gates = [g for g, gate in doc["gates"].items() if gate["point"] == "close"]
    tasks_done: list[TaskDone] = []
    for task_id, task in doc["tasks"].items():
        if task["state"] not in DONE_STATES:
            continue
        task_prs = [prs[(p["repo"], p["number"])] for p in task["prs"]]
        steps = [pr.merged_at for pr in task_prs if pr.merged_at is not None]
        for gate in close_gates:
            evaluation = doc["gate_results"].get(gate, {}).get(task_id)
            if evaluation is not None:
                steps.append(pos[evaluation["evaluation"]])
        done_at = max(steps)
        c = counts(done_at)
        if c is None:
            continue
        c.tasks_done += 1
        commits = [key for pr in task_prs for key in pr.commits]
        tasks_done.append(
            TaskDone(
                task=task_id,
                title=task["title"],
                day=day(log[done_at]),
                prs=tuple(f"{p['repo']}#{p['number']}" for p in task["prs"]),
                commits=len(commits),
                commits_with_trailer=with_trailer(commits),
            )
        )

    def outcome(entity_id: str, label: str, closed_by: str | None, state: str) -> Outcome:
        opened = log[pos[entity_id]]
        minutes = None
        if closed_by is not None:
            elapsed = log[pos[closed_by]]["clock"]["ms"] - opened["clock"]["ms"]
            minutes = elapsed // 60_000
        return Outcome(entity_id, label, day(opened), state, minutes)

    decisions = [
        outcome(d_id, d["subject"], d["history"][0] if d["history"] else None, d["state"])
        for d_id, d in doc["decisions"].items()
        if counts(pos[d_id]) is not None
    ]
    signals = [
        outcome(s_id, s["reason"], s.get("handled_by"), s["state"])
        for s_id, s in doc["signals"].items()
        if counts(pos[s_id]) is not None
    ]
    open_sessions = [
        OpenSession(s_id, s["task"], tool(s["actor"]), day(log[pos[s_id]]))
        for s_id, s in doc["sessions"].items()
        if s["state"] == "started"
    ]
    return Metrics(
        days=days,
        tasks_done=sorted(tasks_done, key=lambda t: (t.day, t.title, t.task)),
        decisions=sorted(decisions, key=lambda o: (pos[o.id], o.id)),
        signals=sorted(signals, key=lambda o: (pos[o.id], o.id)),
        open_sessions=sorted(open_sessions, key=lambda s: (pos[s.session], s.session)),
        before_first_session=before,
        open_prs=open_prs,
        events=len(log),
        at=log[-1]["id"],
    )


def _plus(a: PrCommits, b: PrCommits) -> PrCommits:
    return PrCommits(
        a.prs + b.prs, a.commits + b.commits, a.commits_with_trailer + b.commits_with_trailer
    )
