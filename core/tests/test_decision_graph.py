"""The decision graph: decisions as nodes, their links, and their points among the merges."""

import json
from pathlib import Path
from typing import Any

import pytest
from agatha_core.decision_graph import NoPoint, UnknownDecision, after, compute, led_to
from agatha_core.projection import project
from agatha_core.utc import format_utc
from test_metrics import API, Week, commit, local
from testkit import log_builder


class Graph(Week):
    """The metrics week (PR 1 merged with no task, PR 2 merged for task A, decision
    "Pick" signed after it with no task, PR 3 open for B), plus:

    - day 2: decisions Store (alternatives as objects) and Cache; task C implements
      both, task E implements Store; Store signed; E's PR 4 merged after E was
      cancelled; Rejected proposed and rejected;
    - day 3: C's PR 6 merged and observed at 20:00; Late signed at 22:00, no task;
    - day 4: C's PR 5 observed, merged on the forge at 18:00 on day 3 (`merged_at`);
      C's PR 7 opened and closed without a merge;
    - day 5: PR 8 merged without a `merge_commit`, no task;
    - day 6: Store v2 supersedes Store and is signed;
    - day 7: task G implements Store v2, its PR 9 merges.

    Merge order: 1, 2, 4, 5, 6, 8, 9.
    """

    def __init__(self) -> None:
        super().__init__()
        init = self.log.events[[e["type"] for e in self.log.events].index("initiative.created")]
        self.i = str(init["id"])
        self.store = self.decide(
            "Store", local(2, 9), [{"title": "SQLite"}, {"id": "pg", "title": "Postgres"}], "pg"
        )
        self.cache = self.decide("Cache", local(2, 9.1), ["LRU", "None"], 0)
        self.c = self.task("C", local(2, 10), sorted([self.store, self.cache]))
        self.e = self.task("E", local(2, 10.5), [self.store])
        self.person("decision.signed", local(2, 11), {"proposal": self.store, "choice": "pg"})
        self.deliver("pr_opened", 4, local(2, 12), task=self.e)
        self.person("task.cancelled", local(2, 13), {"task": self.e})
        self.deliver("pr_merged", 4, local(2, 15), task=self.e, merge_commit="m4")
        self.rejected = self.decide("Rejected", local(2, 16), ["a", "b"], 1)
        self.person("decision.rejected", local(2, 17), {"proposal": self.rejected})
        self.late = self.decide("Late", local(3, 9), ["yes", "no"], 0)
        self.deliver("pr_merged", 6, local(3, 20), task=self.c, merge_commit="m6")
        self.person("decision.signed", local(3, 22), {"proposal": self.late, "choice": 1})
        self.deliver(
            "pr_merged",
            5,
            local(4, 9),
            task=self.c,
            anchors=[commit("c5"), commit("m5")],
            merge_commit="m5",
            merged_at=format_utc(local(3, 18)),
        )
        self.deliver("pr_opened", 7, local(4, 10), task=self.c)
        self.deliver("pr_closed", 7, local(4, 11), task=self.c)
        self.deliver("pr_merged", 8, local(5, 9))
        self.store2 = self.decide("Store v2", local(6, 9), ["Postgres 18", "Keep"], 0)
        self.person(
            "decision.superseded", local(6, 10), {"original": self.store, "by": self.store2}
        )
        self.person("decision.signed", local(6, 11), {"proposal": self.store2, "choice": 0})
        self.g = self.task("G", local(7, 9), [self.store2])
        self.deliver("pr_merged", 9, local(7, 10), task=self.g, merge_commit="m9")

    def decide(
        self,
        subject: str,
        wall: int,
        alternatives: list[Any],
        recommended: Any,
        anchors: list[dict[str, Any]] | None = None,
    ) -> str:
        data = {
            "subject": subject,
            "alternatives": alternatives,
            "recommended": recommended,
            "scope": "team",
            "anchors": anchors or [],
        }
        return self.agent("decision.proposed", wall, data)

    def task(self, title: str, wall: int, implements: list[str]) -> str:
        data = {"initiative": self.i, "title": title, "implements": implements}
        return self.person("task.created", wall, data)

    def graph(self) -> dict[str, Any]:
        events = self.log.events
        return compute(project(events).doc, events)


def merge(number: int, merge_commit: str | None, merged_at: int) -> dict[str, Any]:
    return {"repo": API, "number": number, "merge_commit": merge_commit, "merged_at": merged_at}


M1 = merge(1, "m1", local(0, 9.5))
M2 = merge(2, "m2", local(1, 9))
M4 = merge(4, "m4", local(2, 15))
M5 = merge(5, "m5", local(3, 18))  # the forge's time, not the observation's
M6 = merge(6, "m6", local(3, 20))
M8 = merge(8, None, local(5, 9))
M9 = merge(9, "m9", local(7, 10))


@pytest.fixture(scope="module")
def g() -> Graph:
    return Graph()


@pytest.fixture(scope="module")
def graph(g: Graph) -> dict[str, Any]:
    return g.graph()


def nodes(graph: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {d["id"]: d for d in graph["decisions"]}


def test_every_decision_is_a_node_in_the_order_of_its_proposal(
    g: Graph, graph: dict[str, Any]
) -> None:
    assert [d["subject"] for d in graph["decisions"]] == [
        "Pick",
        "Store",
        "Cache",
        "Rejected",
        "Late",
        "Store v2",
    ]
    assert [d["state"] for d in graph["decisions"]] == [
        "signed",
        "superseded",
        "proposed",
        "rejected",
        "signed",
        "signed",
    ]
    assert graph["at"] == project(g.log.events).doc["at"]


def test_a_node_carries_its_dates_choice_and_tasks(g: Graph, graph: dict[str, Any]) -> None:
    store = nodes(graph)[g.store]
    assert store["scope"] == "team"
    assert store["proposed_by"] == {"kind": "agent", "person": "p_luis", "tool": "claude-code"}
    assert (store["proposed_at"], store["decided_at"], store["superseded_at"]) == (
        local(2, 9),
        local(2, 11),
        local(6, 10),
    )
    # alternatives as objects are shown by title; choice and recommended as indexes
    assert store["alternatives"] == ["SQLite", "Postgres"]
    assert (store["recommended"], store["choice"], store["chosen"]) == (1, 1, "Postgres")
    assert store["implemented_by"] == [g.c, g.e]
    assert store["initiatives"] == [g.i]
    assert store["implementation"] == "done"  # C is done; E, cancelled, does not count
    cache = nodes(graph)[g.cache]
    assert (cache["decided_at"], cache["superseded_at"]) == (None, None)
    assert (cache["choice"], cache["chosen"], cache["recommended"]) == (None, None, 0)
    rejected = nodes(graph)[g.rejected]
    assert rejected["decided_at"] == local(2, 17) and rejected["choice"] is None
    pick = nodes(graph)[g.decision]
    assert (pick["implemented_by"], pick["initiatives"], pick["implementation"]) == ([], [], None)
    assert (pick["choice"], pick["chosen"]) == (0, "x")
    assert graph["initiatives"] == {g.i: {"title": "I", "state": "in_progress"}}


def test_tasks_named_by_decisions_or_merges_are_listed(g: Graph, graph: dict[str, Any]) -> None:
    # A (PR 2), C, E (cancelled) and G; B's PR 3 is open, so B is named nowhere
    assert list(graph["tasks"]) == [g.a, g.c, g.e, g.g]
    assert graph["tasks"][g.e] == {"title": "E", "state": "cancelled", "initiative": g.i}
    assert graph["tasks"][g.c]["state"] == "done"


def test_the_timeline_is_every_merge_in_merge_order(g: Graph, graph: dict[str, Any]) -> None:
    timeline = graph["timeline"]
    # PR 3 is open and PR 7 closed without a merge: neither is a merge
    assert [{k: e[k] for k in M1} for e in timeline] == [M1, M2, M4, M5, M6, M8, M9]
    by_number = {e["number"]: e for e in timeline}
    assert (by_number[1]["tasks"], by_number[1]["decisions"]) == ([], [])
    assert by_number[2]["tasks"] == [g.a] and by_number[2]["decisions"] == []
    assert by_number[5]["tasks"] == [g.c]
    assert by_number[5]["decisions"] == [g.store, g.cache]  # in the order of their proposal
    assert (by_number[4]["tasks"], by_number[4]["decisions"]) == ([g.e], [g.store])
    assert (by_number[8]["tasks"], by_number[8]["merge_commit"]) == ([], None)
    assert by_number[9]["decisions"] == [g.store2]


def test_merges_count_for_tasks_not_cancelled_by_merge_time(
    g: Graph, graph: dict[str, Any]
) -> None:
    shown = nodes(graph)
    # PR 6 was observed before PR 5, but PR 5 merged first on the forge; E's PR 4 is
    # out: E is cancelled
    assert shown[g.store]["merges"] == [M5, M6]
    assert shown[g.cache]["merges"] == [M5, M6]
    assert shown[g.store2]["merges"] == [M9]
    assert shown[g.decision]["merges"] == []


def test_a_point_is_the_last_merge_or_the_last_one_before_the_signature(
    g: Graph, graph: dict[str, Any]
) -> None:
    shown = nodes(graph)
    assert shown[g.store]["point"] == M6  # its last merge, though superseded since
    assert shown[g.store2]["point"] == M9
    # no task: the latest merge observed before its signature
    assert shown[g.decision]["point"] == M2
    # Late was signed after PR 6 was observed and before PR 5 was: of the merges
    # observed before it (1, 2, 4, 6), PR 6 is the latest by merge time
    assert shown[g.late]["point"] == M6
    # unsigned or rejected: no point, merges or not
    assert shown[g.cache]["point"] is None
    assert shown[g.rejected]["point"] is None


class Bare(Graph):
    """A team with its roles and keys, and nothing else yet."""

    def __init__(self) -> None:  # no week
        log = log_builder.LogBuilder()
        log.create_team("p_luis")
        log.grant("p_luis", "p_luis", "decider")
        log.register_node_key("p_luis", "k_luis_mac")
        log.register_node_key("p_luis", "k_ci", node="n_ci")
        self.log = log


def test_a_signed_decision_with_no_merge_before_it_has_no_point() -> None:
    b = Bare()
    early = b.decide("Early", local(0, 8), ["a"], 0)
    b.person("decision.signed", local(0, 8.5), {"proposal": early, "choice": 0})
    b.deliver("pr_merged", 1, local(0, 9), merge_commit="m1")  # after the signature
    graph = b.graph()
    assert nodes(graph)[early]["point"] is None
    with pytest.raises(NoPoint) as raised:
        after(graph, early)
    assert raised.value.reason == "no_merge_before"


def test_edges_supersedes_and_shares_task(g: Graph, graph: dict[str, Any]) -> None:
    pair = sorted([g.store, g.cache])
    assert graph["edges"] == [
        {"from": g.store2, "to": g.store, "kind": "supersedes"},
        {"from": pair[0], "to": pair[1], "kind": "shares_task"},
    ]


def test_after_lists_later_merges_newest_first_and_the_unrevertable_apart(
    g: Graph, graph: dict[str, Any]
) -> None:
    shown = after(graph, g.store)
    assert shown["decision"] == g.store and shown["point"] == M6
    assert [{k: e[k] for k in M1} for e in shown["merges"]] == [M9]
    assert shown["merges"][0]["decisions"] == [g.store2]
    assert shown["unrevertable"] == [
        {**merge(8, None, local(5, 9)), "tasks": [], "decisions": [], "reason": "no_merge_commit"}
    ]
    pick = after(graph, g.decision)
    assert [e["number"] for e in pick["merges"]] == [9, 6, 5, 4]
    assert [e["number"] for e in pick["unrevertable"]] == [8]
    # PR 5 merged before Late's point on the forge, though observed after its signature
    late = after(graph, g.late)
    assert [e["number"] for e in late["merges"]] == [9]
    assert after(graph, g.store2) == {
        "decision": g.store2,
        "point": M9,
        "merges": [],
        "unrevertable": [],
    }


def test_after_refuses_a_decision_without_a_point_or_unknown(
    g: Graph, graph: dict[str, Any]
) -> None:
    with pytest.raises(NoPoint) as raised:
        after(graph, g.cache)
    assert raised.value.reason == "not_signed"
    with pytest.raises(NoPoint) as raised:
        after(graph, g.rejected)
    assert raised.value.reason == "not_signed"
    with pytest.raises(UnknownDecision):
        after(graph, "sha256:" + "0" * 64)
    with pytest.raises(UnknownDecision):
        after(graph, g.c)  # a task is not a decision


def test_same_log_same_graph(g: Graph) -> None:
    assert g.graph() == g.graph()


def test_merge_time_ties_go_by_canonical_order() -> None:
    g = Graph()
    other = "github.com/org/aaa"  # sorts before API
    g.deliver(
        "pr_merged",
        1,
        local(8, 9),
        repo=other,
        merge_commit="a1",
        merged_at=format_utc(local(7, 10)),
    )
    timeline = g.graph()["timeline"]
    # merged on the forge at PR 9's time, and observed after it
    assert [(e["repo"], e["number"]) for e in timeline[-2:]] == [(API, 9), (other, 1)]


def test_empty_log() -> None:
    w = Week()
    first = w.log.events[:1]
    graph = compute(project(first).doc, first)
    assert graph == {
        "at": first[0]["id"],
        "decisions": [],
        "edges": [],
        "areas": [],
        "present": [],
        "timeline": [],
        "initiatives": {},
        "tasks": {},
    }


class Map(Graph):
    """Graph, plus what the web's Decisions map draws apart: a second initiative,
    Web, whose task W implements Sidebar (signed, its PR 10 merged in another
    repository) and Theme (still proposed, sharing W with Sidebar), and a proposal
    no task implements, Weekly releases, in the Team lane."""

    def __init__(self) -> None:
        super().__init__()
        web = self.person(
            "initiative.created", local(7, 12), {"title": "Web", "repos": [API], "priority": 2}
        )
        self.sidebar = self.decide("Sidebar", local(7, 13), ["Top bar", "Left sidebar"], 1)
        self.theme = self.decide("Theme", local(7, 13.5), ["Follow the system", "Dark"], 0)
        self.w = self.person(
            "task.created",
            local(7, 14),
            {"initiative": web, "title": "W", "implements": sorted([self.sidebar, self.theme])},
        )
        self.person("decision.signed", local(7, 15), {"proposal": self.sidebar, "choice": 1})
        self.deliver(
            "pr_merged",
            10,
            local(7, 17),
            task=self.w,
            repo="github.com/org/web",
            merge_commit="m10",
        )
        self.weekly = self.decide("Weekly releases", local(8, 9), ["Weekly", "Biweekly"], 0)


# The web's Decisions map draws these files (web/src/fixtures/, as progress.json):
# the graph of the Map log, `after` of each decision with a point, the graph of the
# Returned log below (a return node, its `returns_to` and `reverts` edges), and the
# graph of the Lineage log below (areas, `builds_on` edges, the decisions in force)
# with `led_to` of each of its decisions.
WEB_FIXTURES = Path(__file__).resolve().parents[2] / "web/src/fixtures"


def web_fixtures() -> dict[str, Any]:
    graph = Map().graph()
    afters = {d["id"]: after(graph, d["id"]) for d in graph["decisions"] if d["point"] is not None}
    lineage = Lineage().graph()
    return {
        "decision-graph.json": graph,
        "decision-after.json": afters,
        "decision-graph-return.json": Returned().graph(),
        "decision-graph-lineage.json": lineage,
        "decision-led-to.json": {d["id"]: led_to(lineage, d["id"]) for d in lineage["decisions"]},
    }


def test_the_web_fixtures_are_core_output() -> None:
    for name, expected in web_fixtures().items():
        shown = json.loads((WEB_FIXTURES / name).read_text(encoding="utf-8"))
        assert shown == json.loads(json.dumps(expected)), (
            "regenerate: uv run python core/tests/test_decision_graph.py"
        )


def test_the_map_log_has_what_the_web_draws() -> None:
    graph = web_fixtures()["decision-graph.json"]
    states = sorted(d["state"] for d in graph["decisions"])
    assert states == ["proposed"] * 3 + ["rejected"] + ["signed"] * 4 + ["superseded"]
    assert len(graph["initiatives"]) == 2
    assert sorted(e["kind"] for e in graph["edges"]) == ["shares_task", "shares_task", "supersedes"]


# -- returns to a decision (decision fc58f2d8, decision record 0196) ------------------


class Returned(Graph):
    """The graph's log, then a return to Late (point PR 6): it names PR 9, G's merge
    for Store v2, the only merge after Late's point with a merge commit (PR 8 has none).
    The return is signed, its task R starts, and R's revert PR 10 merges on day 8."""

    def __init__(self) -> None:
        super().__init__()
        anchors = [commit("m9"), {"kind": "pr", "repo": API, "number": 9}]
        data = {
            "subject": "Return to Late",
            "alternatives": ["Revert PR 9"],
            "recommended": 0,
            "scope": "team",
            "anchors": anchors,
            "returns_to": self.late,
        }
        self.back = self.person("decision.proposed", local(8, 9), data)
        self.person("decision.signed", local(8, 9.1), {"proposal": self.back, "choice": 0})
        self.r = self.task("R", local(8, 9.2), [self.back])
        self.started = self.agent(
            "session.started", local(8, 10), {"task": self.r, "trace_level": 2}
        )
        self.deliver("pr_merged", 10, local(8, 11), task=self.r, merge_commit="m10")


@pytest.fixture(scope="module")
def returned() -> Returned:
    return Returned()


def graph_until(g: Graph, event_id: str) -> dict[str, Any]:
    events = g.log.events[: [e["id"] for e in g.log.events].index(event_id) + 1]
    return compute(project(events).doc, events)


def test_a_return_points_to_its_decision_and_reverts_once_its_task_is_done(
    returned: Returned,
) -> None:
    g = returned
    graph = g.graph()
    shown = nodes(graph)
    assert shown[g.back]["returns_to"] == g.late
    assert shown[g.back]["reverted_by"] == []
    assert shown[g.back]["implementation"] == "done"
    assert shown[g.store2]["reverted_by"] == [g.back]
    # Late keeps its own work; Store's merges (PRs 4 to 6) are not named by the return
    assert shown[g.late]["reverted_by"] == [] and shown[g.store]["reverted_by"] == []
    assert all(d["returns_to"] is None for d in graph["decisions"] if d["id"] != g.back)
    assert graph["edges"][-2:] == [
        {"from": g.back, "to": g.late, "kind": "returns_to"},
        {"from": g.back, "to": g.store2, "kind": "reverts"},
    ]
    # the return's revert PR is a merge of its own, after the point of every decision
    assert graph["timeline"][-1]["decisions"] == [g.back]
    assert shown[g.back]["point"] == merge(10, "m10", local(8, 11))


def test_a_return_reverts_nothing_while_its_task_is_not_done(returned: Returned) -> None:
    g = returned
    graph = graph_until(g, g.started)
    shown = nodes(graph)
    assert shown[g.back]["returns_to"] == g.late
    assert shown[g.back]["implementation"] == "in_progress"
    assert shown[g.store2]["reverted_by"] == []
    assert graph["edges"][-1] == {"from": g.back, "to": g.late, "kind": "returns_to"}
    assert [e for e in graph["edges"] if e["kind"] == "reverts"] == []


# -- areas and lineage (decision 22aa7fc0, decision record 0198) ----------------------


def files(*paths: str) -> list[dict[str, Any]]:
    return [{"kind": "file", "repo": API, "path": p, "commit": "c0"} for p in paths]


class Lineage(Bare):
    """Decisions that anchor files, one or two a day, all signed but where said.

    spec/SPEC.md is anchored by 5 of the 12 decisions with file anchors: more than a
    third, so it is a common file. core/store.py is anchored by 4 of 12, exactly a
    third: not common.

    - day 0: Event format (SPEC.md, catalog.json); Store (store.py, projection.py,
      events.py, SPEC.md);
    - day 1: Node API (node/api.py, docs/specs/02-node.md); Projection order
      (projection.py, SPEC.md);
    - day 2: Web inbox (web/Inbox.tsx, node/api.py, node/inbox.py), left proposed;
      Node guide (docs/specs/02-node.md, docs/README.md), Markdown only;
    - day 3: Store v2 (store.py, projection.py, events.py) supersedes Store; Drop the
      cache (store.py), rejected;
    - day 4: Tune the store (store.py, README.md); Workspace layout (pyproject.toml,
      SPEC.md); Spec wording (SPEC.md only);
    - day 5: Board (web/Board.tsx, node/board.py); Weekly releases, no anchor.
    """

    def __init__(self) -> None:
        super().__init__()
        self.fmt = self.signed("Event format", local(0, 9), "spec/SPEC.md", "spec/catalog.json")
        self.store = self.signed(
            "Store",
            local(0, 10),
            "core/store.py",
            "core/projection.py",
            "core/events.py",
            "spec/SPEC.md",
        )
        self.api = self.signed("Node API", local(1, 9), "node/api.py", "docs/specs/02-node.md")
        self.order = self.signed(
            "Projection order", local(1, 10), "core/projection.py", "spec/SPEC.md"
        )
        self.inbox = self.decide(
            "Web inbox",
            local(2, 9),
            ["Yes", "No"],
            0,
            files("web/Inbox.tsx", "node/api.py", "node/inbox.py"),
        )
        self.guide = self.signed(
            "Node guide", local(2, 10), "docs/specs/02-node.md", "docs/README.md"
        )
        self.store2 = self.decide(
            "Store v2",
            local(3, 9),
            ["Yes", "No"],
            0,
            files("core/store.py", "core/projection.py", "core/events.py"),
        )
        self.person(
            "decision.superseded", local(3, 9.5), {"original": self.store, "by": self.store2}
        )
        self.person("decision.signed", local(3, 10), {"proposal": self.store2, "choice": 0})
        self.dropped = self.decide(
            "Drop the cache", local(3, 11), ["Yes", "No"], 0, files("core/store.py")
        )
        self.person("decision.rejected", local(3, 12), {"proposal": self.dropped})
        self.tune = self.signed("Tune the store", local(4, 9), "core/store.py", "README.md")
        self.layout = self.signed(
            "Workspace layout", local(4, 10), "pyproject.toml", "spec/SPEC.md"
        )
        self.wording = self.signed("Spec wording", local(4, 11), "spec/SPEC.md")
        self.board = self.signed("Board", local(5, 9), "web/Board.tsx", "node/board.py")
        self.weekly = self.signed("Weekly releases", local(5, 10))

    def signed(self, subject: str, wall: int, *paths: str) -> str:
        decision = self.decide(subject, wall, ["Yes", "No"], 0, files(*paths))
        self.person("decision.signed", wall + 600_000, {"proposal": decision, "choice": 0})
        return decision


@pytest.fixture(scope="module")
def lineage() -> Lineage:
    return Lineage()


@pytest.fixture(scope="module")
def lineage_graph(lineage: Lineage) -> dict[str, Any]:
    return lineage.graph()


def test_a_node_lists_its_anchored_files_in_anchor_order(
    lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    shown = nodes(lineage_graph)
    assert shown[lineage.store]["files"] == [
        "core/store.py",
        "core/projection.py",
        "core/events.py",
        "spec/SPEC.md",
    ]
    assert shown[lineage.weekly]["files"] == []


def test_a_file_anchored_twice_is_listed_once() -> None:
    b = Bare()
    twice = b.decide("Twice", local(0, 9), ["a"], 0, files("a/x.py", "b/y.py", "a/x.py"))
    assert nodes(b.graph())[twice]["files"] == ["a/x.py", "b/y.py"]


def test_an_area_is_the_top_level_directory_of_most_anchored_files(
    lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    area = {d["id"]: d["area"] for d in lineage_graph["decisions"]}
    # the majority wins over the first anchor: two node files, one web file
    assert area[lineage.inbox] == "node"
    # a tie goes to the first anchor's directory
    assert area[lineage.board] == "web"
    assert area[lineage.store] == "core"
    # files at the repository root count as "(root)"
    assert area[lineage.layout] == "(root)"
    # no file anchor
    assert area[lineage.weekly] == "other"


def test_common_files_do_not_count_toward_the_area_unless_they_are_all_there_is(
    lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    area = {d["id"]: d["area"] for d in lineage_graph["decisions"]}
    # spec/SPEC.md is common: Store is in core (3 core files), Workspace layout in
    # the root though its other file is in spec/
    assert area[lineage.layout] == "(root)"
    assert area[lineage.fmt] == "spec"  # by spec/catalog.json
    assert area[lineage.wording] == "spec"  # spec/SPEC.md is all it anchors


def test_markdown_counts_toward_the_area_only_without_other_non_common_files(
    lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    area = {d["id"]: d["area"] for d in lineage_graph["decisions"]}
    # a node file and a doc: the doc does not count
    assert area[lineage.api] == "node"
    # README.md at the root does not count against core/store.py
    assert area[lineage.tune] == "core"
    # Markdown only: it counts
    assert area[lineage.guide] == "docs"


def test_areas_are_ordered_by_their_first_decision(lineage_graph: dict[str, Any]) -> None:
    assert lineage_graph["areas"] == [
        {"id": "spec", "decisions": 2},
        {"id": "core", "decisions": 5},
        {"id": "node", "decisions": 2},
        {"id": "docs", "decisions": 1},
        {"id": "(root)", "decisions": 1},
        {"id": "web", "decisions": 1},
        {"id": "other", "decisions": 1},
    ]


def builds_on(graph: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in graph["edges"] if e["kind"] == "builds_on"]


def test_builds_on_the_latest_earlier_signed_decision_per_file(
    lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    g = lineage
    assert builds_on(lineage_graph) == [
        {"from": g.order, "to": g.store, "kind": "builds_on", "files": ["core/projection.py"]},
        {"from": g.inbox, "to": g.api, "kind": "builds_on", "files": ["node/api.py"]},
        {"from": g.guide, "to": g.api, "kind": "builds_on", "files": ["docs/specs/02-node.md"]},
        # Store is superseded since, and still what Store v2 built on; two shared files,
        # one edge
        {
            "from": g.store2,
            "to": g.store,
            "kind": "builds_on",
            "files": ["core/store.py", "core/events.py"],
        },
        {"from": g.store2, "to": g.order, "kind": "builds_on", "files": ["core/projection.py"]},
        # a rejected decision builds on what it would have changed
        {"from": g.dropped, "to": g.store2, "kind": "builds_on", "files": ["core/store.py"]},
        # not on the rejected Drop the cache, which is later
        {"from": g.tune, "to": g.store2, "kind": "builds_on", "files": ["core/store.py"]},
    ]


def test_builds_on_draws_a_chain_per_file_not_a_clique(
    lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    g = lineage
    on_store = [
        (e["from"], e["to"]) for e in builds_on(lineage_graph) if "core/store.py" in e["files"]
    ]
    # Store <- Store v2 <- Drop the cache, Tune the store: nothing reaches back to Store
    assert on_store == [(g.store2, g.store), (g.dropped, g.store2), (g.tune, g.store2)]


def test_common_files_carry_no_lineage(lineage: Lineage, lineage_graph: dict[str, Any]) -> None:
    g = lineage
    touched = {e["from"] for e in builds_on(lineage_graph)} | {
        e["to"] for e in builds_on(lineage_graph)
    }
    # Event format, Workspace layout and Spec wording share only spec/SPEC.md
    assert {g.fmt, g.layout, g.wording}.isdisjoint(touched)
    assert all("spec/SPEC.md" not in e["files"] for e in builds_on(lineage_graph))


def test_supersedes_edges_come_before_builds_on(
    lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    assert lineage_graph["edges"][0] == {
        "from": lineage.store2,
        "to": lineage.store,
        "kind": "supersedes",
    }
    assert [e["kind"] for e in lineage_graph["edges"]] == ["supersedes"] + ["builds_on"] * 7


def test_in_force_and_the_present(lineage: Lineage, lineage_graph: dict[str, Any]) -> None:
    g = lineage
    shown = nodes(lineage_graph)
    # superseded, proposed and rejected decisions are not in force
    assert [d for d in shown if not shown[d]["in_force"]] == [g.store, g.inbox, g.dropped]
    assert lineage_graph["present"] == [
        g.fmt,
        g.api,
        g.order,
        g.guide,
        g.store2,
        g.tune,
        g.layout,
        g.wording,
        g.board,
        g.weekly,
    ]


def test_the_path_to_the_present_is_the_present_and_what_led_to_it(
    lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    g = lineage
    shown = nodes(lineage_graph)
    # Store is no longer in force, and Store v2 and Projection order built on it
    assert [d for d in shown if not shown[d]["on_path"]] == [g.inbox, g.dropped]


def test_a_reverted_decision_is_not_in_force_nor_on_the_path(returned: Returned) -> None:
    g = returned
    graph = g.graph()
    shown = nodes(graph)
    assert shown[g.store2]["reverted_by"] == [g.back] and not shown[g.store2]["in_force"]
    assert graph["present"] == [g.decision, g.late, g.back]
    # Store led only to Store v2, reverted: neither is on the path to the present
    assert [d for d in shown if shown[d]["on_path"]] == [g.decision, g.late, g.back]
    # before the return's task is done, Store v2 is in force, and Store leads to it
    before = nodes(graph_until(g, g.started))
    assert before[g.store2]["in_force"] and before[g.store]["on_path"]


def test_in_force_in_the_graph_log(g: Graph, graph: dict[str, Any]) -> None:
    shown = nodes(graph)
    assert graph["present"] == [g.decision, g.late, g.store2]
    assert [d for d in shown if shown[d]["on_path"]] == [g.decision, g.store, g.late, g.store2]
    assert {d["area"] for d in graph["decisions"]} == {"other"}
    assert graph["areas"] == [{"id": "other", "decisions": 6}]


def test_led_to_lists_the_ancestors_nearest_first(
    lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    g = lineage
    shown = led_to(lineage_graph, g.tune)
    assert shown["decision"] == g.tune
    assert [a["id"] for a in shown["led_to"]] == [g.store2, g.order, g.store]
    assert shown["led_to"][0] == {
        "id": g.store2,
        "subject": "Store v2",
        "via": [{"from": g.tune, "kind": "builds_on", "files": ["core/store.py"]}],
    }
    # Store is reached through supersedes and builds_on from Store v2, and through
    # builds_on from Projection order, the nearer first
    assert shown["led_to"][2]["via"] == [
        {"from": g.store2, "kind": "supersedes", "files": []},
        {"from": g.store2, "kind": "builds_on", "files": ["core/store.py", "core/events.py"]},
        {"from": g.order, "kind": "builds_on", "files": ["core/projection.py"]},
    ]


def test_led_to_follows_supersedes_and_builds_on_only(
    returned: Returned, lineage: Lineage, lineage_graph: dict[str, Any]
) -> None:
    graph = returned.graph()
    # a return's returns_to and reverts edges are not lineage
    assert led_to(graph, returned.back)["led_to"] == []
    assert [a["id"] for a in led_to(graph, returned.store2)["led_to"]] == [returned.store]
    # shares_task is no lineage either: Store and Cache share task C
    assert led_to(graph, returned.cache)["led_to"] == []
    assert led_to(lineage_graph, lineage.fmt)["led_to"] == []
    assert [a["id"] for a in led_to(lineage_graph, lineage.inbox)["led_to"]] == [lineage.api]


def test_led_to_an_unknown_decision(lineage_graph: dict[str, Any]) -> None:
    with pytest.raises(UnknownDecision):
        led_to(lineage_graph, "sha256:" + "0" * 64)


def test_same_log_same_lineage(lineage: Lineage) -> None:
    graph = lineage.graph()
    assert graph == lineage.graph() == Lineage().graph()
    assert led_to(graph, lineage.tune) == led_to(Lineage().graph(), lineage.tune)


def test_the_lineage_log_has_what_the_web_draws() -> None:
    graph = web_fixtures()["decision-graph-lineage.json"]
    kinds = sorted({e["kind"] for e in graph["edges"]})
    assert kinds == ["builds_on", "supersedes"]
    assert len(graph["areas"]) == 7
    assert sum(1 for d in graph["decisions"] if d["in_force"]) == len(graph["present"])


if __name__ == "__main__":
    for name, content in web_fixtures().items():
        (WEB_FIXTURES / name).write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
