# 0005. Ingestion gaps: closed PRs, several sessions per commit, CI evidence

- Status: Resolved by the maintainer on 2026-10-22: all four parts adopted.
- Found in: phase 2 (ingestion)
- Pinned by: `node/tests/test_ingest.py`, `docs/decisions/0033-ingestion-conventions.md`

## Ambiguities and the conservative reading implemented

1. **PR closed without merge.** `delivery.kind` has no `pr_closed`. A PR seen open
   (`pr_opened`) and later closed without merge stays `open` in the projection, so
   its task never reaches `done`. Implemented: a PR first seen already closed
   without merge is not emitted; one closed after `pr_opened` keeps the task
   `in_review` until a person cancels or the projection learns closures.
2. **Several `Agatha-Session` trailers in one commit** (squash merges). The
   projection reads one `session` per delivery. Implemented: `session` is the
   first known trailer, `sessions` lists all; the other sessions' tasks are not
   linked by that commit.
3. **CI evidence and tasks.** `evidence.recorded(kind=ci)` links to a task only
   through `data.task` or `data.session`. Implemented: CI evidence carries the
   commit anchor and no task, so it does not appear under a task's evidence.
   The node does not compute PR-to-task links itself (docs/ARCHITECTURE.md, invariant 1).
4. **Dedupe fields on evidence.** The catalog gives `evidence.recorded` no
   `repo`/`ref`. Implemented: extra `repo` and `ref` (`<run id>/<attempt>`) fields
   so the (kind, repo, ref) check of `docs/specs/02-node.md` applies.

## Proposed SPEC wording

Add `pr_closed` to `enums["delivery.kind"]` and, in the projection conventions,
"a PR closed without merge does not count among a task's PRs". Add to the
projection conventions: "a commit delivery may carry `sessions`; each session's
task is referenced", and "evidence anchored to a commit is listed under the
tasks of the PRs containing that commit".

## Proposed vectors

A projection vector where a task has one merged PR and one PR closed without
merge, and is `done`; one where a squash commit carries trailers of two tasks.

## Resolution

Resolved by the maintainer on 2026-10-22: adopt all four parts.

1. `pr_closed` is in `enums["delivery.kind"]`; a PR closed without merge does not
   count among its task's PRs (SPEC appendix A). Ingestion emits it for a PR seen
   open and then closed without merge.
2. A commit delivery may carry `sessions`; each session's task is referenced.
   Ingestion now defers a commit until every trailer session is known, so no
   entry dangles.
3. Evidence anchored to a commit is listed under the tasks of the PRs containing
   that commit.
4. `repo` and `ref` on `evidence.recorded` are documented in appendix A and typed
   in core's models.

New projection vectors: `pr_closed_without_merge`, `squash_commit_two_tasks`
and `ci_evidence_under_pr_tasks` (decision 0040).
