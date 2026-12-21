"""End to end: a return to a decision on a real git repository (decision record 0196).

Three pieces of work, A, B and C, are squash-merged into `main` of a repository and
recorded as deliveries of tasks implementing three signed decisions. A person returns
to A's decision from the node: one passkey prompt signs the return decision and the
task whose brief is the plan. An agent then runs the plan's commands in a clean
checkout, as the brief says: the branch it pushes has the tree of A's merge commit,
`main` is untouched (nothing resets or force-pushes), and each revert commit carries
the trailer of the session's `prepare-commit-msg` hook. Once the revert PR merges, the
graph shows B and C reverted by the return.
"""

import os
import re
import subprocess
from pathlib import Path

from nodekit import GIT_ENV, bare_remote, git
from test_decision_returns_api import World
from test_web_briefs import REPO

# Appends a session trailer, as `agatha hook git prepare-commit-msg` does for a session.
TRAILER = "Agatha-Session: sha256:" + "5" * 64
HOOK = f'#!/bin/sh\nprintf "\\n{TRAILER}\\n" >> "$1"\n'


class Repo:
    """A bare `origin` with `main`, and a working clone that merges work into it."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.origin = bare_remote(tmp_path / "api.git")
        self.work = tmp_path / "work"
        git(tmp_path, "clone", "-q", self.origin, "work")
        git(self.work, "symbolic-ref", "HEAD", "refs/heads/main")
        self.write("shared.txt", "one\ntwo\nthree\n")
        git(self.work, "add", ".")
        git(self.work, "commit", "-q", "-m", "Initial commit")
        git(self.work, "push", "-q", "origin", "HEAD:refs/heads/main")

    def write(self, name: str, text: str) -> None:
        (self.work / name).write_text(text)

    def branch(self, name: str, changes: dict[str, str]) -> None:
        """Two commits of work on a feature branch off `main`."""
        git(self.work, "switch", "-q", "-c", name, "main")
        for n, (path, text) in enumerate(changes.items()):
            self.write(path, text)
            git(self.work, "add", path)
            git(self.work, "commit", "-q", "-m", f"{name}: step {n}")
        git(self.work, "switch", "-q", "main")

    def squash(self, name: str, number: int, changes: dict[str, str]) -> str:
        """A squash merge of the branch: one commit with one parent on `main`."""
        self.branch(name, changes)
        git(self.work, "merge", "-q", "--squash", name)
        git(self.work, "commit", "-q", "-m", f"{name} (#{number})")
        return self.push()

    def merge(self, name: str, number: int, changes: dict[str, str]) -> str:
        """A merge commit of the branch: two parents."""
        self.branch(name, changes)
        git(self.work, "merge", "-q", "--no-ff", "-m", f"Merge {name} (#{number})", name)
        return self.push()

    def push(self) -> str:
        git(self.work, "push", "-q", "origin", "HEAD:refs/heads/main")
        return git(self.work, "rev-parse", "HEAD")

    def tree(self, rev: str, where: Path | None = None) -> str:
        return git(where or self.work, "rev-parse", f"{rev}^{{tree}}")

    def run_plan(self, plan: str) -> Path:
        """Run the plan's commands in a clean clone with a session's commit hook, as an
        agent session does; the clone."""
        checkout = self.tmp / "checkout"
        git(self.tmp, "clone", "-q", self.origin, "checkout")
        hook = checkout / ".git" / "hooks" / "prepare-commit-msg"
        hook.write_text(HOOK)
        hook.chmod(0o755)
        blocks = re.findall(r"```sh\n(.*?)```", plan, flags=re.DOTALL)
        assert len(blocks) == 1, plan  # one repository, one block of commands
        subprocess.run(
            ["sh", "-c", blocks[0]],
            cwd=checkout,
            env={**os.environ, **GIT_ENV},
            capture_output=True,
            text=True,
            check=True,
        )
        return checkout


def recorded(world: World, subject: str, number: int, merge_commit: str) -> tuple[str, str]:
    """A signed decision, a task implementing it, and its PR merged at `merge_commit`."""
    decision = world.decision(subject)
    world.signed("decision.signed", {"proposal": decision, "choice": 0})
    data = {"initiative": world.initiative, "title": f"Do {subject}", "implements": [decision]}
    task = world.signed("task.created", data)
    world.emit(
        "delivery.observed",
        {
            "kind": "pr_merged",
            "repo": REPO,
            "ref": number,
            "task": task,
            "merge_commit": merge_commit,
            "anchors": [{"kind": "pr", "repo": REPO, "number": number}],
        },
    )
    return decision, task


def returned(world: World, decision: str) -> tuple[str, str, str]:
    """Return to `decision` from the node, sign it with one passkey prompt; the return
    decision, its task, and the plan as the task's brief shows it to the agent."""
    response = world.back(decision)
    assert response.status_code == 201, response.text
    batch = response.json()["batch"]
    signing = world.sign_batch(batch)
    assert signing.status_code == 201, signing.text
    back, _, task = batch
    brief = world.get(f"tasks/{task}", world.web)["brief"]
    assert brief["state"] == "available"
    return back, task, str(brief["text"])


def test_returning_to_a_decision_reverts_the_later_squash_merges(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    a = repo.squash("a", 1, {"shared.txt": "one\nTWO\nthree\n", "a.txt": "a\n"})
    b = repo.squash("b", 2, {"shared.txt": "one\nTWO\nTHREE\n", "b.txt": "b\n"})
    c = repo.squash("c", 3, {"b.txt": "b and c\n", "c.txt": "c\n"})
    world = World(tmp_path / "node")
    (decision_a, _), (decision_b, _), (decision_c, _) = (
        recorded(world, "A", 1, a),
        recorded(world, "B", 2, b),
        recorded(world, "C", 3, c),
    )

    back, task, plan = returned(world, decision_a)
    checkout = repo.run_plan(plan)

    # The branch the agent pushed is the code right after A's merge; main is untouched.
    name = f"agatha/return-{decision_a[7:15]}"
    assert repo.tree("HEAD", checkout) == repo.tree(a)
    assert repo.tree(f"origin/{name}", checkout) == repo.tree(a)
    assert git(checkout, "rev-parse", "origin/main") == c
    log = git(checkout, "log", "--format=%B%x00", "origin/main..HEAD").split("\0")
    messages = [m.strip() for m in log if m.strip()]
    assert [m.splitlines()[0] for m in messages] == ['Revert "b (#2)"', 'Revert "c (#3)"']
    assert all(m.endswith(TRAILER) for m in messages)
    assert f"This reverts commit {c}." in messages[1]

    # A person merges the revert PR: B and C are reverted by the return, A is not.
    head = git(checkout, "rev-parse", "HEAD")
    world.emit(
        "delivery.observed",
        {
            "kind": "pr_merged",
            "repo": REPO,
            "ref": 4,
            "task": task,
            "merge_commit": head,
            "anchors": [{"kind": "pr", "repo": REPO, "number": 4}],
        },
    )
    graph = world.get("decision-graph")
    nodes = {d["id"]: d for d in graph["decisions"]}
    assert nodes[back]["returns_to"] == decision_a
    assert nodes[back]["implementation"] == "done"
    assert (nodes[decision_b]["reverted_by"], nodes[decision_c]["reverted_by"]) == ([back], [back])
    assert nodes[decision_a]["reverted_by"] == []
    assert [e for e in graph["edges"] if e["from"] == back] == [
        {"from": back, "to": decision_a, "kind": "returns_to"},
        {"from": back, "to": decision_b, "kind": "reverts"},
        {"from": back, "to": decision_c, "kind": "reverts"},
    ]


def test_a_merge_commit_is_reverted_against_its_first_parent(tmp_path: Path) -> None:
    repo = Repo(tmp_path)
    a = repo.squash("a", 1, {"shared.txt": "one\nTWO\nthree\n", "a.txt": "a\n"})
    b = repo.merge("b", 2, {"shared.txt": "one\nTWO\nTHREE\n", "b.txt": "b\n"})
    assert len(git(repo.work, "rev-list", "--parents", "-n", "1", b).split()) == 3
    world = World(tmp_path / "node")
    (decision_a, _), _ = recorded(world, "A", 1, a), recorded(world, "B", 2, b)

    _, _, plan = returned(world, decision_a)
    checkout = repo.run_plan(plan)

    assert repo.tree("HEAD", checkout) == repo.tree(a)
    assert git(checkout, "rev-parse", "origin/main") == b
