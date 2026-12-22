# 0086. `agatha gate reverify`: re-run on the evaluation's history; emit only a dispute; one signal per dispute

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Gates in the node: gate eval, reverify, rule
  define, gate configure"
  (`sha256:f672f0eb64914e79a3f870ece0d27fcb7973f5144783249bda47d56b7f9ad424`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

Phase 5 acceptance criterion 3: a forged `gate.evaluated` from a developer
node is disputed after re-evaluation. Decision 0072 settles the format:

- A dispute is two evaluations of the same inputs with different results.
- The first later evaluation by one of the gate's `evaluators` that saw it
  resolves it.
- The node that finds an open dispute no signal names raises a `signal.raised`
  with `evaluations`.

Three things were left to the node:

- what "re-run" means for evidence rules, whose result depends on the log and
  not only on the inputs;
- when to emit;
- what the signal says.

## Decision

- **Command.** `agatha gate reverify (--evaluation E | --gate G (--pr N |
  --task T)) [--path DIR] [--repo R] [--base REV] [--scanner BIN] [--setup
  CMD]`. Without `--evaluation`, the node re-runs the latest evaluation of the
  gate on the target (`gate_results`).
- **What is re-run.** The scanner runs at the evaluation's `commit`, as in
  record 0084; `gate.evaluated` does not record the base, so `--base` must be
  given again. The evidence rules and the rules in force are read from the
  State of the evaluation's causal history (`agatha_core.order.history`, then
  `project`): the log its evaluator knew. Evidence recorded since then does not
  change the re-run.
- **Outcomes.**
  - *Reproduced* (same inputs, same result): nothing is emitted. Exit 0.
  - *Other inputs* (`scanner_version`, `index_hash` or `rule_versions`
    differ): nothing is emitted, because the projection would not see a
    dispute. The node says which inputs differ, and that a missing `--base`
    is the usual cause of an `index_hash` mismatch. Exit 1.
  - *Disputed* (same inputs, another result): the node emits its
    re-evaluation, then raises the dispute's signal. Exit 1.
  - An evaluation invalid by authority (an untrusted evaluator on a strict
    gate) counts for nothing; the node says so. Exit 1.
- **Who emits.** Any node, with the strict-gate check of record 0084. On a
  gate without `strict`, a developer node's re-evaluation that differs also
  forms a dispute. Only an evaluator closes it.
- **The signal.** After every emitted evaluation (`gate eval` or `reverify`),
  the node raises one `signal.raised` per dispute that
  `agatha_core.rules.unsignaled_disputes` returns. It is signed by the node's
  `system` actor with `source: gate`, in team scope, so it reaches the team's
  deciders. Its fields:
  - `severity` 2;
  - `evaluations`: the dispute's events;
  - for a PR target, the anchors `pr` and `commit`; none for a task target
    (no anchor kind names a task);
  - a reason that names the gate, the target and the commit.

  A dispute some signal already names gets no other, so nodes that have synced
  raise one signal per dispute.
- **Closing.** The node does nothing special: the next `gate eval` by an
  evaluator closes the dispute, as decision 0072 says. A second `reverify`
  by an evaluator that differs again closes it too.

## Alternatives considered

- **Re-run evidence rules on the current log.** A CI run recorded after the
  original evaluation would make an honest `failed` look forged, a false
  dispute.
- **Always emit the re-run.** A reproduced or incomparable re-evaluation adds
  events without telling anything new, and an agreeing one on the same inputs
  would reopen a resolved dispute (spec question 0020, item 3).
- **Emit the re-run with the original evaluation as its only parent**, so its
  own history equals the one it was computed on. Parents are "the latest
  events known to the emitting node" (SPEC section 2). The re-run is emitted
  on the node's heads; spec question 0024, item 1, has the gap.

## Consequences

- Criterion 3 runs with both scanners:
  - `test_criterion_3_a_forged_evaluation_is_disputed_after_a_trusted_reevaluation`
    and `test_criterion_3_on_a_strict_gate_a_forged_evaluation_is_rejected_as_untrusted`
    (node/tests/test_gates.py) use the stand-in scanner;
  - `test_criterion_3_with_the_real_scanner` (node/tests/test_gate_scanner.py)
    uses `agatha-scan` and the pinned indexers.
- A re-run of a re-evaluation reads the re-evaluation's own history, which may
  hold newer evidence than the one it was computed on (spec question 0024,
  item 1).
