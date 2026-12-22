# 0120. The evidence of a PR, cancelled runs, and re-runs of a failed close gate

- Status: Accepted
- Date: 2026-10-26
- Source: the maintainer's answers of 2026-10-26, one batch passkey signature, to
  spec questions 0031 (Agatha decision `sha256:e3b1c925…`, alternative 0), 0032
  (`sha256:e7e7714b…`, alternative 1) and 0042 (`sha256:33de6211…`, alternative
  3). Agatha session on task "Close gates evaluated automatically"
  (`sha256:3157e248…`).

## Context

Decision 0119 made `agatha serve` evaluate close gates. Before agathaOS
configures its close gate on rule f67b23b0 (`requires_evidence ci success`),
three readings decided which tasks it lets close:

- which commits of a PR the rule reads (0031);
- how a `cancelled` run counts (0032);
- how a re-run of an old run reaches the log, since a re-run keeps its run's
  `created_at` and the ingestion cursor lists by creation (0042, item 5).

## Decision

- **The PR's commits.** An evidence rule reads the evidence on all the PR's
  `commit` anchors and on its merge commit. A failed CI run on the merge commit
  (CI on `main` after the merge) fails the task, and so does a workflow whose
  latest run is on an earlier commit. Evidence recorded on a task alone is not
  read. This was the reading implemented. SPEC appendix A now says it
  explicitly.
- **`cancelled` is not read.** `requires_evidence` takes, for each `(repo,
  workflow)`, the latest evidence whose result is not `cancelled`.
  - A group whose evidence is all `cancelled` is no group, and a rule that names
    that workflow fails with `missing`.
  - Canonical order still decides the latest.
  - Other conclusions (`timed_out`, `skipped`, ...) fail unless they are the
    rule's result.
  - This changes SPEC appendix A and `agatha_core.rules`, with the vector
    `evidence_merge_commit_and_cancelled_runs`. The vector also pins the merge
    commit and earlier commit readings. No catalog change; the other vectors
    are unchanged.
- **Re-runs reach the log.** Each `ingest ci` (the serve cycle, and the
  command) also lists, by `head_sha`, the runs of the commits at fault in this
  node's failed close-gate results. Core's `rules.close_rerun_commits` gives
  them: for each close gate the node evaluates and each task not cancelled
  whose latest result is `failed`, the commits of the `ci` evidence with reason
  `result`.
  - **Never for tasks that passed.** Their commits are not listed.
  - **Conditional requests.** An unchanged listing is answered `304`, which
    GitHub documents as free for an authorized client. On
    `agathaos-dev/agathaos`, a repeat with `If-None-Match` got `304`, and the
    remaining rate limit stayed at 4943.
  - **A cap.** At most 50 commits per repository and cycle, taken in turn when
    there are more. The ETags are kept with the others in `node_cursors`.
  - **Ordering.** Completed attempts found this way are emitted after the
    cycle's usual batch, by `run_started_at`: a re-run is the newest attempt
    though its run is old. Open ones join `node_ci_open`, so the task waits.
- `agatha ingest ci --since DATE` stays, for runs no failed result names.

## Alternatives considered

The other alternatives of the three decisions, as their rationales gave them:

- **The merge commit replacing the PR's evidence, or the PR's head only.**
  Either changes which tasks close on agathaOS. "Head only" needs a PR head
  that the State does not keep.
- **Order by `<run id>/<attempt>`.** It relies on run ids increasing, which
  GitHub does not document.
- **A list of accepted results on the rule.** A catalog change, and a new rule
  version for agathaOS to sign.
- **Re-listing a window of recent days at every cycle.** It costs pages of runs
  for every repository even when nothing failed.

## Consequences

- Projected read-only on 2026-10-26 (888 events), a close gate on f67b23b0 with
  evaluator `k_example_mac` gives 36 evaluations: 32 pass and 4 fail. The four are
  the tasks of #24, #36 (two tasks) and #46, each on a red CI run on its merge
  commit (runs 40018428296, 40116404576 and 40310594935).
- #42 passes now that its cancelled Agatha gate run is not read.
- Once the gate is configured, the maintainer's node lists those three commits' runs every
  five minutes, as three conditional requests. Re-running the runs on GitHub
  closes the tasks at the next cycle, if the re-runs pass.
- An evaluation stored before this change that listed a `cancelled` evidence
  re-runs to another result. No evaluation in the agathaOS log reads evidence
  rules yet.
