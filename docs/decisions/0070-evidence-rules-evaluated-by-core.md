# 0070. Evidence rules are evaluated by core over the State; PR documents and evidence anchors in the State

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Rules and gates in core: decision rules, rule
  versions, evidence rules, disputes (spec)"
  (`sha256:ff33fdc0f3977543635811ce67d16f77a86c547b881da681d2625bae9e267950`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

Spec 05 defines `requires_evidence` ("the task (or PR) has evidence of that
kind and result") and `threshold` ("the latest analysis evidence for that
source satisfies the comparison"). The node's `gate eval` (task 5) needs them
evaluated deterministically, with violations that carry anchors, and
invariant 1 keeps every reading of the log in core. The State had no evidence
per PR (only per task, and a PR need not reference a task) and the evidence
documents had no anchors.

## Decision

- New pure module `agatha_core.rules` reading only the State:
  `target_evidence`, `evaluate_rule`, `evaluate(doc, gate, target, scanned)`
  (evidence rules here, the scanner's violations added as given, sorted by
  canonical form; `passed` without violations, `failed` otherwise;
  `rule_versions` = the versions in force, sorted).
- **`requires_evidence`** holds when the target's *latest* evidence of that
  kind (canonical order) has that result: a CI run that failed after a green
  one blocks. "Has evidence" read literally would let any old green run pass.
- **`threshold`**: the latest `analysis` evidence of `source`; `metric` is
  `new` or a SARIF level of `counts`; `op` one of `< <= == != >= >`; `value`
  an integer (canonical JSON has no floats).
- **Violations**: `{rule, kind, reason, anchors}`, `reason` `missing`,
  `result`, `threshold` or `invalid_rule`, plus `evidence` and `found` when
  an evidence is at fault; anchors are that evidence's anchors.
- **Invalid rules fail.** An unknown kind, or a rule without the fields of its
  kind, gives an `invalid_rule` violation: a broken rule blocks instead of
  passing silently. Structural kinds raise `ValueError` in `evaluate_rule`
  and are skipped by `evaluate` (agatha-scan evaluates them).
- **State**: `prs.<pr:repo#number>` (`repo`, `number`, `state`,
  `merge_commit`, `tasks`, `evidence` on its commits, closed PRs included)
  and `evidence.<id>.anchors` (the anchors among its `refs`). The evidence of
  a target is a task's `evidence` or a PR's.
- Vectors `requires_evidence_rule` and `threshold_rule` carry `evaluations`
  checked through `evaluate` against the final state.

## Alternatives considered

- **Evaluate in the node.** Would recompute evidence linkage outside core
  (invariant 1).
- **Any evidence of that kind and result.** Literal reading of spec 05; too
  weak for "CI green to close a task". Open in spec question 0019.
- **Pass evidence ids to the evaluator instead of PR documents.** The caller
  would have to find the evidence on a PR's commits, which only the projection
  knows.
- **Skip malformed rules.** A typo in a signed rule would silently disable it.

## Consequences

- The node's `gate eval` calls `evaluate` with the scanner's violations and emits
  `gate.evaluated` from its result; the web can show violations with their
  evidence and anchors.
- `prs` and evidence `anchors` make the State larger (every evidence document
  gains its anchors).
- Readings open in spec question 0019 (latest versus any, PR targets across
  repos, `rule_versions` format).
