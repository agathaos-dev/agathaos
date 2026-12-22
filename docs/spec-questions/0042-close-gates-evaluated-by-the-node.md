# 0042. Close gates evaluated by the node: readings left open

- Status: Resolved
- Found in: phase 6, close gates evaluated by `agatha serve` (decision 0119)
- Proposed to the maintainer in Agatha (2026-10-26): decision
  `sha256:33de62110a86b3cd360043eff342f05d61e12c7f617311293ffc24fd277a2a53`
- Pinned by:
  - `core/tests/test_rules.py` (`test_a_close_evaluation_is_due_once_every_pr_of_a_task_is_merged`,
    `test_close_evaluations_name_the_merge_commit_of_the_pr_merged_last`,
    `test_close_gates_that_are_replaced_or_enforce_structural_rules_are_not_evaluated`);
  - `node/tests/test_close_gates.py`.

SPEC section 8: "`commit` is the commit evaluated. … `close` and `deploy` gates
are evaluated without a base". It does not say which commit a close gate's
evaluation of a task names. Nothing in SPEC says who evaluates a close gate,
or when.

## Ambiguities and the reading implemented

1. **The commit of a task's evaluation.**
   - Implemented: the merge commit of the task's PR whose `pr_merged` comes
     last in canonical order (`rules.close_commit`). Every node names the same
     commit, and a later merge changes it, so the task's PRs are part of the
     dispute inputs. A PR merged without a `merge_commit` is not named; a task
     with none is not evaluated.
   - Options: (a) as implemented, in spec 05 only; (b) SPEC section 8 says it;
     (c) the merge commit of the task's last PR by repository and number.
2. **`agatha gate eval --task`** evaluates at `--head`, or at the checkout's
   `HEAD`. A hand evaluation of a close gate therefore does not have the node's
   dispute inputs, so it never agrees or disputes with the node's evaluation.
   - Options: (a) as implemented; (b) without `--head`, a task target of a gate
     with evidence rules only is evaluated at `close_commit`.
3. **Structural rules on a close gate.** The node evaluates by itself only
   close gates whose rules in force are evidence rules. A structural rule needs
   a checkout and the scanner, and a task may span repositories. A gate with a
   structural rule is evaluated by hand (`agatha gate eval --task`).
4. **Waiting for CI.** A task waits while the node's last `ingest ci` saw a run
   still open on one of its PRs' commits. This state is node-local, in
   `node_ci_open`.
   - A run that stays open blocks the evaluation: one waiting for approval, or
     queued forever. It also holds the ingestion cursor back, as before.
   - A node that does not ingest does not wait: it evaluates once the merge
     syncs, and again when the evidence arrives.
5. **Re-runs of older runs.** A re-run keeps its run's `created_at`, so the
   serve loop does not list the re-run of a run older than its cursor.
   - Implemented: `agatha ingest ci --since DATE`, by hand.
   - Options: (a) as implemented; (b) each cycle also lists the runs of the
     commits of tasks whose close gate failed (`head_sha`); (c) each cycle
     re-lists a window of recent days.
6. **Several evaluators.** On a gate without `evaluators`, every node running
   `serve` evaluates. Two nodes that evaluate the same inputs before syncing
   both emit. Their evaluations agree, so the duplicate costs only an event. On
   agathaOS the gate names one evaluator.
7. **Same inputs, another outcome.** When the latest result comes from an
   evaluation with the same dispute inputs but another result or other
   violations, the node emits its own, which disputes it, and raises the
   signal. With the commit of item 1, that happens only when cores read the
   same evidence differently, for example across an upgrade.

## Proposed SPEC wording

- Item 1 (b), section 8, "Gate evaluations": "A `close` gate's evaluation of a
  task names the merge commit of the task's PR merged last (its `pr_merged`
  last in canonical order)."

## Proposed vectors

- Item 1 (b): a task whose two PRs merge in the opposite order of their
  numbers, and the commit of its close evaluation.

## Resolution

Answered by the maintainer on 2026-10-26: Agatha decision
`sha256:33de62110a86b3cd360043eff342f05d61e12c7f617311293ffc24fd277a2a53`,
alternative 3. That keeps the readings implemented, and each `serve` cycle also
lists the CI runs of the commits of tasks whose close gate failed, by
`head_sha`, so re-runs are ingested without `--since` (item 5 b). It was signed
in one batch with 0031 and 0032. Applied in phase 6 (decision 0120):

- **Which commits.** Core's `rules.close_rerun_commits` gives, for each close
  gate the node evaluates and each task not cancelled whose latest result for
  it is `failed`, the commits of the `ci` evidence at fault. The commits of a
  task whose result passed are never listed.
- **Each cycle.** `ingest ci` lists those commits' runs
  (`GET /repos/{owner}/{repo}/actions/runs?head_sha=…`) after its usual
  listing, as conditional requests. GitHub's documentation says a `304`
  answer to an authorized conditional request does not count against the
  primary rate limit, and the agathaOS repository showed it: the remaining
  count stayed at 4943.
- **The rate limit.** At most 50 commits per repository and cycle, taken in
  turn when there are more.
- **Ordering.** The completed attempts found this way are emitted after the
  usual batch, ordered by `run_started_at`: a re-run is newer than its run's
  creation date says. Runs still open join `node_ci_open`.
- **By hand.** `agatha ingest ci --since` stays, for runs that no failed
  result names.

Items 1 to 4, 6 and 7 stay as implemented and documented in spec 05.
