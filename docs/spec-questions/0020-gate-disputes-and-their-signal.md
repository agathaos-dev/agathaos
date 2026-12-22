# 0020. Gate disputes and their signal: inputs, reopening, scope, untrusted results

- Status: Resolved
- Found in: phase 5 (rules and gates in core, decision 0072)
- Pinned by: `core/tests/test_rules.py` (dispute tests),
  `core/tests/test_inbox.py::test_a_disputed_result_shows_as_its_conflict_until_a_trusted_evaluation`,
  `spec/vectors/projection/dispute_resolved_by_trusted_evaluation.json`

SPEC section 8 now says a dispute is resolved by the first later evaluation of
the same gate and target by one of the gate's evaluators that saw it, and that
the node that finds an open dispute raises a signal naming its evaluations.
These points are left open.

## Ambiguities and the reading implemented

1. **Same inputs only.** A dispute needs the same commit, scanner version,
   index hash and rule versions. A forged evaluation that also lies about its
   `index_hash` or `scanner_version` disputes nothing in the projection; only a
   node that re-runs it and compares can tell. Implemented as said. Proposal:
   dispute on the same gate, target, commit and rule versions, whatever the
   scanner version and index hash, the trusted evaluator settling it.
2. **Untrusted results count on non-strict gates.** Until someone
   re-evaluates, a forged `passed` from a developer node is the target's
   result, and can close a task. Implemented as said (strict gates exist for
   this). Proposal: on a gate with `evaluators`, only their evaluations set the
   result even without `strict`; others can only dispute it.
3. **What reopens a dispute.** Every evaluation of the same inputs after the
   resolution joins the dispute, so even one that agrees with the trusted
   result reopens it until the next trusted evaluation. Implemented as said.
   Proposal: only an evaluation whose result differs from the resolver's
   reopens it.
4. **Duplicate signals.** Two nodes that find the same open dispute before
   syncing raise two signals; the conflict lists both, and each is handled
   separately. Implemented as said.
5. **The signal's scope.** Disputes have scope `team` (gates are configured for
   the team), so their signals go to the team's deciders even when the gate
   enforces initiative rules. Implemented as said. Proposal: the scope of the
   gate's rules when they share one, as for rule violations (decision 0073).
6. **A resolved dispute's signal.** Resolving a dispute does not handle its
   signal, which stays in the inbox until a decider handles it. Implemented as
   said. Proposal: the inbox drops a signal whose disputes are all resolved.

## Proposed SPEC wording

- Section 8, items 1 and 3 as written above.
- Section 9, "Strict gates" (item 2): "A gate with `evaluators` and without
  `strict` counts only its evaluators' evaluations in its results."

## Proposed vectors

- Item 1: a forged evaluation with another index hash, disputed.
- Item 3: an agreeing untrusted evaluation after the resolution keeps it resolved.

## Resolution

Resolved by the maintainer on 2026-10-24, in PR #42, "Spec answers 2: gate
evaluations and disputes" (decision 0101):

1. **Inputs.** Disputes compare gate, target, commit, `base`, `rule_versions`
   and `evidence`, whatever `scanner_version` and `index_hash`; two evaluations
   agree when their `result` and `violations` (anchors included) are equal. The
   trusted evaluator settles it. Vectors: `dispute_inputs`,
   `dispute_resolved_by_trusted_evaluation`.
2. **Untrusted results.** On a gate with `evaluators` and without `strict`,
   only their evaluations set its results; others can only dispute. Strict
   gates still reject them.
3. **Reopening.** Only an evaluation that disagrees with the one that resolved
   the dispute reopens it. Vector: `dispute_resolved_by_trusted_evaluation`.
4. **Duplicate signals.** Kept as implemented.
5. **Scope.** The scope the gate's rule versions share, else `team`.
6. **A resolved dispute's signal** leaves the inbox once all its disputes are
   resolved.
