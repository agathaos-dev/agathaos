# 0019. Evidence rules: latest or any evidence, several PRs and workflows, `rule_versions` and violations

- Status: Resolved
- Found in: phase 5 (rules and gates in core, decisions 0070 and 0071)
- Pinned by: `core/tests/test_rules.py` (evidence rules),
  `spec/vectors/projection/requires_evidence_rule.json`,
  `spec/vectors/projection/threshold_rule.json`

Spec 05 defined `requires_evidence` as "the task (or PR) has evidence of that
kind and result" and `threshold` as "the latest analysis evidence for that
source satisfies the comparison". Appendix A now states the conventions core
implements (`agatha_core.rules`). These points are left open.

## Ambiguities and the reading implemented

1. **Latest or any.** Read literally, `requires_evidence` holds with any
   matching evidence, so an old green CI run would pass a task whose last run
   failed. Implemented: the target's *latest* evidence of that kind (canonical
   order) must have the result, as `threshold` reads the latest analysis.
2. **Several PRs or repos.** A task's evidence spans all its PRs, in every
   repo; the latest CI evidence of either repo decides. Implemented as said.
   Proposal: for a task target, the rule holds on each of its PRs that count.
3. **Several workflows per commit.** CI evidence is one per run; with two
   workflows on one commit, the run recorded last decides, whatever the other
   one's result. Implemented as said. Proposal: the latest evidence per
   `(repo, workflow)` must each have the result, with the workflow recorded in
   the evidence (ingestion change).
4. **`rule_versions` in `gate.evaluated`.** Required, but its form is not
   specified: the vectors use `{}` and `[]`, the node's test a map.
   Implemented: `evaluate` returns the sorted list of versions in force, and
   docs/specs/05 tells the node to write it. Proposal: SPEC section 8,
   "`rule_versions` is the sorted list of the rule versions the evaluation
   enforced", typed as a list of event ids (a change to the dispute inputs of
   existing vectors).
5. **Violations.** `gate.evaluated.violations` is a list of anything; the
   evidence rules' violations (`{rule, kind, reason, anchors, evidence?,
   found?}`) are a convention of appendix A, and the scanner's (task 3) are only
   "anchors (file, symbol, line) at head". Proposal: SPEC states that every
   violation names its rule version in `rule` (the inbox reads it, decision
   0073).
6. **Metrics.** `threshold` reads `new` and the four SARIF levels only; `new`
   is not split by level, and coverage (spec 05's former `new_coverage`
   example) has no field. Proposal: `new_counts` by level when a rule needs
   "no new errors"; coverage as another evidence shape if SonarQube metrics are
   ingested.
7. **A PR the log does not know.** A PR target with no delivery yet has no
   evidence, so its evidence rules fail with `missing`. Implemented as said;
   the Action (task 7) should ingest the PR and its CI before evaluating.

## Proposed SPEC wording

- Items 4 and 5 as written above, in section 8 ("Gate evaluations").

## Proposed vectors

- Item 2 or 3 if adopted: a task with two PRs (or two workflows), one red.

## Resolution

Items 4 and 5 answered by the maintainer on 2026-10-24 and applied in PR #42,
"Spec answers 2: gate evaluations and disputes" (decision 0100):

4. **`rule_versions`** is the sorted list, without repeats, of the versions
   (event ids) of the rules the evaluation enforced; anything else is invalid
   on receipt. The vectors that used `{}` now use `[]`.
5. **Violations.** Every violation is an object that names its rule version in
   `rule`; appendix A lists the scanner's other fields.

Items 1, 2, 3, 6 and 7 answered by the maintainer on 2026-10-24 and applied in PR
#43, "Spec answers 3: evidence rules and SARIF" (decisions 0103 and 0104):

1. **Latest.** The latest evidence of its kind (canonical order) must have the
   result; appendix A says so.
2. **Several PRs.** On a task, an evidence rule holds on each of its PRs that
   count (open or merged), each read on the evidence on its commits. Evidence
   recorded on the task alone is not read, and a task without a PR that counts
   fails with `missing` (decision 0103; spec question 0031 asks whether such
   evidence should count).
3. **Several workflows.** CI evidence records its `workflow` (ingestion already
   did, from the run's name). By default the latest evidence of each `(repo,
   workflow)` must have the result; an optional `workflow` on
   `requires_evidence` narrows it to that workflow. Evidence without a workflow
   is a group of its own. agathaOS's signed rule `sha256:f67b23b0…` means
   "every check green", with no new signature.
6. **Metrics.** Analysis evidence may carry `new_counts`, by SARIF level;
   `threshold` reads it with `new.<level>`. Coverage waits for a SonarQube
   ingestion.
7. **A PR without evidence** fails with `missing`, anchored to the PR. Evidence
   rules belong in close gates, not in the merge gates the Action evaluates
   while CI runs (spec 05, an internal document).

Vectors: `evidence_per_pr_and_workflow`, `threshold_new_counts`; structural
`decision_with_workflow_rule`, `decision_with_malformed_workflow`,
`decision_with_new_errors_threshold`.
