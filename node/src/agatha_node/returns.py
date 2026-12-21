"""Return to a decision: the revert plan, and the drafts a person signs to start it.

Decisions 2b48a131, 1b7ac920 and fc58f2d8 (decision record 0196). A return undoes
every merge after a decision's point, newest first; the decision's own work stays.
Core says which merges those are (`agatha_core.decision_graph.after`, record 0195);
this module only words them as a plan and drafts the events:

- a `decision.proposed` by the person, with `returns_to` naming the decision and a
  `commit` and a `pr` anchor per merge to revert, newest first;
- its `decision.signed`, choice 0, the only alternative;
- a `task.created` implementing it, whose brief is the plan.

The person signs the three with one passkey prompt, through the drafts and batch
path (`agatha_node.batch`). An agent session then runs the plan on a branch and
opens a pull request that a person merges through the merge gate: nothing here
reverts, pushes, force-pushes or resets. Agents never draft a return (CLAUDE.md,
invariant 5): only this person route does, and the emitter refuses `returns_to`.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from agatha_core import decision_graph
from agatha_core.catalog import CATALOG
from agatha_core.projection import holders
from agatha_core.task_view import CREATE_TASK, initiative_actions
from agatha_core.utc import format_utc

from agatha_node import drafts
from agatha_node.team import TeamNode

NOTHING_AFTER = "nothing_after"
SIGNED = "decision.signed"
PROPOSED = "decision.proposed"
SHORT = 8


class NothingAfter(ValueError):
    """No merge with a merge commit after the decision's point: nothing to revert."""

    def __init__(self, decision: str, unrevertable: list[Mapping[str, Any]]) -> None:
        self.decision = decision
        self.reason = NOTHING_AFTER
        message = f"nothing was merged after the point of decision {short(decision)}"
        if unrevertable:
            prs = ", ".join(f"PR {e['number']}" for e in unrevertable)
            message += f" that can be reverted ({prs}: no merge commit recorded)"
        super().__init__(message)


class ReturnRefused(Exception):
    """A return this person cannot draft; `status` is the HTTP status to answer."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def short(event_id: str) -> str:
    return event_id.removeprefix("sha256:")[:SHORT]


def branch(decision_id: str) -> str:
    return f"agatha/return-{short(decision_id)}"


def title(decision_id: str, subject: str) -> str:
    return f"Return to decision {short(decision_id)}: {subject}"


def plan(graph: Mapping[str, Any], decision_id: str) -> dict[str, Any]:
    """The return plan of `decision_id` in `graph` (`decision_graph.compute`): the
    merges after its point, newest first, the decisions and tasks they belong to, those
    that cannot be reverted, the initiative its task goes to by default (the decision's
    first) and the plan as Markdown. Raises UnknownDecision, NoPoint or NothingAfter."""
    after = decision_graph.after(graph, decision_id)
    if not after["merges"]:
        raise NothingAfter(decision_id, after["unrevertable"])
    node = next(d for d in graph["decisions"] if d["id"] == decision_id)
    later = [*after["merges"], *after["unrevertable"]]
    nodes = {d["id"]: d for d in graph["decisions"]}
    named = list(dict.fromkeys(d for e in later for d in e["decisions"]))
    tasks = list(dict.fromkeys(t for e in later for t in e["tasks"]))
    return {
        "decision": decision_id,
        "subject": node["subject"],
        "point": after["point"],
        "merges": after["merges"],
        "unrevertable": after["unrevertable"],
        "decisions": {
            d: {"subject": nodes[d]["subject"], "state": nodes[d]["state"]} for d in named
        },
        "tasks": {t: graph["tasks"][t] for t in tasks if t in graph["tasks"]},
        "initiative": node["initiatives"][0] if node["initiatives"] else None,
        "title": title(decision_id, node["subject"]),
        "plan": text(node, after, graph),
    }


def _cell(value: str) -> str:
    """Text for a Markdown table cell: one line, pipes escaped."""
    return " ".join(value.split()).replace("|", "\\|")


def _pr(entry: Mapping[str, Any]) -> str:
    return f"{entry['repo']}#{entry['number']}"


def _work(entry: Mapping[str, Any], graph: Mapping[str, Any]) -> tuple[str, str]:
    """The tasks and decisions of a merge, as table cells."""
    tasks = graph["tasks"]
    subjects = {d["id"]: d["subject"] for d in graph["decisions"]}
    task_cell = "; ".join(_cell(tasks[t]["title"]) for t in entry["tasks"] if t in tasks)
    decision_cell = "; ".join(
        f"`{short(d)}` {_cell(subjects[d])}" for d in entry["decisions"] if d in subjects
    )
    return task_cell or "(no task)", decision_cell or "—"


def text(node: Mapping[str, Any], after: Mapping[str, Any], graph: Mapping[str, Any]) -> str:
    """The plan as Markdown: what is reverted and the exact commands, per repository."""
    decision_id, subject = node["id"], node["subject"]
    point = after["point"]
    at = f"`{_pr(point)}`, merged {format_utc(point['merged_at'])}"
    if point["merge_commit"] is not None:
        at += f" (merge commit `{point['merge_commit']}`)"
    lines = [
        f"# {title(decision_id, subject)}",
        "",
        f"Return the code to how it was right after decision `{short(decision_id)}` "
        f"({subject}) took effect. Its point is {at}. Every merge after it on the default "
        "branch is reverted, newest first, on a branch, and goes back through a pull "
        "request; the decision's own work stays. History is never rewritten: do not "
        "force-push, reset or rebase the default branch.",
        "",
        "## Merges to revert, newest first",
        "",
        "| PR | Merge commit | Merged | Tasks | Decisions |",
        "| --- | --- | --- | --- | --- |",
    ]
    for entry in after["merges"]:
        tasks, decisions = _work(entry, graph)
        lines.append(
            f"| {_pr(entry)} | `{entry['merge_commit']}` | {format_utc(entry['merged_at'])} "
            f"| {tasks} | {decisions} |"
        )
    if after["unrevertable"]:
        lines += [
            "",
            "## Not reverted",
            "",
            "These merges came after the point but were recorded without a merge commit, "
            "so this plan cannot revert them. If one of them must be undone too, raise a "
            "signal.",
            "",
        ]
        for entry in after["unrevertable"]:
            tasks, _ = _work(entry, graph)
            lines.append(f"- {_pr(entry)}, merged {format_utc(entry['merged_at'])}: {tasks}")
    repos = list(dict.fromkeys(entry["repo"] for entry in after["merges"]))
    name = branch(decision_id)
    lines += [
        "",
        "## Steps",
        "",
        "1. Start an Agatha session on this task (`agatha_start_session`) before the first "
        "commit, so that each revert commit carries its `Agatha-Session` trailer.",
    ]
    for n, repo in enumerate(repos, start=2):
        lines += [
            f"{n}. In a clean checkout of `{repo}`, run:",
            "",
            "```sh",
            "set -e",
            "git fetch origin",
            "git remote set-head origin --auto",
            f'git switch -c {name} "$(git symbolic-ref --short refs/remotes/origin/HEAD)"',
            "revert() {  # a merge commit (two parents) is reverted against its first parent",
            '  if git rev-parse --verify --quiet "$1^2" >/dev/null; then',
            '    git revert --no-edit -m 1 "$1"',
            "  else",
            '    git revert --no-edit "$1"',
            "  fi",
            "}",
            *(
                f"revert {entry['merge_commit']}  # {_pr(entry)}"
                for entry in after["merges"]
                if entry["repo"] == repo
            ),
            f"git push -u origin {name}",
            "```",
            "",
        ]
    n = len(repos) + 2
    lines += [
        f"{n}. Open a pull request from `{name}` to the default branch of each repository, "
        f'titled "{title(decision_id, subject)}", listing the PRs it reverts. A person '
        "merges it through the merge gate; do not merge it yourself.",
        "",
        "On a conflict, stop and raise a signal (`agatha_raise_signal`) naming the merge "
        "that conflicts; do not resolve it by dropping later work. If a merge listed here "
        "is not on the default branch, stop and raise a signal too.",
    ]
    return "\n".join(lines) + "\n"


def check_roles(doc: Mapping[str, Any], person: str, initiative: str) -> None:
    """ReturnRefused unless `person` may sign the return and create its task: `decider`
    in the team (a return reverts work of every scope) and `dev` in the initiative."""
    if person not in holders(doc["roles"], CATALOG.types[SIGNED].roles, "team"):
        raise ReturnRefused(403, f"a return needs decider in the team; {person} does not hold it")
    if person not in holders(doc["roles"], CATALOG.types[CREATE_TASK].roles, initiative):
        raise ReturnRefused(
            403, f"a return needs dev in its task's initiative; {person} does not hold it"
        )
    if CREATE_TASK not in initiative_actions(doc, initiative, person):
        state = doc["initiatives"][initiative]["state"]
        raise ReturnRefused(
            409, f"no task can be created in initiative {short(initiative)} (it is {state})"
        )


def draft(
    node: TeamNode,
    doc: Mapping[str, Any],
    person: str,
    decision_id: str,
    initiative: str | None = None,
) -> tuple[dict[str, Any], list[drafts.Draft]]:
    """The plan and the three drafts of a return to `decision_id` by `person`, in
    signing order; their task goes to `initiative`, by default the decision's first.
    Raises UnknownDecision, NoPoint, NothingAfter or ReturnRefused."""
    graph = decision_graph.compute(doc, node.store.valid_events())
    shown = plan(graph, decision_id)
    initiative = initiative or shown["initiative"]
    if initiative is None:
        raise ReturnRefused(
            422,
            f"decision {short(decision_id)} has no task: pick the initiative of the return's task",
        )
    if initiative not in doc["initiatives"]:
        raise ReturnRefused(404, f"no initiative {short(initiative)} in this team")
    check_roles(doc, person, initiative)
    anchors: list[dict[str, Any]] = []
    for entry in shown["merges"]:
        anchors.append({"kind": "commit", "repo": entry["repo"], "sha": entry["merge_commit"]})
        anchors.append({"kind": "pr", "repo": entry["repo"], "number": entry["number"]})
    count = len(shown["merges"])
    merges = "merge" if count == 1 else f"{count} merges"
    proposal = {
        "subject": shown["title"],
        "alternatives": [f"Revert the {merges} after the point of decision {short(decision_id)}"],
        "recommended": 0,
        "scope": "team",
        "returns_to": decision_id,
        "anchors": anchors,
    }
    made: list[drafts.Draft] = []
    try:
        made.append(node.draft(PROPOSED, proposal, None, person, doc))
        back = made[0].id
        assert back is not None
        made.append(node.draft(SIGNED, {"proposal": back, "choice": 0}, None, person, doc))
        task = {"initiative": initiative, "title": shown["title"], "implements": [back]}
        made.append(node.draft(CREATE_TASK, task, shown["plan"], person, doc))
    except drafts.DraftError:
        for done in reversed(made):  # all three or none: the batch signs them together
            node.discard(done)
        raise
    return {**shown, "initiative": initiative}, made
