# 0117. Code-overlap dependencies, by file for now

- Status: Accepted
- Date: 2026-10-26
- Source: Agatha session `sha256:cc4f935f…` on task "T6 Queues and dependencies"
  (`sha256:3ddeb8a8…`), phase 6 plan; for review in its PR. No event format
  change (`dependency.proposed` with `origin: code` was in the catalog).
  Readings left open: spec question 0041.

## Context

Spec 06: "if two tasks in different people's queues have anchors on the same
symbols, emit `dependency.proposed` with `origin: code`. Never reassign." The
code index gives symbols at a commit, but tasks record files: the `file`
anchors of their sessions' attempts and steps, and the commits of their pull
requests. Nothing proposed such dependencies yet.

## Decision

- **Overlap is by file** for now; symbols come once tasks record them
  (`agatha_node.planning`). A task touches the files of the `file` anchors of
  its sessions' `step.recorded` and `attempt.recorded`, and the files the
  commits of its pull requests change (`prs.<key>.commits`), read from the local
  clones of the team's linked repositories with `git diff-tree`; a commit
  missing there is skipped. Each file keeps the first commit it was seen at.
- **Pairs.** Two tasks of the confirmed queues of two different people, both
  open, in progress, blocked or in review, that touch a file in common. The
  task further along waits less: in review, then in progress, then the rest;
  among equals the older. The other one is `from` (it waits for `to`).
- **Who proposes.** Only the node of the person whose queue holds `from`, so a
  pair has one proposer. Once per pair: never again once any dependency between
  the two tasks exists in either direction, whatever became of it (confirmed,
  withdrawn, dismissed).
- **What it carries.** `origin: code` and, as anchors, the shared files (at most
  20, sorted), each at the commit each task saw it. Nothing is reassigned: the
  deciders of the `from` task's initiative confirm or dismiss it in the inbox.
- **When.** `serve` after every sync (`serve.plan_all`), and
  `agatha dependency overlaps`.

## Alternatives considered

- Symbols through the code index now: no task records symbols yet, and indexing
  every PR for this alone is the scanner's job of phase 5's gates.
- Every node proposing every pair: duplicates from two nodes.
- Proposing again after a dismissal when new files overlap: the person said no
  to this pair; a person can still propose it by hand.

## Consequences

- Two tasks touching different parts of one file are proposed as dependent;
  a decider dismisses the proposal, and the node never proposes that pair again.
- A node without the clone of a PR's repository sees only the files its tasks'
  sessions recorded.
- Moving to symbols later changes the node only: `dependency.proposed` already
  carries any anchors.
