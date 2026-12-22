# 0093. agathaOS's first rules and gates: three decisions, a strict merge gate, the close gate later

- Status: Accepted
- Signed by the maintainer on 2026-10-24 with a passkey:
  - the rule decisions `sha256:76dc3432…` (`must_not_depend`),
    `sha256:af497851…` (`layers`) and `sha256:f67b23b0…`
    (`requires_evidence`);
  - the strict merge gate `sha256:5e8425d3…` with evaluator `k_ci`.
- Still waiting: the close gate, on Agatha decision
  `sha256:bead1b8f5f5cc31217bcc02ab0ec2c903a4a23957e02e63a7dabad5cf1286fdf`
- Date: 2026-10-24
- Source: Agatha session on task "GitHub Action and rules on agathaOS;
  phase 5 report"
  (`sha256:72c0d987038025f930d70dcb4640feac5dadf2504defae602d6eb7d153a57877`),
  phase 5 plan approved by the maintainer on 2026-10-24

## Context

The phase 5 plan agreed on three rules for agathaOS:

- `must_not_depend` from `core/**` to `node/**`;
- `requires_evidence` CI `success`, to close a task;
- `layers` `["web/**", "node/**", "core/**"]`: each layer references only the
  layers after it, and `core` only itself.

It also agreed on a strict `merge` gate with the CI node as its evaluator, and
a `close` gate. The plan said "one decision with the three rules". Three facts
change that:

1. **One rule per decision.** SPEC section 8 says a `decision.proposed` MAY
   carry `data.rule`, an object. So a decision carries one rule.
2. **A close gate would reopen every done task.** In the projection, a task is
   `done` only when every `close` gate has a `passed` result for it
   (`core/src/agatha_core/projection.py`, `gates_pass`). Nothing evaluates
   close gates by itself yet. Configuring one moves every done task of
   `tm_example` back to `in_review` until someone evaluates the gate for it.
3. **Evidence rules in a merge gate give false disputes.** An evidence rule
   evaluated before and after its CI run disputes itself (spec question 0024).
   So `requires_evidence` belongs on the close gate.

## Decision

- **Three decisions**, one rule each, proposed by an agent with
  `agatha_propose_decision(..., rule=...)` (decision 0090). The maintainer signs them in
  the inbox. Each has a single alternative: to decline a rule, the maintainer rejects
  the decision. Signing another alternative would still put the rule in force
  (spec question 0026, item 1). Each rule's version is its proposal's id. It
  can be superseded on its own, and the Decision view shows its violations.
- **The merge gate**: strict, with `k_ci` as its only evaluator. It holds the
  `must_not_depend` and `layers` versions. A developer node's evaluation of
  it is invalid by authority (`untrusted_evaluator`). The maintainer's node can still
  re-verify an evaluation, and on a strict gate it emits nothing (decision
  0084).
- **The close gate**: the decision carrying `requires_evidence` is signed now,
  so the rule is in force and listed, but no gate uses it. The gate is
  configured once Agatha decision `bead1b8f…` is taken. Its recommended
  alternative is to wait until a node evaluates close gates by itself after a
  task's PRs merge.
- **The CI node** is `n_ci`, key `k_ci`, registered by `p_example`
  (`agatha key register --node --for-node n_ci`). Its private key is the
  secret `AGATHA_CI_NODE_KEY` of `agathaos-dev/agathaos`. A write deploy key of
  `example-org/agatha-log` is the secret `AGATHA_LOG_DEPLOY_KEY`.

## Alternatives considered

- **`agatha rule define` for the three rules.** It needs no new tool, but a
  `rule.defined` has no Decision view, alternatives or rationale. The plan
  chose rules carried by decisions (decision 0013).
- **A list of rules per decision.** It changes SPEC section 8 and the catalog,
  and needs the maintainer's approval (invariant 6). Three decisions cost three Touch
  IDs instead of one.
- **A non-strict merge gate.** Any node's evaluation would count, and a
  forged one would be disputed only after a trusted re-run (criterion 3). The
  CI is the only evaluator that runs on every pull request, so strict costs
  nothing here.
- **The close gate now, with a backfill.** The maintainer's node would evaluate it for
  every existing task, and again after each merge, by hand. That is the
  second alternative of `bead1b8f…`.

## Consequences

- Before the demonstration of criterion 5, the maintainer signs five things (Touch ID
  each): the CI key, the three decisions and the merge gate. The coordinating
  session creates the deploy key and the two secrets after the maintainer confirms.
- `layers` also forbids `core -> node`, so a `core` import of `node` breaks
  both rules: two violations, one per decision.
