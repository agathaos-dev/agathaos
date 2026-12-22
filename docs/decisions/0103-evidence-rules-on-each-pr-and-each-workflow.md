# 0103. Evidence rules on each PR and each workflow

- Status: Accepted
- Date: 2026-10-25
- Source: the maintainer's answers of 2026-10-24 to spec questions 0019 (items 1,
  2, 3 and 7) and 0026 (item 3); Agatha session on task "Spec answers 3:
  evidence rules and SARIF"
  (`sha256:f72fdfc12c964f421fa40176b1b678f9b33c0a1cf90dd82a9ea681924811d746`)

## Context

`requires_evidence` read the latest evidence of its kind among the target's
evidence. For a task, that evidence spanned all its PRs, in every repository,
and the evidence recorded on the task itself (with `task` or `session`). CI
evidence is one `evidence.recorded` per workflow run, so with several
workflows the run ingested last decided, whatever the others said. agathaOS
runs three workflows on each pull request (CI, CLA and Agatha gate), and its
signed rule `sha256:f67b23b0…` (`requires_evidence ci success`) waits for a
close gate (phase 6).

The answers: a task's rule holds on each of its PRs that count; the latest
evidence of each `(repo, workflow)` must have the result, and an optional
`workflow` on the rule narrows it; f67b23b0 then means "every check green"
with no new signature; a PR without evidence fails with `missing`.

The agathaOS log, projected read-only, has five `ci` evidence events recorded
by agents with `agatha_record_evidence`, on their session, without repo,
workflow or commit, and with free text as their result ("passed: PR #25 checks
cla, python, …").

## Decision

- **Each PR.** An evidence rule holds on each PR of its target: a PR target,
  or each PR of a task target that counts (open or merged, not closed without
  merge). On a PR it reads the evidence anchored to one of the PR's commits
  (its `commit` anchors and merge commit), as a PR target always did.
  `rules.target_prs` gives the PRs, `rules.pr_evidence` their evidence.
- **Evidence recorded on a task alone is not read.** Evidence with `task` or
  `session` but on none of the task's PR commits stays in
  `tasks.<id>.evidence`, and evidence rules do not read it. An agent's claim
  is not a CI run, and the five agent `ci` events above, as a group of their
  own, would fail every close gate of their tasks. A task without a PR that
  counts fails each evidence rule with `missing` and no anchor: nothing it
  could pass on (fail closed, 0019 item 7).
- **Each workflow.** On a PR, `requires_evidence` groups the evidence of its
  kind by `(repo, workflow)`; the latest of each group must have the result.
  With `workflow`, only that workflow's evidence is read.
- **Evidence without a workflow** (agents, or a node that did not record it)
  is a group of its own: an absent `repo` or `workflow` is a value, as for
  dispute inputs. Ingestion has recorded the run's workflow in `workflow`
  since phase 2 (`run.name`, the workflow's name in GitHub's REST API; the
  documented example has `name` `Build` for `.github/workflows/build.yml`), so
  every ingested CI evidence in the agathaOS log has one. f67b23b0 stays valid
  and signed, and now reads every workflow.
- **Violations.** `missing` on a PR is anchored to the PR (`pr` anchor), so a
  task's violations say which PR lacks evidence; a violation about an evidence
  keeps that evidence's anchors. Equal violations (stacked PRs share commits)
  are given once. `gate.evaluated.evidence` lists the latest evidence of every
  group on every PR, as decision 0100 defined it ("the ids the rules read").
  `threshold` holds on each PR too, on the latest analysis of its source.
- **Typing.** `evidence.recorded.workflow` is a non-empty string (SPEC section
  6). The rule's `workflow` is listed in the catalog's new `rules_optional`
  and typed by `models.rule_problem`. The projection shows `repo` and
  `workflow` on evidence documents (`PROJECTION_VERSION` 9).
- **Runs are ingested oldest first.** "Latest" is canonical order, and
  `agatha ingest ci` emitted runs in the order the API lists them, newest
  first: within one batch, the older run came last. On PR #42 the Agatha gate
  run cancelled by a newer push (13:43:54) was emitted after the run that
  replaced it (13:44:14). The node now sorts each batch's completed runs by
  creation time and id before emitting them. Evidence already in the log keeps
  its order (spec question 0032).
- **Evidence rules belong in close gates.** Spec 05 and the runbook say so: in
  a merge gate the Action evaluates them while CI is still running, so they
  fail with `missing` and dispute their own later evaluation (decision 0093).

## Alternatives considered

- **Read the task's own evidence on each PR.** It keeps rules on `review` or
  `manual` evidence recorded on a task usable, but agents' claims, with any
  result text, would then block or pass a close gate. Spec question 0031 asks
  whether such evidence should count, and how.
- **Read the task's own evidence when it has no PR.** A task without a PR that
  counts is never `done`, so its close gate result matters little; reading
  only PR evidence everywhere is one rule instead of two.
- **Group by workflow only.** The maintainer's answer names `(repo, workflow)`; a task
  spanning repositories keeps one group per repository.

## Consequences

- Projected read-only with this core, the agathaOS log (738 events) has no
  invalid event, no dispute, and its rules, merge gate 5e8425d3 and gate
  results are unchanged.
- As a close gate, f67b23b0 would pass 24 of the 28 done tasks with PRs. Three
  fail on a failed CI run on their PR's merge commit (CI on `main` after the
  merge), as they did under the previous reading; one fails because its
  latest Agatha gate evidence on PR #42 is the `cancelled` run ingested after
  the run that replaced it. Spec questions 0031 (which commits' evidence
  counts) and 0032 (the order of evidence already ingested, and conclusions
  other than success and failure) ask what to do before a close gate is
  configured in phase 6.
- A merge gate's evaluations of a PR with evidence rules now anchor `missing`
  to the PR: they disagree with older evaluations of the same inputs. No gate
  in the agathaOS log has evidence rules.
