"""Progress: completion, dates and indicators per initiative, from a log and its State."""

import json
from pathlib import Path
from typing import Any

from agatha_core.metrics import DAY_MS
from agatha_core.progress import WEEK_MS, compute, percent, task_weight
from agatha_core.projection import project
from test_metrics import API, D0, OFFSET, Week, commit, local


class Progress(Week):
    """The metrics week, plus: in I, C cancelled, D open, E started long ago and idle;
    initiative J with one task done; initiative K without tasks; L cancelled."""

    def __init__(self) -> None:
        super().__init__()
        init = self.log.events[[e["type"] for e in self.log.events].index("initiative.created")]
        self.i = str(init["id"])
        self.c = self.person("task.created", local(1, 14), {"initiative": self.i, "title": "C"})
        self.person("task.cancelled", local(1, 15), {"task": self.c})
        self.d = self.person("task.created", local(1, 16), {"initiative": self.i, "title": "D"})
        self.e = self.person("task.created", local(1, 16.5), {"initiative": self.i, "title": "E"})
        self.se = self.agent("session.started", local(1, 17), {"task": self.e, "trace_level": 2})
        self.j = self.initiative("J", local(2, 9))
        self.f = self.person("task.created", local(2, 9.5), {"initiative": self.j, "title": "F"})
        sf = self.agent("session.started", local(3, 10), {"task": self.f, "trace_level": 2})
        self.deliver("commit", "f1", local(3, 11), anchors=[commit("f1")], session=sf)
        self.deliver("pr_opened", 4, local(4, 9), anchors=[commit("f1")])
        self.merged_f = self.deliver(
            "pr_merged", 4, local(5, 9), anchors=[commit("f1"), commit("m4")], merge_commit="m4"
        )
        self.k = self.initiative("K", local(5, 10))
        self.l_ = self.initiative("L", local(5, 11))
        self.person("initiative.cancelled", local(5, 12), {"initiative": self.l_})

    def initiative(self, title: str, wall: int) -> str:
        data = {"title": title, "repos": [API], "priority": 1}
        return self.person("initiative.created", wall, data)

    def view(self, now: int, **kw: Any) -> dict[str, Any]:
        events = self.log.events
        return compute(project(events).doc, events, now_ms=now, utc_offset_minutes=OFFSET, **kw)


NOW = local(20, 12)  # day 20: E has been idle for 19 days


def by_id(view: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {i["id"]: i for i in view["initiatives"]}


def test_percent_is_floored_and_none_without_tasks() -> None:
    # weights in thousandths of a task
    assert percent(0, 0) is None
    assert percent(2000, 3) == 66
    assert percent(199_000, 200) == 99  # never 100 before the last task is done
    assert percent(199_000 + 250, 200) == 99  # nor with the last one in review
    assert percent(3000, 3) == 100
    assert percent(125, 1) == 12  # started: 12.5, floored


def test_a_task_weighs_by_how_far_it_got() -> None:
    assert task_weight("open", started=False) == 0
    assert task_weight("in_progress", started=True) == 125
    assert task_weight("in_review", started=True) == 250
    assert task_weight("done", started=True) == 1000
    assert task_weight("deployed", started=True) == 1000
    assert task_weight("blocked", started=True) == 125  # keeps having started
    assert task_weight("blocked", started=False) == 0
    assert task_weight("cancelled", started=True) == 0


def test_initiatives_by_completion_cancelled_last() -> None:
    p = Progress()
    view = p.view(NOW)
    assert [i["title"] for i in view["initiatives"]] == ["J", "I", "K", "L"]
    i = by_id(view)[p.i]
    # A done 100, B in review 25, D open 0, E in progress 12.5; C cancelled does not
    # count: 137.5 / 4 = 34.375
    assert (i["done"], i["total"], i["percent"]) == (1, 4, 34)
    assert i["by_state"] == {
        "cancelled": 1,
        "done": 1,
        "in_progress": 1,
        "in_review": 1,
        "open": 1,
    }
    assert by_id(view)[p.j]["percent"] == 100
    assert by_id(view)[p.k]["percent"] is None


def test_dates_started_closed_and_forecast() -> None:
    p = Progress()
    view = by_id(p.view(local(6, 12)))
    i, j, k, l_ = view[p.i], view[p.j], view[p.k], view[p.l_]
    assert i["created"] == local(0, 10)
    assert i["started"] == local(0, 11)  # A's first session
    assert i["closed"] is None
    # one task done in the last 4 weeks: 0.25 per week, 3 left -> 12 weeks
    assert i["velocity"] == 0.25
    assert i["forecast"] == local(6, 12) + 12 * WEEK_MS
    assert j["started"] == local(3, 10)
    assert j["closed"] == local(5, 9)  # F's merge
    assert j["forecast"] is None
    assert (k["started"], k["closed"], k["forecast"]) == (None, None, None)
    assert l_["state"] == "cancelled" and l_["closed"] == local(5, 12)


def test_no_forecast_without_velocity() -> None:
    p = Progress()
    i = by_id(p.view(local(40, 12)))[p.i]  # A was done more than 4 weeks ago
    assert i["velocity"] == 0
    assert i["forecast"] is None


def test_tasks_with_dates_times_and_what_moved_them() -> None:
    p = Progress()
    tasks = {t["title"]: t for t in by_id(p.view(NOW))[p.i]["tasks"]}
    assert list(tasks) == ["A", "B", "C", "D", "E"]
    a, b, c, d, e = (tasks[x] for x in "ABCDE")
    assert [tasks[x]["percent"] for x in "ABCDE"] == [100, 25, None, 0, 12.5]
    assert (a["created"], a["started"], a["done"]) == (local(0, 10.1), local(0, 11), local(1, 9))
    assert a["moved_by"]["type"] == "delivery.observed" and a["moved_by"]["at"] == local(1, 9)
    assert a["lead_time_days"] == round((local(1, 9) - local(0, 10.1)) / DAY_MS, 1)
    assert a["cycle_time_days"] == round((local(1, 9) - local(0, 11)) / DAY_MS, 1)
    assert b["state"] == "in_review" and b["moved_by"]["at"] == local(1, 13.5)
    assert b["basis"] == [{"code": "pr_open", "repo": API, "number": 3}, {"code": "no_close_gate"}]
    assert c["state"] == "cancelled" and c["cancelled"] == local(1, 15)
    assert c["moved_by"]["type"] == "task.cancelled"
    assert d["moved_by"] == {"event": p.d, "type": "task.created", "at": local(1, 16)}
    assert d["started"] is None and not d["stale"]  # open: backlog, not stalled
    assert e["moved_by"] == {"event": p.se, "type": "session.started", "at": local(1, 17)}
    assert e["stale"] and e["last_activity"] == local(1, 17)
    # B moved on day 1 too, but stays under 14 days at day 10
    assert not by_id(p.view(local(10, 12)))[p.i]["tasks"][1]["stale"]


def test_indicators_wip_blocked_stale_and_medians() -> None:
    p = Progress()
    team = p.view(NOW)["team"]
    # A and F done, B in review, E in progress, D open: 237.5 / 5 = 47.5
    assert (team["done"], team["total"], team["percent"]) == (2, 5, 47)
    assert (team["wip"], team["blocked"], team["stale"]) == (2, 0, 2)  # B and E idle at day 20
    lead_a = (local(1, 9) - local(0, 10.1)) / DAY_MS
    lead_f = (local(5, 9) - local(2, 9.5)) / DAY_MS
    assert team["lead_time_days"] == round((round(lead_a, 1) + round(lead_f, 1)) / 2, 1)


def test_blocked_task_moved_by_its_dependency() -> None:
    p = Progress()
    proposal = p.agent(
        "dependency.proposed",
        local(2, 8),
        {"from": p.d, "to": p.b, "origin": "declared", "anchors": []},
    )
    confirmed = p.person("dependency.confirmed", local(2, 8.5), {"proposal": proposal})
    d = by_id(p.view(NOW))[p.i]["tasks"][3]
    assert d["state"] == "blocked"
    assert d["moved_by"]["event"] == confirmed
    assert by_id(p.view(NOW))[p.i]["blocked"] == 1


def test_burn_up_per_day_and_weekly_throughput() -> None:
    p = Progress()
    view = p.view(local(6, 12))
    j = by_id(view)[p.j]
    assert j["burn"] == [
        {"day": D0 + 3, "scope": 1, "done": 0},
        {"day": D0 + 4, "scope": 1, "done": 0},
        {"day": D0 + 5, "scope": 1, "done": 1},
    ]
    i = by_id(view)[p.i]
    assert i["burn"][0] == {"day": D0, "scope": 2, "done": 0}
    assert i["burn"][1] == {"day": D0 + 1, "scope": 4, "done": 1}  # C cancelled that day
    assert i["burn"][-1]["day"] == D0 + 6
    weeks = view["team"]["throughput"]
    assert len(weeks) == 8 and weeks[-1]["last_day"] == D0 + 6
    assert weeks[-1] == {"first_day": D0, "last_day": D0 + 6, "done": 2}
    assert sum(w["done"] for w in weeks) == 2


def test_same_log_same_view() -> None:
    p = Progress()
    assert p.view(NOW) == p.view(NOW)
    assert p.view(NOW)["at"] == p.log.events[-1]["id"]
    assert p.view(NOW, stale_days=30)["team"]["stale"] == 0


def test_empty_state() -> None:
    p = Progress()
    doc = project(p.log.events[:1]).doc
    view = compute(doc, p.log.events[:1], now_ms=NOW)
    assert view["initiatives"] == [] and view["team"]["percent"] is None


# The web's Progress page renders this view (web/src/ProgressPage.test.tsx): the
# fixture is core's output for this log, so the page draws what core computes.
WEB_FIXTURE = Path(__file__).resolve().parents[2] / "web/src/fixtures/progress.json"
FIXTURE_NOW = local(6, 12)


def fixture_view() -> dict[str, Any]:
    return Progress().view(FIXTURE_NOW)


def test_the_web_fixture_is_core_output() -> None:
    expected = json.loads(json.dumps(fixture_view()))
    assert json.loads(WEB_FIXTURE.read_text(encoding="utf-8")) == expected, (
        "regenerate: uv run python core/tests/test_progress.py"
    )


if __name__ == "__main__":
    WEB_FIXTURE.write_text(json.dumps(fixture_view(), indent=2) + "\n", encoding="utf-8")
