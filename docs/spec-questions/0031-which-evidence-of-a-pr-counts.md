# 0031. Which evidence of a PR counts: its merge commit, earlier commits, evidence on the task alone

- Status: Resolved
- Found in: spec answers 3 (decision 0103), projecting the agathaOS log with
  agathaOS's signed rule `sha256:f67b23b0…` (`requires_evidence ci success`)
- Proposed to the maintainer in Agatha (phase 6, 2026-10-26): decision
  `sha256:e3b1c92574f6541f2c04df0d951cf2834e685e8e36fb1c1d27cee5978078be9b`
- Pinned by: `spec/vectors/projection/evidence_per_pr_and_workflow.json`,
  `core/tests/test_rules.py::test_on_a_task_the_rule_holds_on_each_of_its_prs_that_count`,
  `core/tests/test_rules.py::test_a_task_without_a_pr_that_counts_has_no_evidence_to_read`

Appendix A: an evidence rule holds on each PR of its target and reads the
evidence anchored to one of the PR's commits: its `commit` anchors and its
merge commit. Evidence recorded on a task alone, with `task` or `session` and
no commit of its PRs, is not read (decision 0103). Phase 6 configures a close
gate with f67b23b0; these points decide which tasks it lets close.

## Ambiguities and the reading implemented

1. **The merge commit.** CI runs on `main` after a merge (a push) are anchored
   to the merge commit, which is one of the PR's commits. A flaky run there
   fails the PR's task.
   - agathaOS: three done tasks (PRs #24 and #36) have a failed CI run on their
     merge commit as the latest of that workflow; a close gate on f67b23b0
     would reopen them until CI on `main` is re-run. They failed the previous
     reading too.
   - Implemented: the merge commit counts; what landed is checked.
   - Options: (a) as implemented; (b) only the PR's own commits, so CI on
     `main` is about `main`; (c) the merge commit's evidence replaces the PR's
     for a merged PR.
2. **Earlier commits.** The latest evidence of each workflow is read over all
   the PR's commits. A workflow that ran on an earlier commit and not on the
   head (path filters, or a temporary workflow such as agathaOS's "e2e
   diagnostics (temporary)") stays a group whose latest is that old run.
   - Implemented: every commit of the PR counts.
   - Options: (a) as implemented; (b) only the evidence on the PR's head (its
     last commit anchor) and merge commit; (c) as (a), with a rule field
     listing the workflows to ignore.
3. **Evidence on the task alone.** `agatha_record_evidence` records evidence on
   the agent's session, with file anchors and no commit; agents have recorded
   `ci` evidence with free-text results. A person's `review` or `manual`
   evidence on a task is recorded the same way. None of it is read by evidence
   rules, so `requires_evidence review approved` on a close gate cannot pass.
   - Implemented: not read (decision 0103).
   - Options: (a) as implemented; (b) read the evidence persons record on the
     task, never agents'; (c) read it for kinds other than `ci` and
     `analysis`.

## Proposed SPEC wording

- Appendix A, "Rules", after the option chosen for each item. Item 1 (b):
  "the PR's commits, without its merge commit". Item 2 (b): "the evidence on
  the PR's last commit and merge commit". Item 3 (b): "and the evidence a
  person recorded on the task".

## Proposed vectors

- Item 1: a merged PR with a green run on its head and a red one on its merge
  commit.
- Item 3: a close gate with `requires_evidence review approved` and a person's
  review recorded on the task.

## Resolution

Answered by the maintainer on 2026-10-26: Agatha decision
`sha256:e3b1c92574f6541f2c04df0d951cf2834e685e8e36fb1c1d27cee5978078be9b`,
alternative 0, "Keep the readings implemented" (items 1 a, 2 a and 3 a). It was
signed with one passkey assertion for a batch, together with 0032 and 0042.
Applied in phase 6 (decision 0120):

1. The merge commit counts: what landed is checked.
2. Every commit of the PR counts.
3. Evidence recorded on the task alone is not read.

SPEC appendix A, "Rules", now says that the PR's commits are all its `commit`
anchors and its merge commit, so evidence on an earlier commit and on the merge
commit (CI on the base branch after the merge) counts. Vector:
`evidence_merge_commit_and_cancelled_runs`. On agathaOS, the tasks of PRs #24,
#36 and #46 fail rule f67b23b0 on a red CI run on their merge commit until that
run is re-run.
