# 0032. The latest evidence of a workflow: ingestion order, and conclusions other than success and failure

- Status: Resolved
- Found in: spec answers 3 (decision 0103), projecting the agathaOS log with
  agathaOS's signed rule `sha256:f67b23b0…` (`requires_evidence ci success`)
- Proposed to the maintainer in Agatha (phase 6, 2026-10-26): decision
  `sha256:e7e7714b529a467d9304f92fd08d95c18a6925fd7350c56a77e1c354488db1a9`
- Pinned by: `node/tests/test_ingest.py::test_ci_runs_are_emitted_oldest_first`,
  `core/tests/test_rules.py::test_requires_evidence_reads_the_latest_of_each_workflow`

Appendix A: on each PR, the latest evidence of each `(repo, workflow)`, in
canonical order, must have the rule's result. Ingested CI evidence has the
run's conclusion as its result; the agathaOS log has `success`, `failure` and
`cancelled`.

## Ambiguities and the reading implemented

1. **Evidence ingested out of order.** Until spec answers 3, `agatha ingest ci`
   emitted the runs of one batch in the API's order, newest first, so in
   canonical order an older run of a batch comes after a newer one. On PR #42,
   the Agatha gate run cancelled by a newer push (13:43:54) was ingested after
   the run that replaced it (13:44:14, success), and it is now the latest of
   that workflow: a close gate on f67b23b0 fails the task.
   - Implemented: new batches are emitted oldest first (decision 0103); the
     evidence already in the log keeps its order.
   - Options: (a) as implemented; the task is fixed by re-running the workflow;
     (b) order a workflow's CI evidence by its `ref` (`<run id>/<attempt>`), a
     GitHub convention, instead of canonical order; (c) record the run's
     creation time in the evidence and order by it.
2. **`cancelled` and other conclusions.** A run cancelled by a newer push is
   followed by that push's run, but a run cancelled by hand, or whose
   successor never ran, stays the latest. Under "every check green", a
   workflow whose latest run is `cancelled` (or another conclusion that says
   nothing about the code) blocks.
   - Implemented: any result other than the rule's fails.
   - Options: (a) as implemented; (b) skip evidence whose result is
     `cancelled` when reading the latest of a workflow; (c) let `result` be a
     list of accepted results.

## Proposed SPEC wording

- Item 1 (b), appendix A: "The CI evidence of a workflow is ordered by the run
  and attempt of its `ref`, then canonical order."
- Item 2 (b), appendix A: "Evidence whose result is `cancelled` is not read."

## Proposed vectors

- Item 1: two runs of one workflow emitted newest first.
- Item 2: a green run followed by a cancelled one on the same PR.

## Resolution

Answered by the maintainer on 2026-10-26: Agatha decision
`sha256:e7e7714b529a467d9304f92fd08d95c18a6925fd7350c56a77e1c354488db1a9`,
alternative 1 (items 1 a and 2 b). It was signed in one batch with 0031 and
0042. Applied in phase 6 (decision 0120):

1. Canonical order decides the latest evidence. New batches are ingested oldest
   first, and evidence already in the log keeps its order.
2. `requires_evidence` does not read evidence whose result is `cancelled` when
   it takes the latest of a workflow. A group whose evidence is all `cancelled`
   is no group, and a rule naming that workflow fails with `missing`. Other
   conclusions (`timed_out`, `skipped`, ...) still fail when they are not the
   rule's result.

SPEC appendix A, "Rules", says so; `agatha_core.rules` implements it. Vector:
`evidence_merge_commit_and_cancelled_runs`, a green run followed by a cancelled
one on the same PR, which passes. On agathaOS, the task of PR #42 now passes
rule f67b23b0.
