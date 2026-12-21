"""Dogfood metrics: counts per day from a log and the State projected from it."""

import random
from collections import Counter
from typing import Any

from agatha_core.metrics import DAY_MS, Counts, Outcome, PrCommits, TaskDone, compute, day_of
from testkit import log_builder

API = "github.com/org/api"
HOUR = 3_600_000
OFFSET = -180  # UTC-03:00
D0 = day_of(log_builder.T0, OFFSET)  # 2026-10-21: the team is created at 05:00 local


def local(day: int, hour: float) -> int:
    """Clock ms of `hour` o'clock (UTC-03:00) on day D0 + `day`."""
    return (D0 + day) * DAY_MS + int((hour + 3) * HOUR)


def commit(sha: str) -> dict[str, str]:
    return {"kind": "commit", "repo": API, "sha": sha}


class Week:
    """Two days of work on two tasks, with a PR merged before the first session."""

    def __init__(self) -> None:
        log = log_builder.LogBuilder()
        log.create_team("p_luis")
        log.grant("p_luis", "p_luis", "decider")
        log.grant("p_luis", "p_luis", "dev")
        log.register_node_key("p_luis", "k_luis_mac")
        log.register_node_key("p_luis", "k_ci", node="n_ci")
        self.log = log
        # day 0: a PR from before Agatha, two tasks, two sessions, a commit, a proposal
        self.deliver("pr_opened", 1, local(0, 9), anchors=[commit("c0")])
        self.deliver(
            "pr_merged", 1, local(0, 9.5), anchors=[commit("c0"), commit("m1")], merge_commit="m1"
        )
        init = self.person(
            "initiative.created", local(0, 10), {"title": "I", "repos": [API], "priority": 1}
        )
        self.a = self.person("task.created", local(0, 10.1), {"initiative": init, "title": "A"})
        self.b = self.person("task.created", local(0, 10.2), {"initiative": init, "title": "B"})
        self.sa = self.agent("session.started", local(0, 11), {"task": self.a, "trace_level": 2})
        self.sb = self.agent(
            "session.started", local(0, 12), {"task": self.b, "trace_level": 2}, tool="codex"
        )
        self.deliver("commit", "a1", local(0, 13), anchors=[commit("a1")], session=self.sa)
        self.deliver("commit", "a0", local(0, 13.5), anchors=[commit("a0")], session=self.sa)
        self.deliver("pr_opened", 2, local(0, 14), anchors=[commit("a1"), commit("a0")])
        self.decision = self.agent(
            "decision.proposed",
            local(0, 15),
            {
                "subject": "Pick",
                "alternatives": ["x", "y"],
                "recommended": 0,
                "scope": "team",
                "anchors": [],
            },
        )
        # day 1: a rebase drops a0 for a2, the PR merges, a stray commit, a signal, a new PR
        self.deliver("commit", "a2", local(1, 8), anchors=[commit("a2")], session=self.sa)
        self.deliver(
            "pr_merged",
            2,
            local(1, 9),
            anchors=[commit("a1"), commit("a2"), commit("m2")],
            merge_commit="m2",
        )
        self.person("decision.signed", local(1, 9.5), {"proposal": self.decision, "choice": 0})
        self.deliver("commit", "x9", local(1, 10), anchors=[commit("x9")], session=self.sb)
        self.agent("session.ended", local(1, 11), {"session": self.sa})
        self.agent("session.ended", local(1, 11.5), {"session": self.sa})  # rejected: ended
        self.signal = self.agent(
            "signal.raised", local(1, 12), {"severity": 2, "reason": "No context", "anchors": []}
        )
        self.person("signal.handled", local(1, 12.75), {"signal": self.signal, "action": "fixed"})
        self.deliver("commit", "b1", local(1, 13), anchors=[commit("b1")], session=self.sb)
        self.deliver("pr_opened", 3, local(1, 13.5), anchors=[commit("b1")])

    def person(self, type_: str, wall: int, data: dict[str, Any]) -> str:
        return str(self.log.emit(type_, self.log.person("p_luis"), data, wall=wall)["id"])

    def agent(self, type_: str, wall: int, data: dict[str, Any], tool: str = "claude-code") -> str:
        actor = self.log.agent("p_luis", tool)
        return str(self.log.emit(type_, actor, data, wall=wall)["id"])

    def deliver(self, kind: str, ref: Any, wall: int, **data: Any) -> str:
        data = {"kind": kind, "repo": API, "ref": ref, "anchors": [], **data}
        return str(
            self.log.emit("delivery.observed", self.log.system("n_ci"), data, wall=wall)["id"]
        )


def test_day_of_follows_the_utc_offset() -> None:
    late_evening = local(0, 23)  # 2026-10-22T02:00Z
    assert day_of(late_evening, OFFSET) == D0
    assert day_of(late_evening, 0) == D0 + 1
    assert day_of(D0 * DAY_MS - 1, 0) == D0 - 1


def test_counts_per_day() -> None:
    week = Week()
    m = compute(week.log.events, utc_offset_minutes=OFFSET)
    assert sorted(m.days) == [D0, D0 + 1]
    day0, day1 = m.days[D0], m.days[D0 + 1]
    assert day0.sessions_started == Counter({"claude-code": 1, "codex": 1})
    assert day0.decisions_proposed == 1
    assert (day0.pr_commits, day0.merge_commits, day0.commits_outside_prs) == (0, 0, 0)
    assert day0.commits_replaced_in_prs == 1  # a0, dropped from PR 2 by the rebase
    assert day1.sessions_ended == Counter({"claude-code": 1})
    # PR 2 as merged: a1 and a2, both with the trailer; m2 is the squash commit on main
    assert (day1.pr_commits, day1.pr_commits_with_trailer) == (2, 2)
    assert (day1.merge_commits, day1.merge_commits_with_trailer) == (1, 0)
    # x9 is in no PR; b1 is in the open PR 3
    assert (day1.commits_outside_prs, day1.commits_replaced_in_prs) == (1, 0)
    assert day1.tasks_done == 1
    assert (day1.decisions_signed, day1.decisions_rejected) == (1, 0)
    assert (day1.signals_raised, day1.signals_handled) == (1, 1)
    total = m.total
    assert total.sessions_started == Counter({"claude-code": 1, "codex": 1})
    assert total.pr_commits == 2 and total.tasks_done == 1


def test_prs_before_the_first_session_and_open_prs_are_apart() -> None:
    m = compute(Week().log.events, utc_offset_minutes=OFFSET)
    assert m.before_first_session == PrCommits(prs=1, commits=1, commits_with_trailer=0)
    assert m.open_prs == PrCommits(prs=1, commits=1, commits_with_trailer=1)


def test_tasks_decisions_signals_and_open_sessions() -> None:
    week = Week()
    m = compute(week.log.events, utc_offset_minutes=OFFSET)
    assert m.tasks_done == [
        TaskDone(
            task=week.a,
            title="A",
            day=D0 + 1,
            prs=(f"{API}#2",),
            commits=2,
            commits_with_trailer=2,
        )
    ]
    # proposed 15:00 day 0, signed 09:30 day 1
    assert m.decisions == [Outcome(week.decision, "Pick", D0, "signed", 18 * 60 + 30)]
    assert m.signals == [Outcome(week.signal, "No context", D0 + 1, "handled", 45)]
    assert [(s.session, s.task, s.tool, s.day) for s in m.open_sessions] == [
        (week.sb, week.b, "codex", D0)
    ]
    assert m.events == len(week.log.events)
    assert m.at == week.log.events[-1]["id"]


def test_last_day_is_the_state_at_the_end_of_that_day() -> None:
    week = Week()
    m = compute(week.log.events, utc_offset_minutes=OFFSET, last_day=D0)
    assert sorted(m.days) == [D0]
    assert m.tasks_done == []
    assert m.decisions == [Outcome(week.decision, "Pick", D0, "proposed", None)]
    assert m.open_prs == PrCommits(prs=1, commits=2, commits_with_trailer=2)  # a1, a0
    assert {s.session for s in m.open_sessions} == {week.sa, week.sb}


def test_first_day_skips_earlier_counts_but_not_earlier_state() -> None:
    week = Week()
    m = compute(week.log.events, utc_offset_minutes=OFFSET, first_day=D0 + 1)
    assert sorted(m.days) == [D0 + 1]
    assert m.total.sessions_started == Counter()
    assert m.total.sessions_ended == Counter({"claude-code": 1})
    assert m.decisions == []  # proposed before the window
    assert m.total.decisions_signed == 1
    assert [t.task for t in m.tasks_done] == [week.a]
    assert m.before_first_session == PrCommits()


def test_window_days_without_events_are_listed() -> None:
    m = compute(Week().log.events, utc_offset_minutes=OFFSET, first_day=D0, last_day=D0 + 3)
    assert sorted(m.days) == [D0, D0 + 1, D0 + 2, D0 + 3]
    assert m.days[D0 + 3] == Counts()


def test_done_by_a_close_gate_counts_on_the_evaluation_day() -> None:
    week = Week()
    log = week.log
    gate = log.emit(
        "gate.configured",
        log.person("p_luis"),
        {"point": "close", "rules": [], "strict": False},
        wall=local(1, 14),
    )["id"]
    log.emit(
        "gate.evaluated",
        log.system("n_ci"),
        {
            "gate": gate,
            "target": week.a,
            "commit": "m2",
            "scanner_version": "0.1.0",
            "index_hash": "h",
            "rule_versions": [],
            "violations": [],
            "result": "passed",
        },
        wall=local(2, 9),
    )
    m = compute(log.events, utc_offset_minutes=OFFSET)
    assert [(t.task, t.day) for t in m.tasks_done] == [(week.a, D0 + 2)]
    assert (m.days[D0 + 1].tasks_done, m.days[D0 + 2].tasks_done) == (0, 1)


def test_same_metrics_for_any_arrival_order() -> None:
    events = Week().log.events
    expected = compute(events, utc_offset_minutes=OFFSET)
    rng = random.Random(7)
    for _ in range(5):
        shuffled = list(events)
        rng.shuffle(shuffled)
        assert compute(shuffled, utc_offset_minutes=OFFSET) == expected


def test_empty_log() -> None:
    m = compute([])
    assert (m.days, m.tasks_done, m.events, m.at) == ({}, [], 0, None)
