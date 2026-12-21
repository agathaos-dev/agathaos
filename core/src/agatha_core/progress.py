"""Progress: how far each initiative is, when it started and closed, and how fast it moves.

Read-only and deterministic: the result depends only on the State that `project`
computed, the valid events in canonical order (for their clocks), and the
parameters the reader passes, `now_ms` included. Nothing here reads a clock or
decides an entity's state (CLAUDE.md, invariants 1 and 3); task and initiative
states are the State's. The rules (decision record 0194):

- completion = the weights of the tasks not cancelled / their count, floored to a
  whole percent, so an initiative shows 100 only when every task counted is done.
  A task weighs by how far it got (`WEIGHTS`): open 0, in progress 12.5, in
  review 25, done or deployed 100; a blocked task keeps 12.5 if it had started;
- a task started at its first session or the first observation of one of its
  counted PRs, whichever comes first; it is done at the latest merge of its PRs
  or evaluation of a close gate in force (the event that made it done);
- an initiative started when its first task started, and closed when its last
  task went done (state done) or when it was cancelled;
- velocity = tasks done in the last `velocity_weeks` weeks before `now_ms`,
  per week; the forecast close is `now_ms` + tasks left / velocity;
- lead time = created to done, cycle time = started to done, in days (medians);
- a task is stale when it is in progress or in review with no event on it for
  `stale_days` days: open tasks are a backlog, not stalled work.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any

from agatha_core.metrics import DAY_MS, day_of
from agatha_core.projection import DONE_STATES, PR_KINDS, replaced
from agatha_core.task_view import task_basis

WEEK_MS = 7 * DAY_MS
ACTIVE = ("in_progress", "in_review")
# How much of a task each state counts for, in thousandths of the task (decision
# record 0194): 125 is 12.5 %. A state missing here (open, cancelled) counts 0.
WEIGHTS = {"in_progress": 125, "in_review": 250, "done": 1000, "deployed": 1000}
WHOLE = 1000
# Weeks of throughput shown, the last one ending on the day of `now_ms`.
THROUGHPUT_WEEKS = 8


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    values = sorted(values)
    mid = len(values) // 2
    middle = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
    return round(middle, 1)


def _whole(value: float) -> int | float:
    """12.5 stays 12.5; 25.0 is shown as 25."""
    return int(value) if value == int(value) else value


def _days(ms: int) -> float:
    return ms / DAY_MS


def task_weight(state: str, *, started: bool) -> int:
    """How much of the task its state counts for, in thousandths: a blocked task
    keeps the weight of having started."""
    if state == "blocked":
        return WEIGHTS["in_progress"] if started else 0
    return WEIGHTS.get(state, 0)


def percent(weight: int, total: int) -> int | None:
    """Whole percent of `total` tasks that `weight` thousandths make, floored; None
    without a task counted."""
    return None if total == 0 else weight * 100 // (total * WHOLE)


def compute(
    doc: Mapping[str, Any],
    events: Iterable[Mapping[str, Any]],
    *,
    now_ms: int,
    utc_offset_minutes: int = 0,
    stale_days: int = 14,
    velocity_weeks: int = 4,
) -> dict[str, Any]:
    """The progress view of the State `doc`; `events` are the log's valid events in
    canonical order. Initiatives come by completion, highest first (cancelled last,
    then those without tasks), ties by title."""
    rejected = {entry["event"] for entry in doc["invalid_by_authority"]}
    log = [e for e in events if e["id"] not in rejected]
    pos = {e["id"]: n for n, e in enumerate(log)}
    clock = {e["id"]: int(e["clock"]["ms"]) for e in log}
    type_of = {e["id"]: str(e["type"]) for e in log}
    tasks: Mapping[str, Mapping[str, Any]] = doc["tasks"]

    pr_tasks: dict[tuple[str, int], list[str]] = defaultdict(list)
    for task_id, task in tasks.items():
        for pr in task["prs"]:
            pr_tasks[(pr["repo"], pr["number"])].append(task_id)
    pr_first: dict[tuple[str, int], str] = {}
    pr_merged: dict[tuple[str, int], str] = {}
    activity: dict[str, str] = {}  # task -> its latest event
    for event in log:
        data = event["data"] if isinstance(event.get("data"), Mapping) else {}
        touched: list[str] = []
        if isinstance(data.get("task"), str) and data["task"] in tasks:
            touched.append(data["task"])
        session = doc["sessions"].get(data.get("session")) if "session" in data else None
        if session is not None and session["task"] in tasks:
            touched.append(session["task"])
        if event["type"] == "task.created" and event["id"] in tasks:
            touched.append(event["id"])
        if event["type"] == "delivery.observed" and data.get("kind") in PR_KINDS:
            key = (data["repo"], data["ref"])
            pr_first.setdefault(key, event["id"])
            if data["kind"] == "pr_merged":
                pr_merged.setdefault(key, event["id"])
            touched.extend(pr_tasks.get(key, ()))
        for task_id in touched:
            activity[task_id] = event["id"]

    close_gates = [
        g for g, gate in doc["gates"].items() if gate["point"] == "close" and not replaced(gate)
    ]
    confirmed_deps = [d for d in doc.get("dependencies", {}).values() if d["state"] == "confirmed"]

    def moved(event_id: str | None) -> dict[str, Any] | None:
        if event_id is None or event_id not in clock:
            return None
        return {"event": event_id, "type": type_of[event_id], "at": clock[event_id]}

    def at(event_id: str | None) -> int | None:
        return None if event_id is None else clock.get(event_id)

    def task_row(task_id: str) -> dict[str, Any]:
        task = tasks[task_id]
        state = task["state"]
        prs = [(pr["repo"], pr["number"]) for pr in task["prs"]]
        firsts = [pr_first[k] for k in prs if k in pr_first]
        starts = [s for s in task["sessions"] if s in pos] + firsts
        started = min(starts, key=pos.__getitem__) if starts else None
        review = min(firsts, key=pos.__getitem__) if firsts else None
        done = None
        if state in DONE_STATES:
            steps = [pr_merged[k] for k in prs if k in pr_merged]
            for gate in close_gates:
                evaluation = doc["gate_results"].get(gate, {}).get(task_id)
                if evaluation is not None and evaluation["evaluation"] in pos:
                    steps.append(evaluation["evaluation"])
            done = max(steps, key=pos.__getitem__) if steps else None
        cancelled = task.get("cancelled_by")
        if state == "cancelled":
            mover = cancelled
        elif state in DONE_STATES:
            mover = done
        elif state == "in_review":
            mover = review
        elif state == "in_progress":
            mover = started
        elif state == "blocked":
            deps = [
                d["confirmed_by"]
                for d in confirmed_deps
                if d["from"] == task_id and d.get("confirmed_by") in pos
            ]
            mover = max(deps, key=pos.__getitem__) if deps else task_id
        else:
            mover = task_id
        created_ms, started_ms, done_ms = clock[task_id], at(started), at(done)
        last = at(activity.get(task_id)) or created_ms
        weight = task_weight(state, started=started is not None)
        return {
            "id": task_id,
            "title": task["title"],
            "state": state,
            "weight": None if state == "cancelled" else weight,
            "percent": None if state == "cancelled" else _whole(weight * 100 / WHOLE),
            "basis": task_basis(doc, task_id),
            "moved_by": moved(mover),
            "created": created_ms,
            "started": started_ms,
            "done": done_ms,
            "cancelled": at(cancelled) if state == "cancelled" else None,
            "last_activity": last,
            "lead_time_days": None if done_ms is None else round(_days(done_ms - created_ms), 1),
            "cycle_time_days": None
            if done_ms is None or started_ms is None
            else round(_days(done_ms - started_ms), 1),
            "stale": state in ACTIVE and now_ms - last >= stale_days * DAY_MS,
        }

    rows = {t: task_row(t) for t in tasks if t in clock}
    today = day_of(now_ms, utc_offset_minutes)
    since = now_ms - velocity_weeks * WEEK_MS

    def throughput(done_ms: list[int]) -> list[dict[str, int]]:
        weeks = []
        for back in range(THROUGHPUT_WEEKS - 1, -1, -1):
            last_day = today - 7 * back
            first_day = last_day - 6
            count = sum(
                1 for ms in done_ms if first_day <= day_of(ms, utc_offset_minutes) <= last_day
            )
            weeks.append({"first_day": first_day, "last_day": last_day, "done": count})
        return weeks

    def indicators(task_rows: list[dict[str, Any]]) -> dict[str, Any]:
        counted = [r for r in task_rows if r["state"] != "cancelled"]
        finished = [r for r in counted if r["state"] in DONE_STATES]
        done_ms = [r["done"] for r in finished if r["done"] is not None]
        by_state: dict[str, int] = defaultdict(int)
        for r in task_rows:
            by_state[r["state"]] += 1
        recent = sum(1 for ms in done_ms if since < ms <= now_ms)
        return {
            "done": len(finished),
            "total": len(counted),
            "percent": percent(sum(r["weight"] for r in counted), len(counted)),
            "by_state": dict(sorted(by_state.items())),
            "velocity": round(recent / velocity_weeks, 2),
            "wip": sum(1 for r in counted if r["state"] in ACTIVE),
            "blocked": sum(1 for r in counted if r["state"] == "blocked"),
            "stale": sum(1 for r in counted if r["stale"]),
            "lead_time_days": _median(
                [r["lead_time_days"] for r in finished if r["lead_time_days"] is not None]
            ),
            "cycle_time_days": _median(
                [r["cycle_time_days"] for r in finished if r["cycle_time_days"] is not None]
            ),
            "throughput": throughput(done_ms),
        }

    def burn(task_rows: list[dict[str, Any]], first: int, last: int) -> list[dict[str, int]]:
        """Per day from `first` to `last`: tasks in scope (created, not cancelled) and
        done at the end of that day."""
        points = []
        span = range(day_of(first, utc_offset_minutes), day_of(last, utc_offset_minutes) + 1)
        for d in span:

            def by(ms: int | None, d: int = d) -> bool:
                return ms is not None and day_of(ms, utc_offset_minutes) <= d

            scope = sum(1 for r in task_rows if by(r["created"]) and not by(r["cancelled"]))
            done = sum(1 for r in task_rows if by(r["done"]) and not by(r["cancelled"]))
            points.append({"day": d, "scope": scope, "done": done})
        return points

    initiatives = []
    for initiative_id, initiative in doc["initiatives"].items():
        if initiative_id not in clock:
            continue
        task_rows = [rows[t] for t in initiative["tasks"] if t in rows]
        shown = indicators(task_rows)
        starts = [r["started"] for r in task_rows if r["started"] is not None]
        started = min(starts) if starts else None
        state = initiative["state"]
        closed = None
        if state == "cancelled":
            closed = at(initiative.get("cancelled_by"))
        elif state == "done":
            closed = max((r["done"] for r in task_rows if r["done"] is not None), default=None)
        left = shown["total"] - shown["done"]
        forecast = None
        if closed is None and left > 0 and shown["velocity"] > 0:
            forecast = now_ms + round(left / shown["velocity"] * WEEK_MS)
        created = clock[initiative_id]
        initiatives.append(
            {
                "id": initiative_id,
                "title": initiative["title"],
                "state": state,
                "priority": initiative["priority"],
                "created": created,
                "started": started,
                "closed": closed,
                "forecast": forecast,
                **shown,
                "burn": burn(task_rows, started or created, closed or now_ms),
                "tasks": sorted(task_rows, key=lambda r: pos[r["id"]]),
            }
        )

    def order(item: dict[str, Any]) -> tuple[Any, ...]:
        p = item["percent"]
        return (item["state"] == "cancelled", p is None, -(p or 0), item["title"], item["id"])

    team = indicators(list(rows.values()))
    return {
        "at": log[-1]["id"] if log else None,
        "now": now_ms,
        "today": today,
        "utc_offset_minutes": utc_offset_minutes,
        "stale_days": stale_days,
        "velocity_weeks": velocity_weeks,
        "team": team,
        "initiatives": sorted(initiatives, key=order),
    }
