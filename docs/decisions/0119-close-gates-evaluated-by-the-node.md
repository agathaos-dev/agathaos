# 0119. Close gates evaluated by the node

- Status: Accepted
- Date: 2026-10-26
- Source: Agatha session `sha256:2cb555b2…` on task "Close gates evaluated
  automatically" (`sha256:3157e248…`), which implements Agatha decision
  `sha256:bead1b8f…` (alternative 0: configure agathaOS's close gate once a
  node evaluates close gates by itself). Answers spec question 0026, item 4,
  as its proposal read. No event format change. Readings: spec question 0042,
  resolved with decision 0120.

## Context

A task is `done` only when every close gate not replaced has a `passed` result
for it (SPEC appendix A, "Task state"). Until now only `agatha gate eval`
evaluated a gate, by hand. A close gate configured on agathaOS would have moved
every done task back to `in_review`, and every merge after it would have waited
for someone to run the command.

## Decision

- **Who.** `agatha serve` evaluates, after every sync, the close gates whose
  results its key sets: gates not replaced, with no `evaluators` and not
  `strict`, or with this node's key among the `evaluators`. It evaluates as its
  node's `system` actor (`source: gate`). On the maintainer's node that is `n_example_mac`,
  key `k_example_mac`. A node that could only dispute a gate's results, or whose
  evaluations a strict gate refuses, evaluates nothing.
- **What.** Close gates whose rules in force are all evidence rules
  (`requires_evidence`, `threshold`, or a kind core does not know, which fails
  with `unknown_kind`). A close gate with a structural rule needs a checkout
  and the scanner at one commit, so it is still evaluated by hand.
- **Which tasks.** Every task not cancelled whose PRs that count are all
  merged, done or not: a gate configured later is evaluated for the tasks
  already done (a backfill), so those that pass stay done.
- **When CI is in.** `ingest ci` keeps, in the node table `node_ci_open`, the
  commits of the runs it saw still open. A task with an open run on one of its
  PRs' commits (merge commit included) waits: its evidence is not in the log
  yet. A node that does not ingest does not wait. After a merge, the next
  ingest cycle that finds the runs on the merge commit completed evaluates the
  gate.
- **The commit.** The merge commit of the task's PR whose `pr_merged` comes
  last in canonical order (`rules.close_commit`). Every node names the same
  commit, and a new merge changes it, so the evaluation's dispute inputs change
  with the task's PRs.
- **Only when inputs change.** Core computes the evaluations due
  (`rules.close_evaluations_due`). An evaluation is not due when the target's
  latest result for the gate comes from an evaluation with the same dispute
  inputs (gate, task, commit, rule versions, evidence read) and the same result
  and violations. New CI evidence, a new merge or another rule in force makes
  it due again. Nothing is emitted on a sync where nothing changed.
- **Disputes.** After emitting, the node raises the signals of open disputes,
  as `gate eval` does.
- **Re-runs.** A re-run keeps its run's `created_at`. GitHub's run 40312645855
  shows the same `created_at` on attempts 1 and 2. A re-run of a run older
  than the ingestion cursor is therefore not listed by creation. Each cycle
  also lists by commit the runs behind failed close-gate results (decision
  0120, spec question 0042 item 5 b). `agatha ingest ci --since DATE` lists
  runs from a date, ignoring the cursor. The test fixture transport now applies
  the `created` filter of the documented API.
- **`task_basis`** lists only the close gates not replaced, as the projection
  counts them.

## Alternatives considered

- **Evaluate in the Action, after the merge.** The Action runs on
  `pull_request`. A close gate needs the CI runs on the merge commit, which
  finish after the Action, and a `push` workflow would need the log deploy key
  on every push to `main`.
- **Evaluate at every sync, whatever changed.** It would add one evaluation
  per task and per minute to the log.
- **The PR head as the commit, or the last PR by number.** The head of a PR is
  not in the State, and the last PR by number does not change when a PR of
  another repository merges later. Then two evaluations of the same inputs
  could read different PRs and dispute each other.
- **Wait for one ingest cycle after the merge instead of open runs.** The run
  on the merge commit can take longer than one cycle. Open runs say exactly
  what is missing.
- **Re-list recent runs at every cycle to catch re-runs.** It costs pages of
  runs every five minutes for every repository. Listing the commits of failed
  results by `head_sha` (decision 0120) costs one conditional request per
  commit, mostly answered `304`.

## Consequences

- Projected read-only with this branch, the agathaOS log of 2026-10-26 (867
  events, before the answers of decision 0120) gave 35 close evaluations due
  under a close gate on f67b23b0 with evaluator `k_example_mac`: 30 pass, 5 fail.
  #24, #36 (two tasks) and #46 fail on a red CI run on their merge commit, and
  #42 on a cancelled Agatha gate run. With the answers to spec questions 0031
  and 0032, #42 passes (decision 0120).
- A configured close gate needs `agatha serve` running on an evaluator's node.
  Until it has run, the new gate's tasks show `in_review`.
- `agatha gate eval --task` still evaluates at `--head` or the checkout's
  `HEAD`, so its evaluations are not comparable with the node's (spec question
  0042).
