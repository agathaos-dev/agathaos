"""Rules a gate enforces and the evaluation of its evidence rules, read from a State.

Pure reads of the State computed by `agatha_core.projection` (CLAUDE.md,
invariant 1): the rule versions a gate lists that are in force (`rules_in_force`),
the PRs an evidence rule holds on (`target_prs`) and their evidence
(`target_evidence`), the evaluation of the evidence rules `requires_evidence` and
`threshold` on a target (`evaluate_rule`, `evaluate`),
the gate disputes that no signal names yet (`unsignaled_disputes`), which the
node raises signals for, the close-gate evaluations a node emits by itself
(`close_evaluations_due`, at `close_commit`) and the commits whose CI runs it lists
again for them (`close_rerun_commits`), and, for the web (decisions 0088
and 0089), who may configure a gate (`gate_actions`) and a gate's evaluations in
the log (`gate_evaluations`). `must_not_depend`, `only_via` and `layers` are
evaluated by `agatha-scan eval`; `evaluate` adds the scanner's violations as given.

Deterministic: the result depends only on the State and the arguments. Semantics:
spec/SPEC.md section 8 ("Rules", "Gate evaluations") and appendix A ("Rules");
docs/specs/05-scanner-rules-gates.md. Readings: docs/spec-questions/0018 to 0020,
0031, 0032 and 0042; decisions 0097 to 0099, 0103 (evidence per PR and per
workflow), 0119 (close gates evaluated by the node) and 0120 (cancelled runs).
"""

from __future__ import annotations

import operator
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import Any

from agatha_core.canonical import canonical_json
from agatha_core.catalog import CATALOG
from agatha_core.members import presence_keys
from agatha_core.projection import (
    TEAM,
    dispute_inputs,
    holders,
    outcome,
    replaced,
    shared_scope,
    target_key,
)

CONFIGURE = "gate.configured"
# Evaluated by agatha-scan on the code graph, not here.
SCANNED = ("must_not_depend", "only_via", "layers")
EVIDENCE_RULES = ("requires_evidence", "threshold")
# A result that says nothing about the code: `requires_evidence` does not read it when
# it takes the latest evidence of a workflow (spec question 0032, Agatha decision e7e7714b).
CANCELLED = "cancelled"
# `scanner_version` and `index_hash` of an evaluation that ran no scanner (decision 0085).
NO_INDEX = "none"
DISPUTE_SEVERITY = 2
LEVELS: tuple[str, ...] = tuple(str(level) for level in CATALOG.enums["analysis.level"])
# `new`, a level of `counts`, or `new.<level>`: that level of `new_counts`.
METRICS = ("new", *LEVELS, *(f"new.{level}" for level in LEVELS))
OPS: Mapping[str, Callable[[int, int], bool]] = {
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
    "!=": operator.ne,
    ">=": operator.ge,
    ">": operator.gt,
}


def rules_in_force(doc: Mapping[str, Any], gate_id: str) -> dict[str, dict[str, Any]]:
    """The rules a gate of the State `doc` enforces: version -> rule, sorted by version.

    The gate's `enforces`: the versions it lists whose rule is in force at the end of
    the log, a superseded decision's replaced by the decision that superseded it.
    KeyError for an unknown gate.
    """
    rules = doc["rules"]
    return {version: rules[version]["rule"] for version in doc["gates"][gate_id]["enforces"]}


def target_prs(doc: Mapping[str, Any], target: Any) -> list[dict[str, Any]]:
    """The PRs an evidence rule holds on, as `pr` anchors: the PR target, or a task's PRs
    that count (open or merged, not closed without merging), by repo and number.

    A task without such a PR has none, and its evidence rules fail with `missing`.
    KeyError for an unknown task.
    """
    if isinstance(target, str):
        prs = doc["tasks"][target]["prs"]
    else:
        prs = [target]
    return [{"kind": "pr", "repo": pr["repo"], "number": pr["number"]} for pr in prs]


def pr_evidence(
    doc: Mapping[str, Any], pr: Mapping[str, Any], among: Collection[str] | None = None
) -> list[str]:
    """Evidence ids on the commits of a PR (`{kind: pr, repo, number}`), in canonical
    order; none for a PR the log does not show. With `among`, only those ids: the
    `evidence` an evaluation listed, which its re-run reads (decision 0100)."""
    found = doc["prs"].get(target_key(pr))
    ids = list(found["evidence"]) if found is not None else []
    return ids if among is None else [e for e in ids if e in among]


def target_evidence(
    doc: Mapping[str, Any], target: Any, among: Collection[str] | None = None
) -> list[str]:
    """Evidence ids the evidence rules may read on a gate target, in canonical order.

    A PR's (`{kind: pr, repo, number}`): the evidence on its commits, none for a PR the
    log does not show. A task's: that of its PRs that count; the evidence recorded on
    the task alone is not read (decision 0103). With `among`, only those ids.
    KeyError for an unknown task.
    """
    if not isinstance(target, str):
        return pr_evidence(doc, target, among)
    on_prs = {e for pr in target_prs(doc, target) for e in pr_evidence(doc, pr, among)}
    return [e for e in doc["tasks"][target]["evidence"] if e in on_prs]


def _violation(version: str, rule: Mapping[str, Any], reason: str, **extra: Any) -> dict[str, Any]:
    found: dict[str, Any] = {"rule": version}
    if "kind" in rule:
        found["kind"] = rule["kind"]
    found["reason"] = reason
    found.update(extra)
    found.setdefault("anchors", [])
    return found


def _about(
    doc: Mapping[str, Any],
    version: str,
    rule: Mapping[str, Any],
    reason: str,
    evidence: str,
    **extra: Any,
) -> dict[str, Any]:
    anchors = list(doc["evidence"][evidence]["anchors"])
    return _violation(version, rule, reason, evidence=evidence, **extra, anchors=anchors)


# An evidence rule's violations and the evidence it read: on each PR, the latest of its
# kind for each repo and workflow, or of its source.
Found = tuple[list[dict[str, Any]], list[str]]


def _missing(version: str, rule: Mapping[str, Any], pr: Mapping[str, Any]) -> dict[str, Any]:
    return _violation(version, rule, "missing", anchors=[dict(pr)])


def _requires_evidence(
    doc: Mapping[str, Any],
    version: str,
    rule: Mapping[str, Any],
    target: Any,
    among: Collection[str] | None,
) -> Found:
    kind, result, workflow = (rule.get(f) for f in ("evidence_kind", "result", "workflow"))
    if (
        kind not in CATALOG.enums["evidence.kind"]
        or not isinstance(result, str)
        or ("workflow" in rule and (not isinstance(workflow, str) or workflow == ""))
    ):
        return [_violation(version, rule, "invalid_rule")], []
    prs = target_prs(doc, target)
    if not prs:
        return [_violation(version, rule, "missing")], []
    evidence = doc["evidence"]
    violations: list[dict[str, Any]] = []
    read: list[str] = []
    for pr in prs:
        # The latest of each (repo, workflow) that is not cancelled; evidence without one
        # is a group of its own.
        latest: dict[tuple[Any, Any], str] = {}
        for e in pr_evidence(doc, pr, among):
            found = evidence[e]
            if (
                found["kind"] == kind
                and (workflow is None or found.get("workflow") == workflow)
                and found["result"] != CANCELLED
            ):
                latest[(found.get("repo"), found.get("workflow"))] = e
        if not latest:
            violations.append(_missing(version, rule, pr))
        for e in latest.values():
            read.append(e)
            if evidence[e]["result"] != result:
                found_result = evidence[e]["result"]
                violations.append(_about(doc, version, rule, "result", e, found=found_result))
    return violations, read


def _metric(analysis: Mapping[str, Any], metric: str) -> Any:
    if metric == "new":
        return analysis.get("new")
    if metric.startswith("new."):
        return analysis.get("new_counts", {}).get(metric.removeprefix("new."))
    return analysis.get("counts", {}).get(metric)


def _threshold(
    doc: Mapping[str, Any],
    version: str,
    rule: Mapping[str, Any],
    target: Any,
    among: Collection[str] | None,
) -> Found:
    source, metric, op, value = (rule.get(f) for f in ("source", "metric", "op", "value"))
    if (
        not isinstance(source, str)
        or source == ""
        or metric not in METRICS
        or not isinstance(op, str)
        or op not in OPS
        or not isinstance(value, int)
        or isinstance(value, bool)
    ):
        return [_violation(version, rule, "invalid_rule")], []
    prs = target_prs(doc, target)
    if not prs:
        return [_violation(version, rule, "missing")], []
    evidence = doc["evidence"]
    violations: list[dict[str, Any]] = []
    read: list[str] = []
    for pr in prs:
        found = [
            e
            for e in pr_evidence(doc, pr, among)
            if evidence[e]["kind"] == "analysis" and evidence[e].get("source") == source
        ]
        if not found:
            violations.append(_missing(version, rule, pr))
            continue
        latest = found[-1]
        read.append(latest)
        actual = _metric(evidence[latest], str(metric))
        if actual is None:
            violations.append(_about(doc, version, rule, "missing", latest))
        elif not OPS[op](actual, value):
            violations.append(_about(doc, version, rule, "threshold", latest, found=actual))
    return violations, read


def _evaluate_rule(
    doc: Mapping[str, Any],
    version: str,
    rule: Mapping[str, Any],
    target: Any,
    among: Collection[str] | None,
) -> Found:
    kind = rule.get("kind")
    if kind in SCANNED:
        raise ValueError(f"{kind} rules are evaluated by agatha-scan eval")
    if kind == "requires_evidence":
        violations, read = _requires_evidence(doc, version, rule, target, among)
    elif kind == "threshold":
        violations, read = _threshold(doc, version, rule, target, among)
    elif isinstance(kind, str) and kind not in CATALOG.rules:
        return [_violation(version, rule, "unknown_kind")], []
    else:
        return [_violation(version, rule, "invalid_rule")], []
    # One violation per fact: two PRs of a task may share a commit and its evidence.
    unique = {canonical_json(v): v for v in violations}
    return [unique[k] for k in sorted(unique)], read


def evaluate_rule(
    doc: Mapping[str, Any],
    version: str,
    rule: Mapping[str, Any],
    target: Any,
    among: Collection[str] | None = None,
) -> list[dict[str, Any]]:
    """Violations of one rule (`version` names it) on a target of the State `doc`,
    sorted by canonical form.

    The rule holds on each PR of the target (`target_prs`), read on the evidence on
    the PR's commits, its merge commit and earlier ones included (spec question 0031).
    `requires_evidence`: for each repo and workflow, the latest evidence of
    `evidence_kind` (of `workflow` only, when the rule names one) whose result is not
    `cancelled` has `result` (spec question 0032). `threshold`: the latest `analysis`
    evidence of `source` has `metric` (`new`, a SARIF level of `counts`, or
    `new.<level>` of `new_counts`) and `metric op value` holds. With `among`, only
    that evidence is read. A violation is `{rule, kind, reason, anchors}`, with
    `reason` `missing` (anchored to the PR
    without such evidence; with no anchor for a task without a PR that counts),
    `result`, `threshold`, `unknown_kind` (a kind this version of Agatha does not
    know: it blocks until a node that knows it evaluates the gate) or
    `invalid_rule` (the fields of its kind missing or of the wrong type, in an event
    stored before they were checked on receipt), plus `evidence` and `found` when an
    evidence is at fault; its anchors are that evidence's. ValueError for a rule
    `agatha-scan` evaluates.
    """
    return _evaluate_rule(doc, version, rule, target, among)[0]


def evaluate(
    doc: Mapping[str, Any],
    gate_id: str,
    target: Any,
    scanned: Iterable[Mapping[str, Any]] = (),
    evidence: Iterable[str] | None = None,
) -> dict[str, Any]:
    """The evaluation of a gate of the State `doc` on a target, for `gate.evaluated`.

    `rule_versions`: the versions the gate enforces, sorted. `evidence`: the ids of
    the evidence its evidence rules read, sorted; with `evidence` given (the list of
    the evaluation a re-run repeats), they read only that evidence. `violations`:
    those of its evidence rules and, as given, `scanned` (from `agatha-scan eval`,
    for its other rules), sorted by canonical form. `result`: `passed` without
    violations, `failed` otherwise (spec section 8, "Gate evaluations"; decision
    0100). KeyError for an unknown gate or task.
    """
    rules = rules_in_force(doc, gate_id)
    among = None if evidence is None else set(evidence)
    violations = [dict(v) for v in scanned]
    read: set[str] = set()
    for version, rule in rules.items():
        if rule.get("kind") not in SCANNED:
            found, latest = _evaluate_rule(doc, version, rule, target, among)
            violations += found
            read.update(latest)
    violations.sort(key=canonical_json)
    return {
        "rule_versions": list(rules),
        "evidence": sorted(read),
        "result": "failed" if violations else "passed",
        "violations": violations,
    }


def close_commit(
    doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]], task_id: str
) -> str | None:
    """The commit a close gate's evaluation of a task names: the merge commit of the
    task's PR that counts whose `pr_merged` comes last in `events` (give them
    canonical), so that every node names the same one and a new merge changes it.
    None when no PR of the task has a merge commit. KeyError for an unknown task."""
    merges = {
        (pr["repo"], pr["number"]): pr["merge_commit"]
        for pr in doc["tasks"][task_id]["prs"]
        if "merge_commit" in pr
    }
    invalid = {i["event"] for i in doc["invalid_by_authority"]}
    found = None
    for event in events:
        data = event["data"]
        if (
            event["type"] == "delivery.observed"
            and data.get("kind") == "pr_merged"
            and event["id"] not in invalid
        ):
            found = merges.get((data.get("repo"), data.get("ref")), found)
    return found


def _evaluates(gate: Mapping[str, Any], key: str) -> bool:
    """Whether a node with `key` evaluates a close gate by itself: one not replaced whose
    results its evaluations set. A gate with `evaluators`, or `strict` (which accepts
    none without them), needs `key` among its evaluators (SPEC section 9)."""
    trusted = gate.get("evaluators", ())
    sets_results = key in trusted if gate["strict"] or trusted else True
    return gate["point"] == "close" and not replaced(gate) and sets_results


def close_evaluations_due(
    doc: Mapping[str, Any],
    events: Iterable[Mapping[str, Any]],
    key: str,
    waiting: Collection[tuple[str, str]] = (),
) -> list[dict[str, Any]]:
    """The `gate.evaluated` data a node signing with `key` emits for close gates, sorted
    by gate, then task (spec question 0026, item 4; decision 0119).

    For each close gate the node evaluates (`_evaluates`) whose rules in force are
    all evidence rules (structural ones need a checkout and the scanner), and each
    task not cancelled whose PRs that count are all merged, none with a commit in
    `waiting` (`(repo, sha)` of CI runs still open, whose evidence is not in the
    log yet): the evaluation on the whole State at `close_commit`, without a
    scanner. A task already done is evaluated too, so a gate configured later
    keeps the tasks that pass done. An evaluation is due unless the target's latest
    result for the gate comes from one with the same dispute inputs and outcome:
    the node re-evaluates only when what it reads changes. `events` in canonical
    order.
    """
    events = list(events)
    stored = {e["id"]: e["data"] for e in events if e["type"] == "gate.evaluated"}
    tasks = doc["tasks"]
    due = []
    for gate_id, gate in sorted(doc["gates"].items()):
        if not _evaluates(gate, key):
            continue
        if any(r.get("kind") in SCANNED for r in rules_in_force(doc, gate_id).values()):
            continue
        for task_id, task in sorted(tasks.items()):
            prs = task["prs"]
            if task["state"] == "cancelled" or not prs:
                continue
            if any(pr["state"] != "merged" for pr in prs):
                continue
            commits = {
                (c["repo"], c["sha"]) for pr in prs for c in doc["prs"][target_key(pr)]["commits"]
            }
            if commits & set(waiting):
                continue
            commit = close_commit(doc, events, task_id)
            if commit is None:
                continue
            data = {
                "gate": gate_id,
                "target": task_id,
                "commit": commit,
                "scanner_version": NO_INDEX,
                "index_hash": NO_INDEX,
                **evaluate(doc, gate_id, task_id),
            }
            latest = doc["gate_results"].get(gate_id, {}).get(task_id)
            before = stored.get(latest["evaluation"]) if latest else None
            if (
                before is not None
                and dispute_inputs(before) == dispute_inputs(data)
                and outcome(before) == outcome(data)
            ):
                continue
            due.append(data)
    return due


def close_rerun_commits(
    doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]], key: str
) -> list[tuple[str, str]]:
    """`(repo, sha)` of the commits whose CI runs a node signing with `key` lists again
    at each ingest cycle, sorted (spec question 0042, item 5 b; Agatha decision
    33de6211).

    For each close gate the node evaluates and each task not cancelled whose latest
    result for it is `failed`: the commits of the `ci` evidence at fault (violations
    with reason `result`) in that evaluation. A re-run keeps its run's creation
    date, so listing by creation does not find it; listing these commits does. The
    commits of a task whose result passed are never listed. `events` in canonical
    order.
    """
    stored = {e["id"]: e["data"] for e in events if e["type"] == "gate.evaluated"}
    tasks = doc["tasks"]
    found: set[tuple[str, str]] = set()
    for gate_id, gate in doc["gates"].items():
        if not _evaluates(gate, key):
            continue
        for target, latest in doc["gate_results"].get(gate_id, {}).items():
            task = tasks.get(target)
            if task is None or task["state"] == "cancelled" or latest["result"] != "failed":
                continue
            data = stored.get(latest["evaluation"])
            for violation in data["violations"] if data is not None else ():
                evidence = doc["evidence"].get(violation.get("evidence"), {})
                if violation.get("reason") != "result" or evidence.get("kind") != "ci":
                    continue
                for anchor in violation.get("anchors", ()):
                    if isinstance(anchor, Mapping) and anchor.get("kind") == "commit":
                        found.add((str(anchor["repo"]), str(anchor["sha"])))
    return sorted(found)


def dispute_scope(doc: Mapping[str, Any], gate_id: str) -> str:
    """The scope of a gate's disputes and their signals: the scope its rule versions
    share, else `team` (spec appendix A, "Conflicts"; decision 0101)."""
    return shared_scope(doc["rules"], doc["gates"][gate_id])


def dispute_signal(
    doc: Mapping[str, Any], dispute: Mapping[str, Any], evaluation: Mapping[str, Any]
) -> dict[str, Any]:
    """The `signal.raised` data of an open dispute, but its `reason` (spec appendix A,
    "Conflicts"): severity 2, the dispute's scope, its evaluations, and anchors naming
    the target: the PR and the commit evaluated, or the task. `evaluation` is the data
    of one of the dispute's evaluations (they share target and commit)."""
    target = evaluation["target"]
    if isinstance(target, str):
        anchors: list[dict[str, Any]] = [{"kind": "task", "task": target}]
    else:
        commit = {"kind": "commit", "repo": target["repo"], "sha": evaluation["commit"]}
        anchors = [dict(target), commit]
    return {
        "severity": DISPUTE_SEVERITY,
        "scope": dispute_scope(doc, dispute["subject"]),
        "anchors": anchors,
        "evaluations": list(dispute["events"]),
    }


def unsignaled_disputes(doc: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Open gate disputes of the State `doc` that no signal names yet, on gates not
    replaced (a replaced gate counts at no point).

    For each, the node that finds it raises a `signal.raised` to the team's
    deciders whose `evaluations` are the dispute's `events` (spec section 8).
    """
    return [
        conflict
        for conflict in doc["conflicts"]
        if conflict["kind"] == "gate_disputed"
        and "resolved_by" not in conflict
        and not conflict["signals"]
        and not replaced(doc["gates"][conflict["subject"]])
    ]


def gate_actions(doc: Mapping[str, Any], person: str) -> list[str]:
    """`gate.configured` when `person` may configure a gate of the State `doc`.

    A holder of its catalog roles (`admin`) in the team with a passkey that signs
    (spec section 9): a gate is configured for the whole team.
    """
    roles = CATALOG.types[CONFIGURE].roles
    if person not in holders(doc["roles"], roles, TEAM) or not presence_keys(doc, person):
        return []
    return [CONFIGURE]


def gate_evaluations(
    doc: Mapping[str, Any], events: Iterable[Mapping[str, Any]], gate_id: str
) -> list[str]:
    """Ids of the evaluations of a gate, in the order of `events` (give them canonical).

    Evaluations invalid by authority (an untrusted evaluator of a strict gate)
    stay: readers flag them with `invalid_by_authority`. KeyError for an unknown
    gate.
    """
    doc["gates"][gate_id]
    return [
        str(e["id"])
        for e in events
        if e["type"] == "gate.evaluated" and e["data"].get("gate") == gate_id
    ]
