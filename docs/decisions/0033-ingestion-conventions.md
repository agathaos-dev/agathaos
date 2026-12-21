# 0033. Ingestion payloads, idempotence and deferral

- Status: Accepted
- Date: 2026-10-22
- Source: phase 2 worker session (MVP run authorized by Luis Fuentes); listed in the phase 2 report for review

## Context

`docs/specs/02-node.md` asks for idempotent ingestion "with a cursor per source"
and "a check for an existing event with the same (kind, repo, ref)". The
projection's payload conventions (`docs/specs/01-core.md`,
`docs/spec-questions/0004`, item 8) say how deliveries link commits, PRs, tasks
and deployments. A delivery whose `session` is not in its causal history is
invalid by authority (`reference_unknown`).

## Decision

- System actors: `source` is `git` (local commits), `github` (PRs and commits
  read from the API), `github-actions` (CI) and `deploy`.
- Only commits carrying an `Agatha-Session` trailer become
  `delivery.observed(commit)`; `session` is the first trailer naming a session
  the node knows, `sessions` lists all trailers when there are several. Trailers
  of API commit messages are parsed with `git interpret-trailers --parse`, the
  same rules as `git log --format=%(trailers)` for local commits.
- A trailer naming a session the node does not know yet is deferred (table
  `node_deferred`) and retried on every run; it is never emitted dangling.
- PRs: `pr_opened` once per PR, `pr_merged` once when merged, both with a `pr`
  anchor and a commit anchor per PR commit; `pr_merged` adds `merge_commit` and
  its anchor. A PR first seen closed without merge is not emitted.
- CI: `evidence.recorded(kind=ci)` for completed runs only, `result` = the run's
  `conclusion`, refs `{kind: ci, provider: github-actions, run}` and the head
  commit, plus `repo`, `ref` = `<run id>/<attempt>` and `workflow`.
- Deployments: `ref` = `<env>:<sha>`, anchors for the deployed commit and every
  known `merge_commit` of a merged PR of that repo that is its ancestor in the
  local clone; `env` and `commit` fields.
- Idempotence: before emitting, look for a stored valid or pending
  `delivery.observed` or `evidence.recorded` with the same
  (type, kind, repo, ref), from any node. Cursors (`node_cursors`) only bound
  reads: local refs at the last walk, the newest PR `updated_at`, the oldest
  unfinished run's `created_at`, and ETags for conditional requests.
- Ingestion refuses to run until the node key is registered, so it never
  stores events that would be invalid.

## Alternatives considered

- Emitting every commit: many events that link nothing; deployments use PR merge
  commits, not commit deliveries.
- Cursor only (no existence check): two nodes or a reset cursor would duplicate facts.
- Emitting a trailer with an unknown session: the delivery would be invalid by
  authority forever, since events are never rewritten.

## Consequences

Two nodes ingesting the same PR at the same time, before syncing, can both emit
it; the projection keys PRs by (repo, number), so state is unaffected. Open
points are in `docs/spec-questions/0005-ingestion-gaps.md`.
