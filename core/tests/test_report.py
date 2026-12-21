"""Change-management report: ten merged changes from a fixture log (decision 0125)."""

import json
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from agatha_core.metrics import DAY_MS, day_of
from agatha_core.report import Window, changes
from agatha_core.utc import days_from_civil, format_utc, iso_day, parse_utc
from testkit import ROOT, log_builder

API, WEB = "github.com/acme/api", "github.com/acme/web"
HOUR = 3_600_000
OFFSET = -180  # UTC-03:00
D0 = day_of(log_builder.T0, OFFSET)  # 2026-10-21
GOLDEN = Path(__file__).parent / "fixtures" / "report_changes.json"
SCHEMA = ROOT / "docs" / "specs" / "report.schema.json"
WINDOW = Window(D0 + 1, D0 + 2, OFFSET)


def local(day: int, hour: float) -> int:
    """Clock ms of `hour` o'clock (UTC-03:00) on day D0 + `day`."""
    return (D0 + day) * DAY_MS + int((hour + 3) * HOUR)


def commit(sha: str, repo: str = API) -> dict[str, str]:
    return {"kind": "commit", "repo": repo, "sha": sha}


def pr(number: int, repo: str = API) -> dict[str, Any]:
    return {"kind": "pr", "repo": repo, "number": number}


# The files each merge recorded at ingestion: (changed_files, the paths of its file
# anchors). #104 changed three files and recorded two; #105 and #108 recorded none.
MERGE_FILES: dict[tuple[str, str], tuple[int, list[str]]] = {
    (API, "m101"): (2, ["app/charges.py", "tests/test_charges.py"]),
    (API, "m102"): (1, ["core/x.py"]),
    (API, "m103"): (1, ["app/refunds.py"]),
    (WEB, "m7"): (1, ["src/checkout.tsx"]),
    (API, "m104"): (3, ["app/charges.py", "docs/charges.md"]),
    (API, "m106"): (1, ["app/ledger.py"]),
    (API, "m107"): (1, ["app/ledger.py"]),
    (WEB, "m8"): (1, ["src/cart.tsx"]),
}


class Fixture:
    """Ten changes merged on days 1 and 2, one the day before, one open, one closed.

    | PR | task | sessions | evidence | approvals and decisions |
    | --- | --- | --- | --- | --- |
    | api#101 | T1 | claude-code | CI success, tests, review approved | T1 implements D3 |
    | api#102 | T1 | claude-code | CI success | merge gate on D2 passed |
    | api#103 | T2, proposed by codex | codex | CI failure, success, analysis | review commented |
    | web#7 | T3 | a person | review changes requested, then approved | |
    | api#104 | T4 | copilot | CI failure | touches the file of D1 |
    | api#105 | none | none | none | merged_at not given |
    | api#106 | T5 | claude-code | CI success | D5 superseded by D6 before the merge |
    | api#107 | T5 | claude-code | CI success | D4 signed after the merge |
    | web#8 | T3 | a person | CI success | |
    | api#108 | T4 | copilot | none | close gate on T4 failed |
    """

    def __init__(self) -> None:
        log = log_builder.LogBuilder()
        self.log = log
        log.create_team("p_luis")
        log.grant("p_luis", "p_luis", "decider")
        log.grant("p_luis", "p_luis", "dev")
        log.onboard("p_luis", "p_ana", ["dev"], node_key="k_ana_mac")
        log.register_node_key("p_luis", "k_luis_mac")
        log.register_node_key("p_luis", "k_ci", node="n_ci")
        log.wall = local(0, 6)
        # day 0: plan, decisions, tasks, a change merged before the window
        init = self.person(
            "initiative.created",
            {"title": "Payments", "repos": [API, WEB], "priority": 1},
            local(0, 7),
        )
        self.d1 = self.decide(
            "Charges retry with backoff",
            local(0, 7.5),
            anchors=[{"kind": "file", "repo": API, "path": "app/charges.py", "commit": "c" * 40}],
        )
        self.d2 = self.decide(
            "core must not depend on node",
            local(0, 7.6),
            rule={"kind": "must_not_depend", "from": "core/**", "to": "node/**"},
        )
        self.d3 = self.decide("Use idempotency keys", local(0, 7.7))
        self.d5 = self.decide(
            "Keep the old ledger",
            local(0, 7.8),
            anchors=[{"kind": "file", "repo": API, "path": "app/ledger.py", "commit": "c" * 40}],
        )
        self.gate = self.person(
            "gate.configured", {"point": "merge", "rules": [self.d2], "strict": False}, local(0, 8)
        )
        self.close = self.person(
            "gate.configured", {"point": "close", "rules": [], "strict": False}, local(0, 8.1)
        )
        self.t1 = self.person(
            "task.created",
            {"initiative": init, "title": "Retry failed charges", "implements": [self.d3]},
            local(0, 9),
        )
        proposal = self.agent(
            "task.proposed",
            {"initiative": init, "title": "Refund flow"},
            local(0, 9.1),
            person="p_ana",
            tool="codex",
        )
        self.t2 = self.person(
            "task.created",
            {"initiative": init, "title": "Refund flow", "proposal": proposal},
            local(0, 9.2),
        )
        self.t3 = self.person(
            "task.created", {"initiative": init, "title": "Web checkout"}, local(0, 9.3)
        )
        self.t4 = self.person(
            "task.created", {"initiative": init, "title": "Charge docs"}, local(0, 9.4)
        )
        self.t5 = self.person(
            "task.created", {"initiative": init, "title": "Ledger migration"}, local(0, 9.5)
        )
        self.s1 = self.agent("session.started", {"task": self.t1, "trace_level": 2}, local(0, 10))
        self.s2 = self.agent(
            "session.started",
            {"task": self.t2, "trace_level": 2},
            local(0, 10.1),
            person="p_ana",
            tool="codex",
        )
        self.s3 = self.person(
            "session.started", {"task": self.t3, "trace_level": 1}, local(0, 10.2), person="p_ana"
        )
        self.s4 = self.agent(
            "session.started",
            {"task": self.t4, "trace_level": 2},
            local(0, 10.3),
            person="p_ana",
            tool="copilot",
        )
        self.s5 = self.agent("session.started", {"task": self.t5, "trace_level": 2}, local(0, 10.4))
        self.change(100, ["c100"], local(0, 11), session=self.s1)  # before the window
        # day 1
        self.change(
            101,
            ["c101a", "c101b"],
            local(1, 9),
            session=self.s1,
            ci="success",
            review=("ana-gh", "approved"),
        )
        self.agent(
            "evidence.recorded",
            {"kind": "tests", "result": "passed", "refs": [], "task": self.t1, "session": self.s1},
            local(1, 9.5),
        )
        self.change(102, ["c102"], local(1, 10), session=self.s1, ci="success")
        self.system(
            "gate.evaluated",
            {
                "gate": self.gate,
                "target": pr(102),
                "commit": "c102",
                "scanner_version": "0.1.0",
                "index_hash": "sha256:" + "a" * 64,
                "rule_versions": [self.d2],
                "result": "passed",
                "violations": [],
                "base": "b" * 40,
            },
            local(1, 10.1),
        )
        self.change(
            103,
            ["c103"],
            local(1, 11),
            session=self.s2,
            ci="failure",
            review=("lu-gh", "commented"),
        )
        self.system(
            "evidence.recorded",
            {
                "kind": "ci",
                "result": "success",
                "repo": API,
                "ref": "9103/2",
                "workflow": "CI",
                "refs": [{"kind": "ci", "provider": "github-actions", "run": 9103}, commit("c103")],
            },
            local(1, 11.1),
            source="github-actions",
        )
        self.system(
            "evidence.recorded",
            {
                "kind": "analysis",
                "result": "warning",
                "repo": API,
                "ref": "c103/sha256:" + "f" * 64,
                "source": "semgrep",
                "new": 1,
                "counts": {"error": 0, "warning": 2, "note": 0, "none": 0},
                "new_counts": {"error": 0, "warning": 1, "note": 0, "none": 0},
                "refs": [commit("c103")],
            },
            local(1, 11.2),
            source="sarif",
        )
        self.change(
            7,
            ["w7"],
            local(1, 12),
            session=self.s3,
            repo=WEB,
            review=("lu-gh", "changes_requested"),
        )
        self.review(7, "lu-gh", "approved", "w7", local(1, 12.1), repo=WEB, number=2)
        self.change(104, ["c104"], local(1, 13), session=self.s4, ci="failure")
        self.change(105, ["c105"], local(1, 14), merged_at=False)
        self.d6 = self.decide(
            "Move to the new ledger",
            local(1, 15),
            anchors=[{"kind": "file", "repo": API, "path": "app/ledger.py", "commit": "d" * 40}],
        )
        self.person("decision.superseded", {"original": self.d5, "by": self.d6}, local(1, 15.1))
        # day 2
        self.change(106, ["c106"], local(2, 9), session=self.s5, ci="success")
        self.change(107, ["c107"], local(2, 10), session=self.s5, ci="success")
        self.d4 = self.decide(
            "Everything in the api", local(2, 11), anchors=[{"kind": "repo", "repo": API}]
        )
        self.change(8, ["w8"], local(2, 12), session=self.s3, repo=WEB, ci="success")
        self.change(108, ["c108"], local(2, 13), session=self.s4)
        self.system(
            "gate.evaluated",
            {
                "gate": self.close,
                "target": self.t4,
                "commit": "m108",
                "scanner_version": "none",
                "index_hash": "none",
                "rule_versions": [],
                "result": "failed",
                "violations": [],
            },
            local(2, 13.1),
        )
        self.deliver("pr_opened", 109, local(2, 14), [commit("c109")])
        self.deliver("pr_opened", 110, local(2, 14.1), [commit("c110")])
        self.deliver("pr_closed", 110, local(2, 14.2), [])
        self.agent("session.ended", {"session": self.s1}, local(3, 9))  # after the window

    # -- emitters ---------------------------------------------------------------------

    def person(self, type_: str, data: dict[str, Any], wall: int, person: str = "p_luis") -> str:
        return str(self.log.emit(type_, self.log.person(person), data, wall=wall)["id"])

    def agent(
        self,
        type_: str,
        data: dict[str, Any],
        wall: int,
        person: str = "p_luis",
        tool: str = "claude-code",
    ) -> str:
        return str(self.log.emit(type_, self.log.agent(person, tool), data, wall=wall)["id"])

    def system(self, type_: str, data: dict[str, Any], wall: int, source: str = "git") -> str:
        return str(self.log.emit(type_, self.log.system("n_ci", source), data, wall=wall)["id"])

    def decide(
        self,
        subject: str,
        wall: int,
        anchors: list[dict[str, Any]] | None = None,
        rule: dict[str, Any] | None = None,
    ) -> str:
        data: dict[str, Any] = {
            "subject": subject,
            "alternatives": ["Yes", "No"],
            "recommended": 0,
            "scope": "team",
            "anchors": anchors or [],
        }
        if rule is not None:
            data["rule"] = rule
        proposed = self.agent("decision.proposed", data, wall)
        self.person("decision.signed", {"proposal": proposed, "choice": 0}, wall + 60_000)
        return proposed

    def deliver(self, kind: str, ref: Any, wall: int, anchors: list[Any], **data: Any) -> str:
        repo = data.pop("repo", API)
        source = "github" if kind.startswith("pr_") else "git"
        return self.system(
            "delivery.observed",
            {"kind": kind, "repo": repo, "ref": ref, "anchors": anchors, **data},
            wall,
            source,
        )

    def review(
        self,
        pr_number: int,
        reviewer: str,
        state: str,
        sha: str,
        wall: int,
        repo: str = API,
        number: int = 1,
    ) -> str:
        return self.system(
            "evidence.recorded",
            {
                "kind": "review",
                "result": state,
                "reviewer": reviewer,
                "repo": repo,
                "ref": f"{pr_number}/{number}",
                "refs": [pr(pr_number, repo), commit(sha, repo)],
            },
            wall,
            "github",
        )

    def change(
        self,
        number: int,
        shas: list[str],
        wall: int,
        *,
        session: str | None = None,
        repo: str = API,
        ci: str | None = None,
        review: tuple[str, str] | None = None,
        merged_at: bool = True,
    ) -> None:
        """Commits (with the trailer when a session is given), the PR opened, reviewed
        and merged ten minutes later on the forge (observed five minutes after that),
        and CI on the merge commit."""
        for n, sha in enumerate(shas):
            if session is not None:
                self.deliver(
                    "commit",
                    sha,
                    wall - (40 - n) * 60_000,
                    [commit(sha, repo)],
                    repo=repo,
                    session=session,
                )
        anchors = [pr(number, repo), *(commit(s, repo) for s in shas)]
        self.deliver("pr_opened", number, wall - 30 * 60_000, anchors, repo=repo)
        if review is not None:
            self.review(number, review[0], review[1], shas[-1], wall - 20 * 60_000, repo)
        merge = f"m{number}"
        extra: dict[str, Any] = {"merge_commit": merge}
        if merged_at:
            extra["merged_at"] = format_utc(wall - 5 * 60_000)
        files: list[dict[str, Any]] = []
        if (repo, merge) in MERGE_FILES:
            extra["changed_files"], paths = MERGE_FILES[(repo, merge)]
            files = [{"kind": "file", "repo": repo, "path": p, "commit": merge} for p in paths]
        self.deliver(
            "pr_merged", number, wall, [*anchors, commit(merge, repo), *files], repo=repo, **extra
        )
        if ci is not None:
            self.system(
                "evidence.recorded",
                {
                    "kind": "ci",
                    "result": ci,
                    "repo": repo,
                    "ref": f"9{number}/1",
                    "workflow": "CI",
                    "refs": [
                        {"kind": "ci", "provider": "github-actions", "run": int(f"9{number}")},
                        commit(merge, repo),
                    ],
                },
                wall + 60_000,
                "github-actions",
            )


@pytest.fixture(scope="module")
def fixture() -> Fixture:
    return Fixture()


@pytest.fixture(scope="module")
def doc(fixture: Fixture) -> dict[str, Any]:
    return changes(fixture.log.events, window=WINDOW)


def dumps(doc: dict[str, Any]) -> str:
    return json.dumps(doc, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def test_utc_times_are_parsed_and_formatted_by_arithmetic() -> None:
    assert parse_utc("2026-10-26T10:04:00Z") == 1793009040000
    assert format_utc(1793009040000) == "2026-10-26T10:04:00Z"
    assert iso_day(days_from_civil(2024, 2, 29)) == "2024-02-29"
    assert parse_utc("2026-02-29T00:00:00Z") is None
    assert parse_utc("2026-10-26T24:00:00Z") is None
    assert parse_utc("2026-10-26 10:04:00Z") is None
    assert parse_utc(20261026) is None
    epoch = date(1970, 1, 1)
    for day in range(days_from_civil(1, 1, 1), days_from_civil(9999, 12, 31), 997):
        assert iso_day(day) == (epoch + timedelta(days=day)).isoformat()
        assert parse_utc(f"{iso_day(day)}T00:00:00Z") == day * DAY_MS


def test_the_report_is_byte_stable_for_the_fixture_log(
    fixture: Fixture, doc: dict[str, Any]
) -> None:
    shuffled = list(fixture.log.events)
    random.Random(7).shuffle(shuffled)
    again = changes(shuffled, window=WINDOW)
    assert dumps(again) == dumps(doc)
    if not GOLDEN.exists():  # pragma: no cover - regenerate by deleting the file
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(dumps(doc), encoding="utf-8")
    assert dumps(doc) == GOLDEN.read_text(encoding="utf-8")


def test_the_report_validates_against_its_schema(doc: dict[str, Any]) -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.Draft202012Validator(schema).validate(doc)
    empty = changes([], window=WINDOW)
    jsonschema.Draft202012Validator(schema).validate(empty)
    assert empty["changes"] == [] and empty["log"]["at"] is None


def test_ten_changes_merged_in_the_window_by_merge_time(doc: dict[str, Any]) -> None:
    merged = [(c["pr"]["repo"], c["pr"]["number"]) for c in doc["changes"]]
    assert merged == [
        (API, 101),
        (API, 102),
        (API, 103),
        (WEB, 7),
        (API, 104),
        (API, 105),
        (API, 106),
        (API, 107),
        (WEB, 8),
        (API, 108),
    ]
    first = doc["changes"][0]["pr"]
    assert first["merged_at"] == format_utc(local(1, 9) - 5 * 60_000)
    assert (first["merged_at_source"], first["day"]) == ("forge", iso_day(D0 + 1))
    untracked = doc["changes"][5]
    assert untracked["pr"]["merged_at_source"] == "observed"
    assert untracked["pr"]["merged_at"] == format_utc(local(1, 14))
    assert untracked["tasks"] == [] and untracked["sessions"] == []
    assert untracked["approvals"] == [] and untracked["files"] is None


def test_commits_files_sessions_and_tools(fixture: Fixture, doc: dict[str, Any]) -> None:
    first = doc["changes"][0]
    assert [(c["sha"], c["merge"], c["sessions"]) for c in first["commits"]] == [
        ("c101a", False, [fixture.s1]),
        ("c101b", False, [fixture.s1]),
        ("m101", True, []),
    ]
    assert first["files"] == ["app/charges.py", "tests/test_charges.py"]
    assert first["tools"] == ["claude-code"] and first["people"] == ["p_luis"]
    (session,) = first["sessions"]
    assert (session["session"], session["via"]) == (fixture.s1, ["commit", "task"])
    assert (session["state"], session["ended"]) == ("ended", format_utc(local(3, 9)))
    person_change = doc["changes"][3]
    assert person_change["tools"] == []
    assert person_change["sessions"][0]["actor"] == {"kind": "person", "person": "p_ana"}
    assert (first["files_state"], first["changed_files"]) == ("recorded", 2)
    truncated = doc["changes"][4]
    assert (truncated["files_state"], truncated["changed_files"]) == ("truncated", 3)
    assert truncated["files"] == ["app/charges.py", "docs/charges.md"]
    # #108 was ingested without its merge commit's files: nothing is read elsewhere
    not_recorded = doc["changes"][9]
    assert (not_recorded["files"], not_recorded["files_state"]) == (None, "not_recorded")
    assert not_recorded["changed_files"] is None


def test_tasks_initiatives_and_proposals(fixture: Fixture, doc: dict[str, Any]) -> None:
    (task,) = doc["changes"][2]["tasks"]
    assert (task["task"], task["title"], task["created_by"]) == (
        fixture.t2,
        "Refund flow",
        "p_luis",
    )
    assert task["initiative"]["title"] == "Payments"
    assert task["proposed_by"] == {"kind": "agent", "person": "p_ana", "tool": "codex"}
    assert doc["changes"][0]["tasks"][0]["implements"] == [fixture.d3]


def test_evidence_on_commits_on_the_pr_and_on_the_task(
    fixture: Fixture, doc: dict[str, Any]
) -> None:
    first = doc["changes"][0]
    assert [(e["kind"], e["result"]) for e in first["evidence"]] == [
        ("review", "approved"),
        ("ci", "success"),
        ("tests", "passed"),
    ]
    assert first["evidence"][0]["reviewer"] == "ana-gh"
    assert first["evidence"][1]["commits"] == ["m101"]
    refund = doc["changes"][2]
    assert [(e["kind"], e["result"]) for e in refund["evidence"]] == [
        ("review", "commented"),
        ("ci", "failure"),
        ("ci", "success"),
        ("analysis", "warning"),
    ]
    assert refund["evidence"][3]["counts"]["warning"] == 2
    # the tests recorded on T1 are listed once per change of T1, not on other tasks' changes
    assert sum(e["kind"] == "tests" for c in doc["changes"] for e in c["evidence"]) == 2


def test_gates_and_their_results(fixture: Fixture, doc: dict[str, Any]) -> None:
    (merge_gate,) = doc["changes"][1]["gates"]
    assert (merge_gate["gate"], merge_gate["point"], merge_gate["result"]) == (
        fixture.gate,
        "merge",
        "passed",
    )
    assert merge_gate["target"] == f"pr:{API}#102" and merge_gate["evaluator"] == "k_ci"
    (close_gate,) = doc["changes"][9]["gates"]
    assert (close_gate["target"], close_gate["result"]) == (fixture.t4, "failed")
    assert doc["changes"][4]["gates"] == [close_gate]  # #104 is T4's too


def test_decisions_in_force_when_each_change_merged(fixture: Fixture, doc: dict[str, Any]) -> None:
    by_pr = {(c["pr"]["repo"], c["pr"]["number"]): c for c in doc["changes"]}

    def decided(repo: str, number: int) -> list[tuple[str, list[str]]]:
        return [(d["decision"], d["why"]) for d in by_pr[(repo, number)]["decisions"]]

    assert decided(API, 101) == [(fixture.d1, ["anchor"]), (fixture.d3, ["implements"])]
    assert decided(API, 102) == [(fixture.d2, ["gate"]), (fixture.d3, ["implements"])]
    assert decided(API, 104) == [(fixture.d1, ["anchor"])]
    # D5 was superseded by D6, signed before #106 merged
    assert decided(API, 106) == [(fixture.d6, ["anchor"])]
    # D4 is anchored to the whole repository but was signed after #107 merged
    assert decided(API, 107) == [(fixture.d6, ["anchor"])]
    # #108 touched app/charges.py, but its merge recorded no files: only D4 matches
    assert decided(API, 108) == [(fixture.d4, ["anchor"])]
    d1 = by_pr[(API, 101)]["decisions"][0]
    assert (d1["alternative"], d1["signed_by"], d1["state"]) == ("Yes", ["p_luis"], "signed")


def test_approvals_reviews_task_creation_and_signatures(
    fixture: Fixture, doc: dict[str, Any]
) -> None:
    first = doc["changes"][0]["approvals"]
    assert {a["how"] for a in first} == {"review", "task.created", "decision.signed"}
    assert {a.get("reviewer") for a in first if a["how"] == "review"} == {"ana-gh"}
    web = doc["changes"][3]["approvals"]
    assert [a.get("reviewer") for a in web if a["how"] == "review"] == ["lu-gh"]
    assert doc["changes"][2]["approvals"] == [
        {"how": "task.created", "person": "p_luis", "task": fixture.t2}
    ]


def test_summary_answers_the_questionnaire(doc: dict[str, Any]) -> None:
    facts = doc["summary"]["facts"]
    assert facts["changes"] == 10
    assert facts["with_task"] == 9 and facts["without_approval"] == 1
    assert facts["agent_tools"] == {"claude-code": 4, "codex": 1, "copilot": 2}
    assert facts["with_forge_approval"] == 2
    assert facts["with_ci_success"] == 6 and facts["with_ci_failure_only"] == 1
    assert (facts["gates_passed"], facts["gates_failed"], facts["without_gate"]) == (1, 2, 7)
    assert facts["approvers"] == ["forge:ana-gh", "forge:lu-gh", "p_luis"]
    assert facts["merge_time_from_forge"] == 9
    assert facts["with_files_recorded"] == 8
    assert [a["item"] for a in doc["summary"]["answers"]] == [
        "review",
        "ai_control",
        "approval",
        "evidence",
    ]


def test_repos_filter_and_an_empty_window(fixture: Fixture) -> None:
    web = changes(fixture.log.events, window=WINDOW, repos=[WEB])
    assert [c["pr"]["number"] for c in web["changes"]] == [7, 8]
    assert web["repos"] == [WEB]
    before = changes(fixture.log.events, window=Window(D0, D0, OFFSET))
    assert [c["pr"]["number"] for c in before["changes"]] == [100]
    # states are those of the whole log: T1 waits for its close gate
    assert before["changes"][0]["tasks"][0]["state"] == "in_review"
