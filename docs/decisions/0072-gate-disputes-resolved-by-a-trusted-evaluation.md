# 0072. A gate dispute is resolved by a later trusted evaluation, and its signal names the disputed evaluations

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Rules and gates in core: decision rules, rule
  versions, evidence rules, disputes (spec)"
  (`sha256:ff33fdc0f3977543635811ce67d16f77a86c547b881da681d2625bae9e267950`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

SPEC section 8 said a non-reproducible evaluation "is disputed and a signal is
raised", but no event resolved a `gate_disputed` conflict (spec question 0013,
item 4) and nothing raised the signal (item 8): the projection cannot emit
events. The maintainer approved in the phase 5 plan: strict gates keep rejecting
untrusted evaluators; on gates without `strict`, a trusted re-evaluation with
another result opens the dispute and raises a signal to the deciders, and a
later trusted evaluation closes it.

## Decision

- **Resolution.** The first evaluation, in canonical order, of the same gate
  and target, signed by a key in the gate's `evaluators`, that has every other
  evaluation of the dispute in its causal history, two of them with different
  results. So the re-evaluation that finds a forged result does not close the
  dispute it opens; the next trusted one does, on the same inputs or a new
  commit. A contradicting evaluation of the same inputs after the resolution
  reopens it until the next trusted one. A gate without `evaluators` keeps its
  disputes open.
- **Conflict.** One `gate_disputed` per inputs with all their evaluations,
  `target` (target key) and `signals`; `resolved_by` once resolved. The
  target's result is `disputed` while one is open, the latest evaluation's
  otherwise. The inbox has no person action for it (`resolution` absent).
- **Signal.** `signal.raised.evaluations` (optional, event ids, each a valid
  `gate.evaluated` in the signal's causal history, `reference_unknown`
  otherwise). The node or CI that finds an open dispute no signal names
  (`agatha_core.rules.unsignaled_disputes`) raises one with the dispute's
  events, team scope (the dispute's scope), so it reaches the team's deciders.
  The signal is handled like any other; resolving the dispute does not handle it.
- Vector `dispute_resolved_by_trusted_evaluation`.

## Alternatives considered

- **One conflict per pair** (as decisions and queues). A trusted rerun of the
  same inputs would form a new pair with the forged evaluation and never close.
- **Resolver need only be later in canonical order.** A concurrent evaluation
  that never saw the forged one would close the dispute.
- **A person event that acknowledges the dispute.** Not approved; the dispute
  is about facts a trusted evaluator can re-establish.
- **A generic `refs` on signals.** `evaluations` is narrower and checkable;
  other signal links can come later.

## Consequences

- Acceptance criterion 3 of phase 5 becomes checkable: a forged evaluation is
  `disputed` after the CI's re-evaluation and stays so until the next trusted
  evaluation; task 5's `gate reverify` raises the signal.
- A non-strict gate needs `evaluators` for its disputes to ever close.
- A dispute whose evaluations differ in their inputs (a forged `index_hash`) is
  not found by the projection; only a re-run shows it (spec question 0020).
