"""Change-management report: every change merged in a period, and how it was governed.

Read-only and deterministic, like `agatha_core.metrics`: the document depends only on
the valid events, the window (its days, at a UTC offset) and the repositories asked
for. States (a task's, a decision's, a gate's result) come from the State that
`project` computes from the whole log, so evidence and gate results recorded after a
merge count; the events give what the State does not keep: when a PR merged
(`merged_at`, else when the merge was observed), its commits as merged and the files
its merge commit changed (`changed_files` and its `file` anchors), the sessions named
by their trailers, the anchors of decisions, who signed what, and reviews. A decision
counts when it was in force at the merge's place in canonical order. Nothing here
changes the State, and nothing is read outside the log. Decision record 0125; the JSON
schema is `docs/specs/report.schema.json`.

A change is a PR merged in the window. For each one the document gives its commits
and the files it changed; its tasks and initiatives; the sessions, agent tools and people
involved; its evidence; the gates and their results; the decisions in force when it
merged on what it touched; and its approvals: approving reviews on the forge, the
person who created each task, and the persons who signed the decisions a task
implements.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from agatha_core.order import order
from agatha_core.projection import project
from agatha_core.utc import DAY_MS, format_utc, iso_day, parse_utc

VERSION = 1
Commit = tuple[str, str]  # (repo, sha)


@dataclass(frozen=True)
class Window:
    """Days since 1970-01-01, both included, at `utc_offset_minutes` east of UTC."""

    first_day: int
    last_day: int
    utc_offset_minutes: int = 0

    def day(self, ms: int) -> int:
        return (ms + self.utc_offset_minutes * 60_000) // DAY_MS


@dataclass
class _Merge:
    repo: str
    number: int
    event: dict[str, Any]  # its first valid `pr_merged`
    pos: int
    ms: int
    source: str  # "forge" (`merged_at`) or "observed" (the event's clock)
    commits: list[str] = field(default_factory=list)  # as merged, merge commit last


class _Log:
    """The events in canonical order, their State, and the window of the report."""

    def __init__(self, events: Iterable[Mapping[str, Any]], window: Window) -> None:
        by_id = {e["id"]: dict(e) for e in events}
        self.events = [by_id[i] for i in order(by_id.values())]
        self.doc = project(self.events).doc if self.events else None
        rejected = {e["event"] for e in self.doc["invalid_by_authority"]} if self.doc else set()
        self.valid = [e for e in self.events if e["id"] not in rejected]
        self.pos = {e["id"]: n for n, e in enumerate(self.events)}
        self.by_id = {e["id"]: e for e in self.events}
        self.window = window

    def merges(self, repos: Collection[str] | None) -> list[_Merge]:
        """The PRs merged in the window, by merge time, repository and number."""
        found: dict[tuple[str, int], _Merge] = {}
        for event in self.valid:
            data = event["data"]
            if event["type"] != "delivery.observed" or data["kind"] != "pr_merged":
                continue
            key = (data["repo"], data["ref"])
            if key in found or (repos is not None and data["repo"] not in repos):
                continue
            forge = parse_utc(data.get("merged_at"))
            merge = _Merge(
                repo=data["repo"],
                number=data["ref"],
                event=event,
                pos=self.pos[event["id"]],
                ms=event["clock"]["ms"] if forge is None else forge,
                source="observed" if forge is None else "forge",
            )
            merge_commit = data.get("merge_commit")
            merge.commits = [
                a["sha"]
                for a in data["anchors"]
                if a.get("kind") == "commit"
                and a["repo"] == data["repo"]
                and a["sha"] != merge_commit
            ]
            merge.commits = list(dict.fromkeys(merge.commits))
            if isinstance(merge_commit, str):
                merge.commits.append(merge_commit)
            found[key] = merge
        window = self.window
        return sorted(
            (m for m in found.values() if window.first_day <= window.day(m.ms) <= window.last_day),
            key=lambda m: (m.ms, m.repo, m.number),
        )


def changes(
    events: Iterable[Mapping[str, Any]],
    *,
    window: Window,
    repos: Collection[str] | None = None,
) -> dict[str, Any]:
    """The report document (`agatha report changes --format json`)."""
    log = _Log(events, window)
    merges = log.merges(repos)
    reader = _Reader(log)
    entries = [reader.change(m) for m in merges]
    head: dict[str, Any] = {
        "report": "changes",
        "version": VERSION,
        "team": _team(log.doc),
        "window": {
            "from": iso_day(window.first_day),
            "to": iso_day(window.last_day),
            "utc_offset": _offset(window.utc_offset_minutes),
        },
        "repos": None if repos is None else sorted(repos),
        "log": {
            "events": len(log.events),
            "at": log.events[-1]["id"] if log.events else None,
            "invalid_by_authority": len(log.events) - len(log.valid),
        },
    }
    return {**head, "summary": _summary(entries, log), "changes": entries}


def _team(doc: Mapping[str, Any] | None) -> dict[str, str] | None:
    team = (doc or {}).get("team")
    return None if team is None else {"id": team["id"], "name": team["name"]}


def _offset(minutes: int) -> str:
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def _actor(actor: Mapping[str, Any]) -> dict[str, Any]:
    """An actor without its node: who acted, and with which tool or source."""
    return {k: actor[k] for k in ("kind", "person", "tool", "source") if k in actor}


class _Reader:
    """Reads one change at a time from the log and its State."""

    def __init__(self, log: _Log) -> None:
        self.log = log
        doc = log.doc
        assert doc is not None or not log.events
        self.doc: dict[str, Any] = doc or {}
        # sessions named by each commit's trailers, as delivered
        self.commit_sessions: dict[Commit, list[str]] = {}
        # evidence ids anchored to each PR by a `pr` anchor (a review), in canonical order
        self.pr_evidence: dict[tuple[str, int], list[str]] = {}
        self.signatures: dict[str, list[str]] = {}  # decision -> its decision.signed events
        for event in log.valid:
            data, type_ = event["data"], event["type"]
            if type_ == "delivery.observed" and data["kind"] == "commit":
                sessions = data.get("sessions") or ([data["session"]] if "session" in data else [])
                found = self.commit_sessions.setdefault((data["repo"], data["ref"]), [])
                found.extend(s for s in sessions if s not in found)
            elif type_ == "evidence.recorded":
                for anchor in data["refs"]:
                    if isinstance(anchor, Mapping) and anchor.get("kind") == "pr":
                        key = (anchor["repo"], anchor["number"])
                        self.pr_evidence.setdefault(key, []).append(event["id"])
        for decision_id, decision in self.doc.get("decisions", {}).items():
            self.signatures[decision_id] = [
                t for t in decision["history"] if log.by_id[t]["type"] == "decision.signed"
            ]
        on_prs = {e for pr in self.doc.get("prs", {}).values() for e in pr["evidence"]}
        self.on_prs = on_prs | {e for ids in self.pr_evidence.values() for e in ids}

    # -- one change ----------------------------------------------------------------

    def change(self, merge: _Merge) -> dict[str, Any]:
        doc, log = self.doc, self.log
        key = f"pr:{merge.repo}#{merge.number}"
        pr = doc["prs"][key]
        data = merge.event["data"]
        merge_commit = data.get("merge_commit")
        commit_docs = [
            {
                "sha": sha,
                "merge": sha == merge_commit,
                "sessions": self.commit_sessions.get((merge.repo, sha), []),
            }
            for sha in merge.commits
        ]
        files = _merge_files(data)
        tasks = [self._task(t) for t in pr["tasks"]]
        sessions = self._sessions(pr["tasks"], commit_docs)
        evidence = self._evidence(merge, pr)
        gates = self._gates(key, pr["tasks"])
        decisions = self._decisions(merge, pr["tasks"], files["files"] or [], gates)
        approvals = self._approvals(tasks, decisions, evidence)
        people = {s["actor"]["person"] for s in sessions if "person" in s["actor"]}
        people |= {a["person"] for a in approvals if "person" in a}
        return {
            "pr": {
                "repo": merge.repo,
                "number": merge.number,
                "merged_at": format_utc(merge.ms),
                "merged_at_source": merge.source,
                "day": iso_day(log.window.day(merge.ms)),
                "merge_commit": merge_commit,
                "observed": merge.event["id"],
            },
            "commits": commit_docs,
            **files,
            "tasks": tasks,
            "sessions": sessions,
            "tools": sorted({s["actor"]["tool"] for s in sessions if "tool" in s["actor"]}),
            "people": sorted(people),
            "evidence": evidence,
            "gates": gates,
            "decisions": decisions,
            "approvals": approvals,
        }

    def _task(self, task_id: str) -> dict[str, Any]:
        task = self.doc["tasks"][task_id]
        created = self.log.by_id[task_id]
        initiative = self.doc["initiatives"].get(task["initiative"], {})
        out: dict[str, Any] = {
            "task": task_id,
            "title": task["title"],
            "state": task["state"],
            "initiative": {"id": task["initiative"], "title": initiative.get("title")},
            "created_by": created["actor"]["person"],
            "implements": list(task["implements"]),
        }
        accepted = created["data"].get("proposal")
        if isinstance(accepted, str) and accepted in self.log.by_id:
            out["proposed_by"] = _actor(self.log.by_id[accepted]["actor"])
        return out

    def _sessions(
        self, tasks: Sequence[str], commit_docs: Sequence[Mapping[str, Any]]
    ) -> list[dict[str, Any]]:
        via: dict[str, set[str]] = {}
        for task in tasks:
            for session in self.doc["tasks"][task]["sessions"]:
                via.setdefault(session, set()).add("task")
        for commit in commit_docs:
            for session in commit["sessions"]:
                via.setdefault(session, set()).add("commit")
        out = []
        for session_id in sorted(via, key=lambda s: (self.log.pos.get(s, -1), s)):
            session = self.doc["sessions"].get(session_id)
            if session is None:
                continue
            started = self.log.by_id[session_id]
            entry: dict[str, Any] = {
                "session": session_id,
                "task": session["task"],
                "actor": _actor(session["actor"]),
                "state": session["state"],
                "started": format_utc(started["clock"]["ms"]),
                "via": sorted(via[session_id]),
            }
            if "ended_by" in session:
                entry["ended"] = format_utc(self.log.by_id[session["ended_by"]]["clock"]["ms"])
            out.append(entry)
        return out

    def _evidence(self, merge: _Merge, pr: Mapping[str, Any]) -> list[dict[str, Any]]:
        """Evidence on the PR's commits or naming the PR, and evidence recorded on its
        tasks alone (by a session, on no PR)."""
        ids = list(pr["evidence"]) + self.pr_evidence.get((merge.repo, merge.number), [])
        for task in pr["tasks"]:
            ids += [e for e in self.doc["tasks"][task]["evidence"] if e not in self.on_prs]
        out = []
        for evidence_id in sorted(set(ids), key=lambda e: (self.log.pos[e], e)):
            event = self.log.by_id[evidence_id]
            data = event["data"]
            entry: dict[str, Any] = {
                "evidence": evidence_id,
                "kind": data["kind"],
                "result": data["result"],
                "by": _actor(event["actor"]),
                "recorded": format_utc(event["clock"]["ms"]),
                "commits": sorted(
                    {
                        a["sha"]
                        for a in data["refs"]
                        if isinstance(a, Mapping) and a.get("kind") == "commit"
                    }
                ),
            }
            for name in ("workflow", "source", "counts", "new", "reviewer", "ref"):
                if name in data:
                    entry[name] = data[name]
            out.append(entry)
        return out

    def _gates(self, pr_key: str, tasks: Sequence[str]) -> list[dict[str, Any]]:
        """The latest result of each gate on the PR (merge gates) and on its tasks."""
        out = []
        for gate_id in sorted(self.doc["gate_results"]):
            results = self.doc["gate_results"][gate_id]
            gate = self.doc["gates"].get(gate_id, {})
            for target in [pr_key, *tasks]:
                result = results.get(target)
                if result is None:
                    continue
                evaluation = self.log.by_id[result["evaluation"]]
                out.append(
                    {
                        "gate": gate_id,
                        "point": gate.get("point"),
                        "target": target,
                        "result": result["result"],
                        "evaluation": result["evaluation"],
                        "commit": evaluation["data"]["commit"],
                        "evaluator": evaluation["signature"]["key"],
                        "rule_versions": list(evaluation["data"]["rule_versions"]),
                        "violations": len(evaluation["data"]["violations"]),
                    }
                )
        return out

    # -- decisions -------------------------------------------------------------------

    def _signed_at(self, decision_id: str) -> int | None:
        signatures = self.signatures.get(decision_id, [])
        return self.log.pos[signatures[0]] if signatures else None

    def _in_force_at(self, decision_id: str, pos: int) -> bool:
        """Signed before `pos`, and not yet replaced by a supersession whose new
        decision was signed before `pos` (spec section 5)."""
        decision = self.doc["decisions"][decision_id]
        signed = self._signed_at(decision_id)
        if signed is None or signed > pos or decision["state"] == "rejected":
            return False
        for t in decision["history"]:
            event = self.log.by_id[t]
            if event["type"] != "decision.superseded" or self.log.pos[t] > pos:
                continue
            replaced = self._signed_at(event["data"]["by"])
            if replaced is not None and replaced < pos:
                return False
        return True

    def _decisions(
        self,
        merge: _Merge,
        tasks: Sequence[str],
        touched: Sequence[str],
        gates: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        """Decisions in force when the change merged that a task implements, that are
        anchored to what it touched (a file it changed, its repository, PR, commits or
        tasks), or whose rule a gate evaluated on it."""
        why: dict[str, set[str]] = {}
        for task in tasks:
            for decision in self.doc["tasks"][task]["implements"]:
                why.setdefault(decision, set()).add("implements")
        commits = set(merge.commits)
        paths = set(touched)
        for decision_id in self.doc["decisions"]:
            for anchor in self.log.by_id[decision_id]["data"].get("anchors", []):
                if _anchored(anchor, merge, commits, paths, tasks):
                    why.setdefault(decision_id, set()).add("anchor")
        for gate in gates:
            for version in gate["rule_versions"]:
                if version in self.doc["decisions"]:
                    why.setdefault(version, set()).add("gate")
        out = []
        for decision_id in sorted(why, key=lambda d: (self.log.pos[d], d)):
            if not self._in_force_at(decision_id, merge.pos):
                continue
            decision = self.doc["decisions"][decision_id]
            choice = decision.get("choice")
            alternative = (
                decision["alternatives"][choice]
                if isinstance(choice, int) and 0 <= choice < len(decision["alternatives"])
                else None
            )
            if isinstance(alternative, Mapping):
                alternative = alternative.get("title")
            signatures = self.signatures[decision_id]
            out.append(
                {
                    "decision": decision_id,
                    "subject": decision["subject"],
                    "scope": decision["scope"],
                    "state": decision["state"],
                    "choice": choice,
                    "alternative": alternative,
                    "signed_by": sorted({self.log.by_id[s]["actor"]["person"] for s in signatures}),
                    "signed": format_utc(self.log.by_id[signatures[0]]["clock"]["ms"]),
                    "proposed_by": _actor(decision["proposed_by"]),
                    "why": sorted(why[decision_id]),
                }
            )
        return out

    def _approvals(
        self,
        tasks: Sequence[Mapping[str, Any]],
        decisions: Sequence[Mapping[str, Any]],
        evidence: Sequence[Mapping[str, Any]],
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for item in evidence:
            if item["kind"] == "review" and item["result"] == "approved":
                entry = {"how": "review", "evidence": item["evidence"]}
                if "reviewer" in item:
                    entry["reviewer"] = item["reviewer"]
                if item["by"]["kind"] == "person":
                    entry["person"] = item["by"]["person"]
                out.append(entry)
        for task in tasks:
            out.append({"how": "task.created", "person": task["created_by"], "task": task["task"]})
        implemented = {d for t in tasks for d in t["implements"]}
        for decision in decisions:
            if decision["decision"] not in implemented:
                continue
            for signature in self.signatures[decision["decision"]]:
                person = self.log.by_id[signature]["actor"]["person"]
                out.append(
                    {"how": "decision.signed", "person": person, "decision": decision["decision"]}
                )
        unique = {tuple(sorted(a.items())): a for a in out}
        return [unique[k] for k in sorted(unique)]


def _merge_files(data: Mapping[str, Any]) -> dict[str, Any]:
    """The files a merge recorded (spec section 6, "Merge files"): its `file` anchors at
    the merge commit, `recorded`; fewer than `changed_files`, `truncated`; no
    `changed_files`, `not_recorded`, with `files` null."""
    count = data.get("changed_files")
    if not isinstance(count, int) or isinstance(count, bool):
        return {"files": None, "files_state": "not_recorded", "changed_files": None}
    paths = sorted(
        {
            a["path"]
            for a in data["anchors"]
            if isinstance(a, Mapping)
            and a.get("kind") == "file"
            and a.get("repo") == data["repo"]
            and a.get("commit") == data.get("merge_commit")
        }
    )
    state = "recorded" if len(paths) >= count else "truncated"
    return {"files": paths, "files_state": state, "changed_files": count}


def _anchored(
    anchor: Any,
    merge: _Merge,
    commits: Collection[str],
    paths: Collection[str],
    tasks: Collection[str],
) -> bool:
    if not isinstance(anchor, Mapping):
        return False
    kind = anchor.get("kind")
    if kind == "task":
        return anchor.get("task") in tasks
    if anchor.get("repo") != merge.repo:
        return False
    if kind == "repo":
        return True
    if kind == "file":
        return anchor.get("path") in paths
    if kind == "pr":
        return anchor.get("number") == merge.number
    if kind == "commit":
        return anchor.get("sha") in commits
    return False


# -- summary --------------------------------------------------------------------------


def _summary(entries: Sequence[Mapping[str, Any]], log: _Log) -> dict[str, Any]:
    """Counts over the changes, and the answers to the usual questionnaire items."""
    total = len(entries)

    def count(test: Any) -> int:
        return sum(1 for e in entries if test(e))

    def has(kind: str, results: Collection[str] | None = None) -> Any:
        return lambda e: any(
            v["kind"] == kind and (results is None or v["result"] in results) for v in e["evidence"]
        )

    tools: dict[str, int] = {}
    for entry in entries:
        for tool in entry["tools"]:
            tools[tool] = tools.get(tool, 0) + 1
    approvers = sorted(
        {a["person"] for e in entries for a in e["approvals"] if "person" in a}
        | {f"forge:{a['reviewer']}" for e in entries for a in e["approvals"] if "reviewer" in a}
    )
    commits = [c for e in entries for c in e["commits"] if not c["merge"]]
    facts = {
        "changes": total,
        "repos": sorted({e["pr"]["repo"] for e in entries}),
        "with_task": count(lambda e: bool(e["tasks"])),
        "without_task": count(lambda e: not e["tasks"]),
        "with_agent_session": count(lambda e: bool(e["tools"])),
        "agent_tools": dict(sorted(tools.items())),
        "commits": len(commits),
        "commits_with_session": sum(1 for c in commits if c["sessions"]),
        "with_forge_approval": count(lambda e: any(a["how"] == "review" for a in e["approvals"])),
        "with_person_approval": count(lambda e: any("person" in a for a in e["approvals"])),
        "without_approval": count(lambda e: not e["approvals"]),
        "with_ci_success": count(has("ci", ("success",))),
        "with_ci_failure_only": count(lambda e: has("ci")(e) and not has("ci", ("success",))(e)),
        "with_tests": count(has("tests")),
        "with_analysis": count(has("analysis")),
        "gates_passed": count(
            lambda e: bool(e["gates"]) and all(g["result"] == "passed" for g in e["gates"])
        ),
        "gates_failed": count(lambda e: any(g["result"] != "passed" for g in e["gates"])),
        "without_gate": count(lambda e: not e["gates"]),
        "decisions": len({d["decision"] for e in entries for d in e["decisions"]}),
        "approvers": approvers,
        "merge_time_from_forge": count(lambda e: e["pr"]["merged_at_source"] == "forge"),
        "with_files_recorded": count(lambda e: e["files_state"] != "not_recorded"),
    }
    return {"facts": facts, "answers": _answers(facts, log)}


def _answers(facts: Mapping[str, Any], log: _Log) -> list[dict[str, str]]:
    n = facts["changes"]

    def of(part: int) -> str:
        return f"{part} of {n}"

    tools = ", ".join(f"{t} ({c})" for t, c in facts["agent_tools"].items()) or "none"
    approvers = ", ".join(facts["approvers"]) or "nobody"
    invalid = log.doc["invalid_by_authority"] if log.doc else []
    return [
        {
            "item": "review",
            "question": "How are changes reviewed?",
            "answer": (
                f"Every change is a pull request merged on the forge; {of(n)} are listed "
                f"here. {of(facts['with_forge_approval'])} have an approving review on the "
                f"forge. {of(facts['with_ci_success'])} have a successful CI run on their "
                f"commits, {of(facts['with_tests'])} recorded tests and "
                f"{of(facts['with_analysis'])} a static analysis. Gates evaluated "
                f"{of(n - facts['without_gate'])}: {of(facts['gates_passed'])} passed every "
                f"gate and {of(facts['gates_failed'])} failed one."
            ),
        },
        {
            "item": "ai_control",
            "question": "How are AI-generated changes controlled?",
            "answer": (
                f"{of(facts['with_agent_session'])} changes involve an agent session "
                f"(tools: {tools}). Each session works on a task a person created, and "
                f"{facts['commits_with_session']} of {facts['commits']} commits name their "
                "session in an Agatha-Session trailer. Agents propose tasks and decisions "
                "but cannot sign decisions, confirm tasks or change roles and keys: those "
                "events are valid only when a person signs them with a passkey. "
                f"{of(facts['with_task'])} changes belong to a task and "
                f"{of(facts['without_task'])} are changes without a task."
            ),
        },
        {
            "item": "approval",
            "question": "Who approves changes?",
            "answer": (
                f"Approvers in this period: {approvers}. {of(facts['with_person_approval'])} "
                "changes carry a person's approval in Agatha (the task's creation or a "
                "signature on a decision the task implements), "
                f"{of(facts['with_forge_approval'])} an approving review on the forge, and "
                f"{of(facts['without_approval'])} none. {facts['decisions']} decisions in "
                "force governed these changes; each lists who signed it."
            ),
        },
        {
            "item": "evidence",
            "question": "Where is evidence kept?",
            "answer": (
                "In the team's Agatha log: an append-only log of signed events (ed25519 for "
                "nodes and agents, passkeys for persons), "
                f"{len(log.events)} events when this report was computed, "
                f"{len(invalid)} of them stored but flagged invalid by authority. CI runs, "
                "reviews and analyses are recorded as evidence events that name the forge's "
                "run, review or commit, so each can be checked at its source; `agatha "
                "verify` recomputes the state from the log."
            ),
        },
    ]
