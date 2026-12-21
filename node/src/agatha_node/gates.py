"""Gate evaluation on the node: `agatha gate eval` and `agatha gate reverify`.

To evaluate a gate on a target (docs/specs/05-scanner-rules-gates.md, "Rules in
force and evaluation"; decisions 0084 to 0086), the node:

1. reads the gate's rules in force from core's State (`agatha_core.rules`);
2. when one of them is structural, checks out base and head in temporary
   detached worktrees of the code repository, runs an optional setup command in
   each (installing dependencies), indexes both with `agatha-scan index` and runs
   `agatha-scan eval`;
3. evaluates the evidence rules with `agatha_core.rules.evaluate`, which adds the
   scanner's violations;
4. emits `gate.evaluated` as this node's `system` actor (`source: gate`).

A gate whose rules in force are all evidence rules runs no scanner: its
evaluations carry `scanner_version` and `index_hash` `none` (decision 0085).

Close gates are also evaluated by the node itself (`evaluate_close_gates`, run by
`agatha serve` after each sync; decision 0119): core says which evaluations are
due (`agatha_core.rules.close_evaluations_due`), for the tasks whose PRs are all
merged and whose CI runs on them are no longer open, and the node emits them.

`reverify` re-runs a stored evaluation: the scanner on its commit, the evidence
rules on the State of its causal history, so evidence recorded later does not
change the result. Same inputs with another result is a dispute (SPEC section
8): the node emits its re-evaluation, and for each open dispute that no signal
names it raises one `signal.raised` to the team's deciders (decision 0072).

Nothing here computes state: rules in force, evidence rules, results and
disputes come from core (CLAUDE.md, invariant 1). The node signs only
`gate.evaluated` and `signal.raised`, both system events (invariant 5).

For the web (decisions 0088 and 0089), the node also looks up what its views
show next to a gate: who configured it, each evaluation's inputs, violations and
signing key (trusted when the gate lists it), the decision behind a rule
version, and who holds each key. A gate is configured by a person draft signed
on the Sign page with a passkey (invariant 4); `configure_data` builds its data
and `check_configure` refuses what the person may not sign or the log would not
count, for the web's Settings and for `agatha gate configure`. Each
`gate.configured` is a new gate; with `replaces`, the gate it names counts at no
point from then on (SPEC section 8, "Gates"; decision 0098), and a replaced gate
is not evaluated.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agatha_core import rules
from agatha_core.canonical import FormatError
from agatha_core.catalog import CATALOG
from agatha_core.members import log_scope
from agatha_core.models import rule_problem
from agatha_core.order import history
from agatha_core.projection import (
    carries_rule,
    dispute_inputs,
    outcome,
    project,
    replaced,
    target_key,
)
from agatha_core.store import LogStore
from agatha_core.validate import Status

from agatha_node import drafts
from agatha_node import scanner as scan
from agatha_node.config import ConfigError
from agatha_node.drafts import short_id
from agatha_node.gitcmd import GitError, git
from agatha_node.inbox import ActionRefused
from agatha_node.team import TeamNode, fresh_state

SOURCE = "gate"  # the system actor's `source` of evaluations and dispute signals
NO_INDEX = rules.NO_INDEX  # `scanner_version` and `index_hash` when no scanner ran
# Dispute inputs a re-run may not reproduce, besides gate, target and commit (decision 0100).
INPUTS = ("base", "rule_versions", "evidence")
FULL_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")

Target = str | dict[str, Any]  # a task id, or a `pr` anchor


class GateError(Exception):
    """An evaluation could not be made or emitted; the message says why."""


RULE_KINDS = (*rules.SCANNED, *rules.EVIDENCE_RULES)


def check_rule_kind(rule: Mapping[str, Any]) -> None:
    """ConfigError unless the rule's `kind` is one the scanner or core evaluates, with
    the fields of its kind.

    The log accepts a rule of an unknown kind, which gates report as unknown
    (decision 0099); this node drafts none, so that a typo in `kind` does not make
    every evaluation fail. The fields are checked as core checks them on receipt.
    """
    if rule.get("kind") not in RULE_KINDS:
        raise ConfigError(f"unknown rule kind {rule.get('kind')!r}: one of {', '.join(RULE_KINDS)}")
    problem = rule_problem(rule)
    if problem is not None:
        raise ConfigError(f"rule: {problem}")


def pr_target(repo: str, number: int) -> dict[str, Any]:
    return {"kind": "pr", "repo": repo, "number": number}


def describe_target(target: Target) -> str:
    return target_key(target) if isinstance(target, dict) else f"task {short_id(target)}"


# -- checkouts and the scanner ------------------------------------------------------


def is_full_commit(rev: str) -> bool:
    return FULL_COMMIT.fullmatch(rev) is not None


def scans(doc: Mapping[str, Any], gate: str) -> bool:
    """Whether a structural rule of the gate is in force, so evaluating it runs the scanner."""
    return any(r.get("kind") in rules.SCANNED for r in rules.rules_in_force(doc, gate).values())


def full_commit(path: Path | None, rev: str) -> str:
    """The full id of `rev` in the checkout at `path`; without one, `rev` must be full."""
    if path is None:
        if not is_full_commit(rev):
            raise ConfigError(f"{rev} is not a full commit id; pass --path to a checkout")
        return rev
    try:
        return git(path, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").strip()
    except GitError as exc:
        raise ConfigError(f"commit {rev} is not in {path}: fetch it first") from exc


@contextmanager
def checkouts(path: Path, commits: Sequence[str], setup: str | None) -> Iterator[dict[str, Path]]:
    """Clean detached worktrees of `path` at each commit, removed on exit.

    `agatha-scan index` indexes a checkout in place, at the commit, with no
    untracked files (decision 0076); the developer's checkout may be at another
    commit or dirty, so base and head get their own. `setup` runs in each (with
    `sh -c`) before indexing, for example to install the locked dependencies.
    """
    root = Path(tempfile.mkdtemp(prefix="agatha-gate-"))
    made: list[Path] = []
    try:
        found: dict[str, Path] = {}
        for sha in dict.fromkeys(commits):
            target = root / sha
            git(path, "worktree", "add", "--detach", "--quiet", str(target), sha)
            made.append(target)
            if setup:
                done = subprocess.run(
                    ["sh", "-c", setup], cwd=target, capture_output=True, text=True, check=False
                )
                if done.returncode != 0:
                    raise GateError(
                        f"setup command failed in the checkout of {sha[:12]} "
                        f"({done.returncode}): {(done.stderr or done.stdout).strip()}"
                    )
            found[sha] = target
        yield found
    finally:
        for target in made:
            try:
                git(path, "worktree", "remove", "--force", str(target))
            except GitError:
                pass
        try:
            git(path, "worktree", "prune")
        except GitError:
            pass
        shutil.rmtree(root, ignore_errors=True)


def is_index(directory: Path) -> bool:
    """Whether `agatha-scan index` finished writing to `directory`."""
    return (directory / "index.scip").is_file() and (directory / "index.hash").is_file()


def index_env(tree: Path, sha: str, bin_dir: str | None) -> dict[str, str] | None:
    """The scanner's environment while it indexes `tree`: `bin_dir` of it first on PATH.

    scip-python resolves imports with the `python3` on PATH. Workspace packages
    that a setup installs in the checkout's own virtualenv (`uv sync`, editable)
    resolve to the checkout's files only with that virtualenv's `python3`.
    """
    if bin_dir is None:
        return None
    first = tree / bin_dir
    if not first.is_dir():
        raise GateError(
            f"{bin_dir} is not a directory in the checkout of {sha[:12]}: "
            "the setup command must make it"
        )
    return {**os.environ, "PATH": f"{first}{os.pathsep}{os.environ.get('PATH', '')}"}


def run_scanner(
    binary: Path,
    path: Path,
    repo: str,
    head: str,
    base: str | None,
    enforced: Mapping[str, Any],
    setup: str | None,
    bin_dir: str | None = None,
    indexes: Path | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """`agatha-scan index` at base and head, then `agatha-scan eval`; its output and notes.

    With `indexes`, each index is kept at `<indexes>/<commit>`, and an index
    already there is used as is, without a checkout: whoever fills the directory
    keys it by everything else that makes an index, the scanner version and the
    environment (the Action's cache, decision 0091).
    """
    notes: list[str] = []
    commits = [c for c in (base, head) if c is not None]
    with tempfile.TemporaryDirectory(prefix="agatha-index-") as tmp:
        store = indexes if indexes is not None else Path(tmp) / "index"
        missing = []
        for sha in commits:
            if is_index(store / sha):
                notes.append(f"index of {sha[:12]} from {store}")
            else:
                missing.append(sha)
        try:
            with checkouts(path, missing, setup) as trees:
                for sha, tree in trees.items():
                    made = Path(tmp) / "made" / sha
                    out = scan.run(
                        binary, "index", "--repo", str(tree), "--commit", sha,
                        "--out", str(made), env=index_env(tree, sha, bin_dir),
                    )  # fmt: skip
                    notes += out.notes
                    shutil.rmtree(store / sha, ignore_errors=True)  # an interrupted one
                    store.mkdir(parents=True, exist_ok=True)
                    shutil.move(made, store / sha)
            rules_file = Path(tmp) / "rules.json"
            rules_file.write_text(json.dumps(dict(enforced), sort_keys=True), encoding="utf-8")
            argv = ["eval", "--index", str(store), "--rules", str(rules_file), "--head", head]
            if base is not None:
                argv += ["--base", base]
            out = scan.run(binary, *argv, "--repo", repo)
        except scan.ScannerError as exc:
            raise GateError(str(exc)) from exc
        except GitError as exc:
            raise GateError(str(exc)) from exc
        notes += out.notes
    try:
        output = json.loads(out.stdout)
    except ValueError as exc:
        raise GateError(f"{binary} eval printed no JSON") from exc
    if not isinstance(output, dict) or not isinstance(output.get("violations"), list):
        raise GateError(f"{binary} eval printed no evaluation")
    return output, notes


# -- evaluating ---------------------------------------------------------------------------


@dataclass
class Evaluation:
    """The data of a `gate.evaluated`, how it was computed, and notes for the person."""

    data: dict[str, Any]
    base: str | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def result(self) -> str:
        return str(self.data["result"])


def evaluate(
    doc: Mapping[str, Any],
    gate: str,
    target: Target,
    head: str,
    *,
    repo: str | None,
    base: str | None,
    path: Path | None,
    scanner: Callable[[], Path],
    setup: str | None = None,
    bin_dir: str | None = None,
    indexes: Path | None = None,
    evidence: Iterable[str] | None = None,
) -> Evaluation:
    """Evaluate gate `gate` of the State `doc` on `target` at commit `head`.

    `scanner` finds the binary; it is called only when a structural rule is in
    force, as are the checkout at `path` and the anchors' `repo`. `setup`,
    `bin_dir` and `indexes` are how the commits are indexed (`run_scanner`). The
    data records `base` when there is one, and `evidence`, the evidence core's
    evidence rules read; with `evidence` given (a re-run), they read only that
    (SPEC section 8, "Gate evaluations"; decision 0100).
    """
    enforced = rules.rules_in_force(doc, gate)
    notes: list[str] = []
    scanned: list[dict[str, Any]] = []
    scanner_version = index_hash = NO_INDEX
    if scans(doc, gate):
        if path is None:
            raise ConfigError("the gate enforces structural rules: pass --path to a checkout")
        if repo is None:
            raise ConfigError("the gate enforces structural rules: pass --repo")
        if base is None:
            notes.append("no --base: every violation at head counts")
        output, notes_ = run_scanner(
            scanner(), path, repo, head, base, enforced, setup, bin_dir, indexes
        )
        notes += notes_
        scanned = output["violations"]
        scanner_version = str(output["scanner_version"])
        index_hash = str(output["index_hash"])
    try:
        found = rules.evaluate(doc, gate, target, scanned, evidence)
    except FormatError as exc:  # text that is not NFC, for example (spec question 0022, item 5)
        raise GateError(f"the scanner's violations cannot be recorded: {exc}") from exc
    data = {
        "gate": gate,
        "target": target,
        "commit": head,
        "scanner_version": scanner_version,
        "index_hash": index_hash,
        "rule_versions": found["rule_versions"],
        "evidence": found["evidence"],
        "result": found["result"],
        "violations": found["violations"],
    }
    if base is not None:
        data["base"] = base
    return Evaluation(data, base, notes)


def check_counts(doc: Mapping[str, Any], gate: str) -> None:
    """ConfigError when the gate was replaced: it counts at no point (SPEC section 8)."""
    by = doc["gates"][gate].get("replaced_by")
    if by:
        names = ", ".join(short_id(g) for g in by)
        raise ConfigError(f"gate {short_id(gate)} was replaced by {names}: evaluate that one")


def check_base(doc: Mapping[str, Any], gate: str, base: str | None) -> None:
    """ConfigError for a base on a gate other than `merge`: `close` and `deploy` gates
    evaluate without one, so every violation at the commit counts (SPEC section 8)."""
    point = doc["gates"][gate]["point"]
    if base is not None and point != "merge":
        raise ConfigError(f"a {point} gate is evaluated without a base: leave out --base")


def check_trusted(doc: Mapping[str, Any], gate: str, key: str) -> None:
    """GateError unless a key may evaluate the gate: any key, or one of `evaluators` if strict."""
    configured = doc["gates"][gate]
    if configured["strict"] and key not in configured.get("evaluators", ()):
        raise GateError(
            f"not emitted: key {key} is not a trusted evaluator of strict gate {short_id(gate)}"
        )


def same_inputs(doc: Mapping[str, Any], store: LogStore, data: Mapping[str, Any]) -> list[str]:
    """Valid evaluations with the same dispute inputs as `data` that do not agree with it
    (core's `dispute_inputs` and `outcome`)."""
    wanted, agreed = dispute_inputs(data), outcome(data)
    found = []
    invalid = {i["event"] for i in doc["invalid_by_authority"]}
    for event in store.valid_events():
        if (
            event["type"] == "gate.evaluated"
            and event["id"] not in invalid
            and dispute_inputs(event["data"]) == wanted
            and outcome(event["data"]) != agreed
        ):
            found.append(event["id"])
    return found


def emit(node: TeamNode, data: Mapping[str, Any]) -> dict[str, Any]:
    """Emit a `gate.evaluated` as this node; GateError if the log would not accept it."""
    emitter = node.emitter
    try:
        event, result = emitter.emit("gate.evaluated", emitter.system_actor(SOURCE), data)
    except FormatError as exc:  # text that is not NFC, for example (spec question 0022, item 5)
        raise GateError(f"the evaluation cannot be recorded: {exc}") from exc
    if result.status is not Status.VALID:
        raise GateError(f"the evaluation is {result.status.value}: {result.reason} {result.detail}")
    doc = node.refresh().doc
    rejected = [i for i in doc["invalid_by_authority"] if i["event"] == event["id"]]
    if rejected:
        raise GateError(f"the evaluation is invalid by authority ({rejected[0]['reason']})")
    return event


def raise_dispute_signals(node: TeamNode) -> list[str]:
    """One `signal.raised` per open dispute that no signal names (decision 0072).

    Its data comes from core's `dispute_signal` (spec appendix A, "Conflicts"): in
    the scope the gate's rules share, so it reaches that scope's deciders;
    `evaluations` lists the dispute's evaluations, and the anchors name the PR and
    commit, or the task.
    """
    doc = node.refresh().doc
    emitter = node.emitter
    raised = []
    for dispute in rules.unsignaled_disputes(doc):
        stored = node.store.get(dispute["events"][0])
        assert stored is not None and stored.event is not None
        data = stored.event["data"]
        reason = (
            f"gate {short_id(dispute['subject'])} disputed on {describe_target(data['target'])} "
            f"at {data['commit'][:12]}: evaluations of the same inputs give different results; "
            "the next evaluation by one of the gate's evaluators settles it"
        )
        signal = {**rules.dispute_signal(doc, dispute, data), "reason": reason}
        event, result = emitter.emit("signal.raised", emitter.system_actor(SOURCE), signal)
        if result.status is not Status.VALID:
            raise GateError(f"the dispute signal is {result.status.value}: {result.reason}")
        raised.append(event["id"])
    if raised:
        node.refresh()
    return raised


def evaluate_close_gates(node: TeamNode, waiting: Collection[tuple[str, str]] = ()) -> list[str]:
    """Emit the close-gate evaluations due from this node; their ids (decision 0119).

    Core decides which are due (`rules.close_evaluations_due`): close gates not
    replaced whose results this node's evaluations set, with evidence rules only,
    on each task whose PRs that count are all merged, none with a commit in
    `waiting` (CI runs still open, `agatha_node.ingest.ci_running`), unless the
    latest result comes from the same evaluation. Then the signals of open
    disputes are raised. Nothing for a node whose key is not registered.
    """
    if not node.node_key_registered():
        return []
    events = node.store.valid_events()
    due = rules.close_evaluations_due(fresh_state(node).doc, events, node.config.key, waiting)
    emitter = node.emitter
    emitted: list[str] = []
    for data in due:
        try:
            event, result = emitter.emit("gate.evaluated", emitter.system_actor(SOURCE), data)
        except FormatError as exc:
            raise GateError(f"the evaluation cannot be recorded: {exc}") from exc
        if result.status is not Status.VALID:
            raise GateError(
                f"the evaluation is {result.status.value}: {result.reason} {result.detail}"
            )
        emitted.append(str(event["id"]))
    if not emitted:
        return []
    doc = node.refresh().doc
    rejected = [i for i in doc["invalid_by_authority"] if i["event"] in emitted]
    if rejected:
        raise GateError(f"an evaluation is invalid by authority ({rejected[0]['reason']})")
    raise_dispute_signals(node)
    return emitted


# -- re-evaluating -----------------------------------------------------------------------


@dataclass
class Reverified:
    """A stored evaluation and its re-run."""

    evaluation: str
    stored: dict[str, Any]
    again: Evaluation
    differs: list[str]  # dispute inputs that differ from the stored evaluation's

    @property
    def reproduced(self) -> bool:
        return not self.differs and outcome(self.again.data) == outcome(self.stored)

    @property
    def disputed(self) -> bool:
        return not self.differs and outcome(self.again.data) != outcome(self.stored)


def stored_evaluation(node: TeamNode, doc: Mapping[str, Any], evaluation: str) -> dict[str, Any]:
    """A valid `gate.evaluated` of the store; GateError if invalid by authority."""
    stored = node.store.get(evaluation)
    if stored is None or stored.event is None or stored.event["type"] != "gate.evaluated":
        raise ConfigError(f"no gate evaluation {short_id(evaluation)}")
    if stored.status is not Status.VALID:
        raise GateError(f"evaluation {short_id(evaluation)} is {stored.status.value}")
    for invalid in doc["invalid_by_authority"]:
        if invalid["event"] == evaluation:
            raise GateError(
                f"evaluation {short_id(evaluation)} is invalid by authority "
                f"({invalid['reason']}): it counts for nothing"
            )
    return stored.event


def state_before(store: LogStore, event: Mapping[str, Any]) -> dict[str, Any]:
    """The State of an event's causal history: what its evaluator knew."""
    known = history(event, lambda i: _valid(store, i))
    return project(e for e in store.valid_events() if e["id"] in known).doc


def _valid(store: LogStore, event_id: str) -> dict[str, Any] | None:
    stored = store.get(event_id)
    if stored is None or stored.status is not Status.VALID:
        return None
    return stored.event


def reverify(
    node: TeamNode,
    doc: Mapping[str, Any],
    evaluation: str,
    *,
    base: str | None,
    path: Path | None,
    repo: str | None,
    scanner: Callable[[], Path],
    setup: str | None = None,
    bin_dir: str | None = None,
    indexes: Path | None = None,
) -> Reverified:
    """Re-run a stored evaluation: its gate and target at its commit, on its history.

    It compares the head with the stored `base`, and its evidence rules read the
    stored `evidence` (decision 0100). An evaluation recorded before those fields
    existed is re-run with `base` (the one it was made against, if the caller
    knows it) and on its causal history, and the re-run records neither, so its
    inputs are the stored ones. ConfigError for a `base` other than the stored one.
    """
    event = stored_evaluation(node, doc, evaluation)
    stored = event["data"]
    target = stored["target"]
    if isinstance(target, dict):
        repo = target["repo"]
    if "base" in stored:
        if base is not None and base != stored["base"]:
            raise ConfigError(
                f"evaluation {short_id(evaluation)} compared the head with base "
                f"{stored['base'][:12]}: leave out --base"
            )
        base = stored["base"]
    then = state_before(node.store, event)
    again = evaluate(
        then,
        stored["gate"],
        target,
        stored["commit"],
        repo=repo,
        base=base,
        path=path,
        scanner=scanner,
        setup=setup,
        bin_dir=bin_dir,
        indexes=indexes,
        evidence=stored.get("evidence"),
    )
    for name in ("base", "evidence"):
        if name not in stored:
            again.data.pop(name, None)
    differs = [k for k in INPUTS if again.data.get(k) != stored.get(k)]
    return Reverified(evaluation, stored, again, differs)


# -- reading, for the web -----------------------------------------------------------------


def _gate_doc(doc: Mapping[str, Any], gate: str) -> dict[str, Any]:
    """A gate as core shows it, each rule version listed with its rule (absent while a
    decision with rules on its alternatives has no choice), `enforces` (the versions
    in force it enforces, a superseded decision's replacement among them) and, when
    set, `replaces` and `replaced_by`."""
    configured = doc["gates"][gate]
    shown_rules = []
    for version in configured["rules"]:
        known = doc["rules"].get(version)
        entry: dict[str, Any] = {"version": version}
        if known is not None:
            entry.update(
                {k: known[k] for k in ("rule", "retired_by") if k in known},
                scope=known["scope"],
                origin=known["origin"],
                in_force=known["in_force"],
            )
        shown_rules.append(entry)
    shown = {
        "point": configured["point"],
        "strict": configured["strict"],
        "evaluators": list(configured.get("evaluators", [])),
        "rules": shown_rules,
        "enforces": list(configured["enforces"]),
        "results": doc["gate_results"].get(gate, {}),
        "disputes": [
            c for c in doc["conflicts"] if c["kind"] == "gate_disputed" and c["subject"] == gate
        ],
    }
    for name in ("replaces", "replaced_by"):
        if name in configured:
            shown[name] = configured[name]
    return shown


def view_all(
    doc: Mapping[str, Any],
    store: LogStore | None = None,
    person: str | None = None,
    node: str = "",
    waiting: Iterable[drafts.Draft] = (),
) -> dict[str, Any]:
    """Every gate with its rules, latest results per target and disputes, from core.

    With the store, the gates come in the order they were configured, each with
    who configured it (`configured_by`) and when (`ms`). With the node's
    `person`, also what the Settings page needs (decision 0089): `team`,
    `person`, `actions` (core's `gate_actions`), `points` (the catalog's),
    `rules` (the versions in force, oldest first), `rule_docs` (every version a
    gate lists or the form offers, with its decision's subject and state),
    `evaluators` (node keys that may sign evaluations), `keys` (who holds each
    key named), `targets` (task titles) and `drafts` (the person's unsigned
    gate configurations).
    """
    if store is None:
        return {"at": doc.get("at"), "gates": {g: _gate_doc(doc, g) for g in doc["gates"]}}
    order = {event_id: n for n, event_id in enumerate(store.canonical_ids())}
    configured = sorted(doc["gates"], key=order.__getitem__)
    shown: dict[str, Any] = {}
    for gate in configured:
        event = _event(store, gate)
        shown[gate] = {
            **_gate_doc(doc, gate),
            "configured_by": event["actor"],
            "ms": event["clock"]["ms"],
        }
    out: dict[str, Any] = {"at": doc.get("at"), "gates": shown}
    if person is None:
        return out
    in_force = sorted((v for v, r in doc["rules"].items() if r["in_force"]), key=order.__getitem__)
    listed = {v for g in configured for v in doc["gates"][g]["rules"]} | set(in_force)
    listed |= {v for g in configured for v in doc["gates"][g]["enforces"]}
    evaluators = node_keys(doc)
    named = {k for g in shown.values() for k in g["evaluators"]} | set(evaluators)
    out.update(
        team=doc[log_scope(doc)]["id"],  # a team log or an organization log
        person=person,
        actions=rules.gate_actions(doc, person),
        points=list(POINTS),
        rules=[rule_entry(doc, v) for v in in_force],
        rule_docs={v: rule_entry(doc, v) for v in sorted(listed)},
        evaluators=evaluators,
        keys=key_entries(doc, named, node),
        targets=target_titles(doc, {t for g in shown.values() for t in g["results"]}),
        drafts=[
            {"id": d.id, "short": d.short, "type": d.body["type"], "data": d.body["data"]}
            for d in waiting
            if d.person == person and d.body["type"] == CONFIGURE
        ],
    )
    return out


def view(doc: Mapping[str, Any], store: LogStore, gate: str) -> dict[str, Any] | None:
    """One gate, with its valid evaluations in canonical order and those rejected."""
    if gate not in doc["gates"]:
        return None
    trusted = doc["gates"][gate].get("evaluators", [])
    invalid = {i["event"]: i["reason"] for i in doc["invalid_by_authority"]}
    evaluated, rejected = [], []
    for event in store.valid_events():
        if event["type"] != "gate.evaluated" or event["data"].get("gate") != gate:
            continue
        key = event["signature"]["key"]
        target = target_key(event["data"]["target"])
        if event["id"] in invalid:
            reason = invalid[event["id"]]
            rejected.append({"id": event["id"], "key": key, "reason": reason, "target": target})
            continue
        evaluated.append(
            {
                "id": event["id"],
                "actor": event["actor"],
                "key": key,
                "trusted": key in trusted,
                "target": target,
                "ms": event["clock"]["ms"],
                "data": event["data"],
            }
        )
    return {
        "gate": gate,
        **_gate_doc(doc, gate),
        "evaluations": evaluated,
        "rejected": rejected,
    }


# -- what the web's views show next to gates (decision 0088) ------------------------------

CONFIGURE = "gate.configured"
POINTS: tuple[str, ...] = tuple(str(p) for p in CATALOG.enums["gate.point"])
RECENT = 10  # evaluations of a gate a Decision view shows, latest first


def _event(store: LogStore, event_id: str) -> dict[str, Any]:
    stored = store.get(event_id)
    assert stored is not None and stored.event is not None
    event: dict[str, Any] = stored.event
    return event


def _scope_title(doc: Mapping[str, Any], scope: str) -> str | None:
    initiative = doc["initiatives"].get(scope)
    return initiative.get("title") if initiative is not None else None


def rule_entry(doc: Mapping[str, Any], version: str) -> dict[str, Any]:
    """A rule version as core lists it, with the decision that carries it, if any."""
    rule = doc["rules"].get(version)
    if rule is None:
        return {"version": version, "in_force": False}
    entry = {
        "version": version,
        "origin": rule["origin"],
        "scope": rule["scope"],
        "scope_title": _scope_title(doc, rule["scope"]),
        "in_force": rule["in_force"],
    }
    # Absent for a decision with rules on its alternatives until one is chosen.
    entry.update({k: rule[k] for k in ("rule", "retired_by") if k in rule})
    decision = doc["decisions"].get(version)
    if decision is not None:
        entry["subject"] = decision["subject"]
        entry["state"] = decision["state"]
        if "superseded_by" in decision:
            entry["superseded_by"] = decision["superseded_by"]
    return entry


def key_entries(doc: Mapping[str, Any], keys: Iterable[str], node: str) -> dict[str, Any]:
    """Who holds each key named, from the State: `{person, node, active, this_node}`."""
    out: dict[str, Any] = {}
    for key_id in sorted(set(keys)):
        key = doc["keys"].get(key_id)
        if key is None:
            out[key_id] = None  # named by a gate, never registered in the log
            continue
        out[key_id] = {
            "person": key["person"],
            "node": key.get("node"),
            "active": "revoked_by" not in key,
            "this_node": key.get("node") == node,
        }
    return out


def node_keys(doc: Mapping[str, Any]) -> list[str]:
    """Registered node keys that are not revoked and sign for a node: the possible evaluators."""
    return sorted(
        key_id
        for key_id, key in doc["keys"].items()
        if key["key_class"] == "node" and "node" in key and "revoked_by" not in key
    )


def evaluation_entry(
    doc: Mapping[str, Any],
    store: LogStore,
    evaluation_id: str,
    invalid: Mapping[str, str],
    rule: str | None = None,
) -> dict[str, Any]:
    """One evaluation as recorded: inputs, result, violations, who signed it and whether
    the gate trusts that key. With `rule`, only the violations naming that rule version,
    and how many others there are."""
    event = _event(store, evaluation_id)
    data = event["data"]
    key = event["signature"]["key"]
    gate = doc["gates"].get(data["gate"], {})
    violations = data["violations"] if isinstance(data["violations"], list) else []
    entry: dict[str, Any] = {
        "id": evaluation_id,
        "gate": data["gate"],
        "target": data["target"],
        "target_key": target_key(data["target"]),
        "commit": data["commit"],
        "scanner_version": data["scanner_version"],
        "index_hash": data["index_hash"],
        "rule_versions": data["rule_versions"],
        "result": data["result"],
        "violations": violations,
        **{k: data[k] for k in ("base", "evidence") if k in data},
        "actor": event["actor"],
        "key": key,
        "trusted": key in gate.get("evaluators", ()),
        "ms": event["clock"]["ms"],
    }
    if rule is not None:
        named = [v for v in violations if isinstance(v, Mapping) and v.get("rule") == rule]
        entry["violations"] = named
        entry["other_violations"] = len(violations) - len(named)
    if evaluation_id in invalid:
        entry["invalid"] = invalid[evaluation_id]
    return entry


def dispute_entries(
    doc: Mapping[str, Any],
    store: LogStore,
    gate_id: str,
    targets: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """The gate's `gate_disputed` conflicts (on `targets` only, when given), with each
    evaluation in it and the one that resolved it, if any (spec section 8)."""
    wanted = None if targets is None else set(targets)
    invalid = {i["event"]: i["reason"] for i in doc["invalid_by_authority"]}
    found = []
    for conflict in doc["conflicts"]:
        if conflict["kind"] != "gate_disputed" or conflict["subject"] != gate_id:
            continue
        if wanted is not None and conflict["target"] not in wanted:
            continue
        entry: dict[str, Any] = {
            "gate": gate_id,
            "target": conflict["target"],
            "events": [evaluation_entry(doc, store, e, invalid) for e in conflict["events"]],
            "signals": [
                {"id": s, "state": doc["signals"][s]["state"]} for s in conflict["signals"]
            ],
        }
        if "resolved_by" in conflict:
            entry["resolved_by"] = evaluation_entry(doc, store, conflict["resolved_by"], invalid)
        found.append(entry)
    return found


def signers(
    evaluations: Iterable[Mapping[str, Any]], disputes: Iterable[Mapping[str, Any]]
) -> set[str]:
    """The keys that signed the evaluations and the disputes' evaluations shown."""
    found = {e["key"] for e in evaluations}
    for dispute in disputes:
        found |= {e["key"] for e in dispute["events"]}
        if "resolved_by" in dispute:
            found.add(dispute["resolved_by"]["key"])
    return found


def recent_evaluations(
    doc: Mapping[str, Any],
    store: LogStore,
    events: Iterable[Mapping[str, Any]],
    gate_id: str,
    rule: str | None = None,
    limit: int = RECENT,
) -> list[dict[str, Any]]:
    """The gate's last `limit` evaluations in canonical order, latest first (core's
    `gate_evaluations`); invalid ones flagged with their reason. With `rule`, only
    those whose `rule_versions` include it: the evaluations that enforced it (spec
    question 0025, item 4)."""
    invalid = {i["event"]: i["reason"] for i in doc["invalid_by_authority"]}
    ids = rules.gate_evaluations(doc, events, gate_id)
    if rule is not None:
        ids = [e for e in ids if rule in _event(store, e)["data"]["rule_versions"]]
    return [evaluation_entry(doc, store, e, invalid, rule) for e in reversed(ids[-limit:])]


def target_titles(doc: Mapping[str, Any], targets: Iterable[str]) -> dict[str, str]:
    """Titles of the tasks among gate targets (a PR target has none)."""
    return {t: doc["tasks"][t]["title"] for t in sorted(set(targets)) if t in doc["tasks"]}


def with_gates(items: list[dict[str, Any]], doc: Mapping[str, Any], node: str) -> None:
    """Add to gate items of an inbox what the web shows next to them.

    A `gate_disputed` conflict: the gate (`gate_doc`), whose `evaluators` are the
    keys whose later evaluation closes it, whether the gate trusts the key that
    signed each of its evaluations (`trusted` on each event), and who holds those
    keys (`keys`). A `rule_violation`: the rule versions it names (`rule_docs`).
    Both: the title of a task target (`target_title`).
    """
    for item in items:
        if item.get("conflict") == "gate_disputed":
            gate = doc["gates"][item["subject"]]
            item["gate_doc"] = gate
            for event in item.get("conflict_events", ()):
                if "key" in event:
                    event["trusted"] = event["key"] in gate.get("evaluators", ())
            signed = {e["key"] for e in item.get("conflict_events", ()) if "key" in e}
            item["keys"] = key_entries(doc, set(gate.get("evaluators", ())) | signed, node)
            target = item["target"]
        elif item["kind"] == "rule_violation":
            item["rule_docs"] = {v: rule_entry(doc, v) for v in item["rules"]}
            target = target_key(item["target"])
        else:
            continue
        if target in doc["tasks"]:
            item["target_title"] = doc["tasks"][target]["title"]


# -- drafts that configure a gate (decision 0089) ----------------------------------------


def configure_data(
    point: str,
    versions: Iterable[str],
    strict: bool,
    evaluators: Iterable[str],
    replaces: str | None = None,
) -> dict[str, Any]:
    """`gate.configured` data: rule versions in the order given, each once; trusted
    evaluators sorted, each once, and left out when there are none; the gate it
    replaces, if any."""
    data: dict[str, Any] = {
        "point": point,
        "rules": list(dict.fromkeys(versions)),
        "strict": strict,
    }
    keys = sorted(set(evaluators))
    if keys:
        data["evaluators"] = keys
    if replaces is not None:
        data["replaces"] = replaces
    return data


def _drafted_rules(waiting: Iterable[drafts.Draft]) -> set[str]:
    """Rule versions still unsigned: `rule.defined` drafts, and proposals carrying a rule."""
    return {
        d.id
        for d in waiting
        if d.id is not None
        and (
            d.body["type"] == "rule.defined"
            or (d.body["type"] == "decision.proposed" and carries_rule(d.body["data"]))
        )
    }


def _drafted_node_keys(waiting: Iterable[drafts.Draft]) -> set[str]:
    """Node keys of a node whose registration is still an unsigned draft."""
    return {
        d.body["data"]["key"]
        for d in waiting
        if d.body["type"] == "key.registered"
        and d.body["data"].get("key_class") == "node"
        and "node" in d.body["data"]
    }


def check_configure(
    doc: Mapping[str, Any],
    person: str,
    data: Mapping[str, Any],
    waiting: Iterable[drafts.Draft],
) -> None:
    """Refuse a `gate.configured` draft `person` may not sign or the log would not count.

    422: core's model rejects the data, or the gate is strict without evaluators
    (it would accept no evaluation). 403: core's `gate_actions` does not allow it.
    409: a rule version that is not in force and will not be (only a proposed
    decision, or an unsigned `rule.defined` or proposal with a rule, of this
    node, may come into force later; a retired rule, a rejected or superseded
    decision, or one signed with an alternative without rule, never will:
    docs/specs/05-scanner-rules-gates.md, "Gates"); an evaluator that is neither
    an active node key of a node nor in an unsigned registration of one; a gate to
    replace that is unknown or already replaced; the same unsigned draft again.
    Drafts are signed in the order they were made, so a draft listed here is in
    the gate's causal history.
    """
    try:
        drafts.check_person_draft(CONFIGURE, data)
    except drafts.DraftError as exc:
        raise ActionRefused(422, str(exc)) from exc
    if data["strict"] and not data.get("evaluators"):
        raise ActionRefused(422, "a strict gate needs an evaluator: without one it accepts none")
    if not rules.gate_actions(doc, person):
        raise ActionRefused(403, f"{person} is not an admin of the team with a passkey")
    waiting = list(waiting)
    drafted = _drafted_rules(waiting)
    for version in data["rules"]:
        if version in drafted:
            continue
        rule = doc["rules"].get(version)
        if rule is None:
            raise ActionRefused(409, f"{short_id(version)} is not a rule version here")
        decision = doc["decisions"].get(version)
        if "retired_by" in rule:
            raise ActionRefused(
                409, f"the rule {short_id(version)} was retired by {short_id(rule['retired_by'])}"
            )
        if not rule["in_force"] and (decision is None or decision["state"] != "proposed"):
            state = decision["state"] if decision is not None else "out of force"
            why = f"its decision is {state}"
            if state == "signed":  # with an alternative that carries no rule
                why = "its decision was signed with an alternative without rule"
            raise ActionRefused(409, f"the rule of {short_id(version)} is not in force: {why}")
    candidates = set(node_keys(doc)) | _drafted_node_keys(waiting)
    for key in data.get("evaluators") or ():
        if key not in candidates:
            raise ActionRefused(
                409, f"{key} is not a node key of this team that may sign evaluations"
            )
    replacing = data.get("replaces")
    if replacing is not None:
        old = doc["gates"].get(replacing)
        if old is None:
            raise ActionRefused(409, f"{short_id(replacing)} is not a gate here")
        if replaced(old):
            by = ", ".join(short_id(g) for g in old["replaced_by"])
            raise ActionRefused(
                409, f"gate {short_id(replacing)} was already replaced by {by}: replace that one"
            )
    for draft in waiting:
        if draft.person == person and draft.body["type"] == CONFIGURE:
            if draft.body["data"] == dict(data):
                raise ActionRefused(
                    409, f"draft {draft.short} is the same: sign or discard it first"
                )


def check_action(
    doc: Mapping[str, Any],
    person: str,
    type_: str,
    data: Mapping[str, Any],
    waiting: Iterable[drafts.Draft],
) -> None:
    """`check_configure` with the signature of the other draft checks of the web."""
    assert type_ == CONFIGURE
    check_configure(doc, person, data, waiting)


def context(doc: Mapping[str, Any], data: Mapping[str, Any]) -> dict[str, Any]:
    """What the Sign page shows next to a `gate.configured` draft: each rule version
    listed, who holds each evaluator key and the gate it replaces."""
    versions = data.get("rules")
    out: dict[str, Any] = {}
    if isinstance(versions, list):
        listed = {}
        for version in versions:
            if isinstance(version, str) and version in doc["rules"]:
                entry = rule_entry(doc, version)
                listed[version] = {
                    k: entry[k] for k in ("rule", "origin", "in_force", "subject") if k in entry
                }
        out["rules"] = listed
    evaluators = data.get("evaluators")
    if isinstance(evaluators, list):
        out["keys"] = {
            k: {"person": doc["keys"][k]["person"], "node": doc["keys"][k].get("node")}
            for k in evaluators
            if isinstance(k, str) and k in doc["keys"]
        }
    replacing = data.get("replaces")
    if isinstance(replacing, str) and replacing in doc["gates"]:
        old = doc["gates"][replacing]
        out["replaces"] = {"point": old["point"], "rules": list(old["rules"])}
    return out
