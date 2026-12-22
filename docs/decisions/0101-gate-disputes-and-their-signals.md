# 0101. Gate disputes: inputs, agreement, trusted results, reopening, signals

- Status: Accepted
- Date: 2026-10-25
- Source: the maintainer's answers of 2026-10-24 to spec questions 0020 (items 1
  to 6), 0021 (item 1a) and 0024 (item 4); Agatha session on task "Spec
  answers 2: gate evaluations and disputes"
  (`sha256:af7f8f7c6f2072d16478731e2fcfa1d4d47c624b450776b28701037a6cf2f6ef`)

## Context

Decision 0072 made disputes: evaluations of the same gate, target, commit,
scanner version, index hash and rule versions with different results. A forged
evaluation that also lied about its index hash disputed nothing; an untrusted
evaluation set a target's result until someone re-evaluated; any later
evaluation reopened a resolved dispute; dispute signals went to the team even
for initiative rules and stayed in the inbox after the dispute was resolved;
and a task target's signal had no anchor.

## Decision

- **Inputs** (0020.1, 0021.1a). Gate, target, commit, `base`, `rule_versions`
  and `evidence` (decision 0100), whatever `scanner_version` and `index_hash`
  (`agatha_core.projection.dispute_inputs`). Two honest nodes in different
  environments can compute different index hashes; that is a reason to look,
  not a dispute.
- **Agreement.** Two evaluations of the same inputs agree when they have the
  same `result` and `violations`, anchors included
  (`agatha_core.projection.outcome`); otherwise they are disputed. The trusted
  evaluator settles it.
- **Trusted results** (0020.2). On a gate with `evaluators`, only their
  evaluations set `gate_results`; the others, valid on a gate without
  `strict`, can only dispute. A target that only untrusted nodes evaluated has
  no result. Strict gates still reject untrusted evaluations.
- **Reopening** (0020.3). A dispute is resolved by the first evaluation of the
  gate and target by one of its evaluators that has in its causal history two
  disputed evaluations that disagree, and with which every disputed
  evaluation it does not have in its history agrees. So an evaluation of the
  disputed inputs that agrees with the resolver, before or after it, keeps the
  dispute resolved, and one that disagrees reopens it until the next such
  trusted evaluation. "Agrees" is the agreement above, result and violations.
  When the resolver evaluated another commit or base, a later evaluation of the
  old inputs agrees with it only if it has the same result and violations.
- **Duplicate signals** (0020.4). As implemented: each node that finds an
  unsignalled dispute raises one; the conflict lists them all.
- **Scope** (0020.5). A dispute, its inbox item and its signal take the scope
  the gate's listed rule versions share, and `team` when they share none or
  list none (as rule violations, decision 0073).
- **Inbox** (0020.6). A signal whose disputes are all resolved leaves the
  inbox. Its state stays `raised`: nothing is emitted for it.
- **Signal conventions** (0024.4), in appendix A: severity 2; one signal per
  dispute that no signal names; the dispute's scope; its evaluations in
  `evaluations`; anchors `pr` and `commit` for a PR target, `task` for a task
  target. `agatha_core.rules.dispute_signal` builds them and the node adds the
  reason.
- **`task` anchor.** A new anchor kind, `{"kind": "task", "task": <id>}`, in
  SPEC section 7 and the catalog. Like other anchors it is not checked against
  the causal history.

## Alternatives considered

- **Agreement on `result` only.** Two evaluations that both fail, one finding
  violations the other does not, would agree. The violations are what people
  act on.
- **An optional `task` field on `signal.raised`** instead of an anchor kind.
  Anchors are how every other event points at what it is about, and the inbox
  already shows anchors.
- **The scope of the gate's rules as enforced now** (`enforces`). A
  supersession could then move a dispute's scope after it was raised; the
  listed versions do not change.

## Consequences

- A forged evaluation is disputed whatever index hash it claims.
- On a non-strict gate with evaluators, a developer's forged `passed` no longer
  closes a task.
- Deciders of an initiative see the disputes of gates that enforce its rules.
- `PROJECTION_VERSION` is 8.
