"""Decision graph: decisions as nodes, their links, and their points among the merges.

Read-only and deterministic: the result depends only on the State that `project`
computed and the valid events in canonical order (for their clocks and for when a
merge was observed). Nothing here reads a clock or decides an entity's state
(CLAUDE.md, invariants 1 and 3); decision, task and PR states are the State's, and
nothing is written. The rules (decision record 0195):

- every decision in the State is a node, in the canonical order of its
  `decision.proposed`; `proposed_at`, `decided_at` (the `decision.signed` or
  `decision.rejected` that settled it) and `superseded_at` are clocks of the log;
  `choice` and `recommended` are zero-based indexes, `chosen` and `alternatives`
  texts (an alternative given as an object by its `title`);
- the timeline is every PR merged in the State, by merge time: the `merged_at` of
  its first valid `pr_merged` when it has one, else that event's clock; ties go
  by canonical order;
- a decision's merges are the merges with a `merge_commit` of the PRs that count
  for its implementing tasks not cancelled, in timeline order;
- a signed (or since superseded) decision's point is its last merge; without any,
  the latest merge in timeline order observed before its last `decision.signed` in
  canonical order. Other decisions have no point;
- a node shows the State's `returns_to` (null on a decision that is no return) and
  `reverted_by` (decision record 0196);
- edges: `supersedes` (by -> original) for each `decision.superseded`,
  `shares_task` for two decisions one task implements (ids sorted), `returns_to`
  (return -> the decision it returns to) and `reverts` (return -> each decision
  whose `reverted_by` names it). The kinds are an open set;
- `tasks` gives the title, state and initiative of every task a decision or a
  timeline entry names, in canonical order;
- `after` lists the timeline entries strictly after a decision's point, newest
  first, those without a `merge_commit` apart as unrevertable.

Areas and lineage come from the decisions' file anchors (decision 22aa7fc0,
decision record 0198); nothing here reads a file, only the paths the log names:

- a node's `files` are the `path`s of its `decision.proposed`'s `file` anchors, in
  anchor order, each once;
- a common file is one anchored by more than a third of the decisions that anchor
  any file;
- a node's `area` is the top-level directory holding most of its counted files
  (`"(root)"` for a file at the repository root; a tie goes to the directory of
  the first counted file). Its counted files are all its files when every one is
  common; otherwise its files that are not common, of which Markdown files
  (`*.md`) count only when it anchors no other non-common file. (On tm_example
  most decisions anchor a spec in docs/specs/ beside the code it is about; letting
  Markdown count put 59 of 96 decisions in `docs`.) Without a file anchor its area
  is `"other"`. `areas` gives each area and its number of decisions, ordered by
  its first decision;
- edges `builds_on` (later -> earlier, with the `files` they share): for each of
  its files that is not common, a decision builds on the latest decision proposed
  before it in canonical order that anchors that file and was signed (superseded
  since or not); the edges to one decision merge, their files in anchor order;
- a node is `in_force` when its state is `signed` (so not superseded) and no
  return reverted it; `present` lists those in canonical order, and a node is
  `on_path` when it is in force or an ancestor of one through `supersedes` and
  `builds_on`, the path to the present;
- `led_to` lists a decision's ancestors through `supersedes` and `builds_on`,
  nearest first (by the number of edges, then the latest proposal first), each
  with the edges that reach it from the decision or its other ancestors, the
  nearest first.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from agatha_core.projection import chosen_alternative
from agatha_core.utc import parse_utc

# Settled with a signature: a decision in force, or one in force until superseded.
SIGNED_STATES = ("signed", "superseded")
POINT_FIELDS = ("repo", "number", "merge_commit", "merged_at")
# Why a decision has no point, or why a merge cannot be reverted.
NOT_SIGNED = "not_signed"
NO_MERGE_BEFORE = "no_merge_before"
NO_MERGE_COMMIT = "no_merge_commit"
# Areas and lineage (decision record 0198).
ROOT_AREA = "(root)"
NO_AREA = "other"
LINEAGE_KINDS = ("supersedes", "builds_on")


class UnknownDecision(LookupError):
    """No decision with this id in the graph."""


class NoPoint(ValueError):
    """The decision has no point to return to; `reason` says why."""

    def __init__(self, decision: str, state: str, reason: str) -> None:
        self.decision = decision
        self.state = state
        self.reason = reason
        if reason == NOT_SIGNED:
            message = f"decision {decision} is {state}: only a signed decision has a point"
        else:
            message = f"no merge was observed before decision {decision} was signed"
        super().__init__(message)


def alternative_text(alternative: Any) -> str:
    """An alternative as text: itself when a string, else its `title` (or `id`)."""
    if isinstance(alternative, str):
        return alternative
    if isinstance(alternative, Mapping):
        for field in ("title", "id"):
            if isinstance(alternative.get(field), str):
                return str(alternative[field])
    return json.dumps(alternative, sort_keys=True, ensure_ascii=False)


def alternative_index(alternatives: Sequence[Any], value: Any) -> int | None:
    """The zero-based index of the alternative `value` names (an index, an alternative
    given as a string, or an alternative's `id`, as `chosen_alternative` reads a
    choice); None when it names none."""
    if value is None or chosen_alternative(alternatives, value) is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    for n, alternative in enumerate(alternatives):
        if alternative == value or (
            isinstance(alternative, Mapping) and alternative.get("id") == value
        ):
            return n
    return None


def anchored_files(data: Mapping[str, Any]) -> list[str]:
    """The `path`s of the `file` anchors of an event's `data`, in anchor order, each once."""
    paths = (
        anchor["path"]
        for anchor in data.get("anchors", ())
        if isinstance(anchor, Mapping)
        and anchor.get("kind") == "file"
        and isinstance(anchor.get("path"), str)
    )
    return list(dict.fromkeys(paths))


def top_level(path: str) -> str:
    """The top-level directory of a repository path; `"(root)"` for a file at the root."""
    head, slash, _ = path.partition("/")
    return head if slash else ROOT_AREA


def is_markdown(path: str) -> bool:
    return path.lower().endswith(".md")


def area_of(files: Sequence[str], common: Collection[str]) -> str:
    """The area of a decision anchoring `files`, `common` being the common files."""
    if not files:
        return NO_AREA
    counted = [f for f in files if f not in common]
    if counted:
        counted = [f for f in counted if not is_markdown(f)] or counted
    else:
        counted = list(files)
    tally = Counter(top_level(f) for f in counted)
    most = max(tally.values())
    return next(top_level(f) for f in counted if tally[top_level(f)] == most)


def common_files(files: Iterable[Sequence[str]]) -> set[str]:
    """The files anchored by more than a third of the decisions anchoring any file."""
    anchoring = [fs for fs in files if fs]
    uses = Counter(f for fs in anchoring for f in fs)
    return {f for f, n in uses.items() if 3 * n > len(anchoring)}


def compute(doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """The decision graph of the State `doc`; `events` are the log's valid events in
    canonical order."""
    rejected = {entry["event"] for entry in doc["invalid_by_authority"]}
    log = [e for e in events if e["id"] not in rejected]
    pos = {e["id"]: n for n, e in enumerate(log)}
    clock = {e["id"]: int(e["clock"]["ms"]) for e in log}
    type_of = {e["id"]: str(e["type"]) for e in log}
    tasks: Mapping[str, Mapping[str, Any]] = doc["tasks"]
    decisions: Mapping[str, Mapping[str, Any]] = doc["decisions"]

    # The first valid observation of each merge: when it merged, and where it was seen.
    observed: dict[tuple[str, int], Mapping[str, Any]] = {}
    for event in log:
        data = event["data"]
        if event["type"] == "delivery.observed" and data.get("kind") == "pr_merged":
            observed.setdefault((data["repo"], data["ref"]), event)

    def canonical(ids: Iterable[str]) -> list[str]:
        return sorted(dict.fromkeys(i for i in ids if i in pos), key=pos.__getitem__)

    seen_at: dict[tuple[str, int], int] = {}
    entries: list[tuple[tuple[int, int], dict[str, Any]]] = []
    for pr in doc["prs"].values():
        key = (pr["repo"], pr["number"])
        first = observed.get(key)
        if pr["state"] != "merged" or first is None:
            continue
        forge = parse_utc(first["data"].get("merged_at"))
        merged_at = clock[first["id"]] if forge is None else forge
        pr_tasks = canonical(t for t in pr["tasks"] if t in tasks)
        implemented = canonical(d for t in pr_tasks for d in tasks[t]["implements"])
        seen_at[key] = pos[first["id"]]
        entry = {
            "repo": pr["repo"],
            "number": pr["number"],
            "merge_commit": pr.get("merge_commit"),
            "merged_at": merged_at,
            "tasks": pr_tasks,
            "decisions": [d for d in implemented if d in decisions],
        }
        entries.append(((merged_at, seen_at[key]), entry))
    timeline = [entry for _, entry in sorted(entries, key=lambda item: item[0])]
    rank = {(e["repo"], e["number"]): n for n, e in enumerate(timeline)}

    def point_of(entry: Mapping[str, Any]) -> dict[str, Any]:
        return {f: entry[f] for f in POINT_FIELDS}

    proposals = {e["id"]: e["data"] for e in log if e["type"] == "decision.proposed"}
    files_of = {d: anchored_files(proposals.get(d, {})) for d in canonical(decisions)}
    common = common_files(files_of.values())

    nodes = []
    for decision_id in canonical(decisions):
        decision = decisions[decision_id]
        state = decision["state"]
        history = [t for t in decision["history"] if t in pos]
        settled = [t for t in history if type_of[t] in ("decision.signed", "decision.rejected")]
        signatures = [t for t in history if type_of[t] == "decision.signed"]
        supersessions = [t for t in history if type_of[t] == "decision.superseded"]
        alternatives = list(decision["alternatives"])
        choice = alternative_index(alternatives, decision.get("choice"))
        implemented_by = list(decision.get("implemented_by", ()))
        counted = [t for t in implemented_by if tasks[t]["state"] != "cancelled"]
        merged = {
            (pr["repo"], pr["number"])
            for t in counted
            for pr in tasks[t]["prs"]
            if pr["state"] == "merged" and pr.get("merge_commit") is not None
        }
        merges = [point_of(timeline[n]) for n in sorted(rank[k] for k in merged if k in rank)]
        point = None
        if state in SIGNED_STATES and merges:
            point = merges[-1]
        elif state in SIGNED_STATES and signatures:
            signed_at = pos[signatures[-1]]
            before = [e for e in timeline if seen_at[(e["repo"], e["number"])] < signed_at]
            point = point_of(before[-1]) if before else None
        nodes.append(
            {
                "id": decision_id,
                "subject": decision["subject"],
                "state": state,
                "scope": decision["scope"],
                "proposed_by": decision["proposed_by"],
                "proposed_at": clock[decision_id],
                "decided_at": clock[settled[-1]] if settled else None,
                "superseded_at": clock[supersessions[-1]] if state == "superseded" else None,
                "alternatives": [alternative_text(a) for a in alternatives],
                "recommended": alternative_index(alternatives, decision["recommended"]),
                "choice": choice,
                "chosen": None if choice is None else alternative_text(alternatives[choice]),
                "initiatives": list(dict.fromkeys(tasks[t]["initiative"] for t in implemented_by)),
                "implemented_by": implemented_by,
                "implementation": decision.get("implementation"),
                "merges": merges,
                "point": point,
                "returns_to": decision.get("returns_to"),
                "reverted_by": list(decision.get("reverted_by", ())),
                "files": files_of[decision_id],
                "area": area_of(files_of[decision_id], common),
                "in_force": state == "signed" and not decision.get("reverted_by"),
            }
        )

    edges: list[dict[str, Any]] = []
    for event in log:
        if event["type"] != "decision.superseded":
            continue
        by, original = event["data"]["by"], event["data"]["original"]
        edge = {"from": by, "to": original, "kind": "supersedes"}
        if by in decisions and original in decisions and edge not in edges:
            edges.append(edge)
    edges.extend(builds_on(nodes, common, pos))
    pairs = {
        (a, b)
        for task in tasks.values()
        for a in task["implements"]
        for b in task["implements"]
        if a < b and a in decisions and b in decisions
    }
    edges.extend({"from": a, "to": b, "kind": "shares_task"} for a, b in sorted(pairs))
    edges.extend(
        {"from": node["id"], "to": node["returns_to"], "kind": "returns_to"}
        for node in nodes
        if node["returns_to"] in decisions
    )
    edges.extend(
        {"from": back, "to": node["id"], "kind": "reverts"}
        for back in canonical(r for node in nodes for r in node["reverted_by"])
        for node in nodes
        if back in node["reverted_by"]
    )

    present = [node["id"] for node in nodes if node["in_force"]]
    on_path = lineage_distances(edges, present)
    for node in nodes:
        node["on_path"] = node["id"] in on_path
    areas = Counter(node["area"] for node in nodes)

    named = canonical(
        [t for node in nodes for t in node["implemented_by"]]
        + [t for entry in timeline for t in entry["tasks"]]
    )
    return {
        "at": doc.get("at"),
        "decisions": nodes,
        "edges": edges,
        "areas": [{"id": area, "decisions": n} for area, n in areas.items()],
        "present": present,
        "timeline": timeline,
        "initiatives": {
            initiative_id: {"title": initiative["title"], "state": initiative["state"]}
            for initiative_id, initiative in doc["initiatives"].items()
        },
        "tasks": {
            t: {
                "title": tasks[t]["title"],
                "state": tasks[t]["state"],
                "initiative": tasks[t]["initiative"],
            }
            for t in named
        },
    }


def builds_on(
    nodes: Sequence[Mapping[str, Any]], common: Collection[str], pos: Mapping[str, int]
) -> list[dict[str, Any]]:
    """The `builds_on` edges of `nodes` (in canonical order): for each file of a node
    that is not common, to the latest earlier node signed that anchors it; the edges
    of a node to one target merged, the targets in canonical order."""
    latest: dict[str, str] = {}  # file -> the latest signed decision anchoring it so far
    edges: list[dict[str, Any]] = []
    for node in nodes:
        shared: dict[str, list[str]] = {}
        for f in node["files"]:
            if f not in common and f in latest:
                shared.setdefault(latest[f], []).append(f)
        edges.extend(
            {"from": node["id"], "to": target, "kind": "builds_on", "files": shared[target]}
            for target in sorted(shared, key=pos.__getitem__)
        )
        if node["state"] in SIGNED_STATES:
            latest.update(dict.fromkeys(node["files"], node["id"]))
    return edges


def lineage_distances(edges: Iterable[Mapping[str, Any]], start: Iterable[str]) -> dict[str, int]:
    """Each decision reached from `start` through `supersedes` and `builds_on` edges,
    with its number of edges (0 for `start`)."""
    parents: dict[str, list[str]] = {}
    for edge in edges:
        if edge["kind"] in LINEAGE_KINDS:
            parents.setdefault(edge["from"], []).append(edge["to"])
    distance = dict.fromkeys(start, 0)
    frontier = list(distance)
    level = 0
    while frontier:
        level += 1
        frontier = list(
            dict.fromkeys(p for d in frontier for p in parents.get(d, ()) if p not in distance)
        )
        distance.update(dict.fromkeys(frontier, level))
    return distance


def led_to(graph: Mapping[str, Any], decision_id: str) -> dict[str, Any]:
    """The decisions that led to `decision_id` in `graph` (from `compute`): its
    ancestors through `supersedes` and `builds_on`, nearest first, then the latest
    proposal first; each with the edges (`via`) that reach it from the decision or its
    other ancestors, the nearest first. Raises UnknownDecision."""
    nodes = {d["id"]: d for d in graph["decisions"]}
    if decision_id not in nodes:
        raise UnknownDecision(decision_id)
    rank = {d: n for n, d in enumerate(nodes)}
    lineage = [e for e in graph["edges"] if e["kind"] in LINEAGE_KINDS]
    distance = lineage_distances(lineage, [decision_id])
    found = sorted((d for d, n in distance.items() if n > 0), key=lambda d: (distance[d], -rank[d]))
    shown = []
    for d in found:
        reaching = sorted(
            (n for n, e in enumerate(lineage) if e["to"] == d and e["from"] in distance),
            key=lambda n: (distance[lineage[n]["from"]], n),
        )
        via = [
            {
                "from": lineage[n]["from"],
                "kind": lineage[n]["kind"],
                "files": list(lineage[n].get("files", ())),
            }
            for n in reaching
        ]
        shown.append({"id": d, "subject": nodes[d]["subject"], "via": via})
    return {"decision": decision_id, "led_to": shown}


def after(graph: Mapping[str, Any], decision_id: str) -> dict[str, Any]:
    """The merges strictly after the point of `decision_id` in `graph` (from `compute`),
    newest first: those with a `merge_commit` under `merges`, the others under
    `unrevertable` with a reason. Raises UnknownDecision, or NoPoint."""
    node = next((d for d in graph["decisions"] if d["id"] == decision_id), None)
    if node is None:
        raise UnknownDecision(decision_id)
    point = node["point"]
    if point is None:
        reason = NO_MERGE_BEFORE if node["state"] in SIGNED_STATES else NOT_SIGNED
        raise NoPoint(decision_id, node["state"], reason)
    timeline = graph["timeline"]
    at = next(
        n
        for n, entry in enumerate(timeline)
        if (entry["repo"], entry["number"]) == (point["repo"], point["number"])
    )
    later = list(reversed(timeline[at + 1 :]))
    return {
        "decision": decision_id,
        "point": point,
        "merges": [e for e in later if e["merge_commit"] is not None],
        "unrevertable": [
            {**e, "reason": NO_MERGE_COMMIT} for e in later if e["merge_commit"] is None
        ],
    }
