# 0024. Evaluations the node emits: evidence in the dispute inputs, no index, the base, the signal

- Status: Resolved
- Found in: phase 5, `agatha gate eval` and `agatha gate reverify`
  (decisions 0084 to 0086)
- Proposed to the maintainer in Agatha: decision
  `sha256:51739b28c142df7262d0b5520b9ae59bfd8cc69fb0e7b552bdcba6fd23d3e7e5`
  (items 1 and 2)
- Pinned by: `node/tests/test_gates.py`
  (`test_an_evidence_only_gate_needs_no_scanner_and_reverify_reads_the_evaluations_history`,
  `test_reverify_with_other_inputs_says_which_and_emits_nothing`,
  `test_criterion_3_a_forged_evaluation_is_disputed_after_a_trusted_reevaluation`)

SPEC section 8: a `gate.evaluated` includes `commit`, `scanner_version`,
`index_hash` and `rule_versions`. It is reproducible: any node can re-run it
and must get the same result. Two evaluations of the same gate, target and
those four with different results are disputed. Appendix A: evidence rules are
evaluated "against the state".

## Ambiguities and the reading implemented

1. **Evidence rules make honest evaluations of the same inputs differ.** The
   result of `requires_evidence` and `threshold` depends on the evidence in
   the log, not on the dispute inputs. Example: a `close` gate requires green
   CI. An evaluation before the CI run is recorded fails (`missing`). One after
   it passes. Both have the same gate, task, commit and rule versions, so the
   projection reports a dispute and raises a signal to the deciders, though
   neither evaluation lies. The same happens to a `merge` gate with an evidence
   rule, evaluated before and after its CI.
   - Implemented:
     - `gate reverify` re-runs the evidence rules on the State of the stored
       evaluation's causal history (decision 0086), so the re-run never
       creates such a false dispute;
     - `gate eval` evaluates on the whole log and warns when its result
       differs from a valid evaluation of the same inputs;
     - the projection is unchanged, so the warned case is a dispute until the
       next trusted evaluation.
   - Proposal: an evaluation lists in a new `evidence` field the ids of the
     evidence its evidence rules read (the latest of each kind or source,
     sorted); those ids join the dispute inputs. A re-run on the evaluation's
     history reads the same evidence. This changes the catalog, SPEC section 8
     and the dispute vector.
   - Alternative: the projection itself evaluates each evaluation's evidence
     rules on its causal history and flags a mismatch, and disputes compare
     structural results only. This needs no format change, but costs a
     projection per evaluation.
2. **No index.** A gate whose rules in force are all evidence rules needs no
   scanner. Implemented: `scanner_version` and `index_hash` are `none`
   (decision 0085). Proposal: SPEC section 8 says "`none` when the evaluation
   ran no scanner".
3. **The base is not recorded.** `index_hash` covers base and head (decision
   0079), but `gate.evaluated` does not say which base. A re-run without the
   same `--base` gets other inputs and disputes nothing. Implemented:
   `reverify` takes `--base` again, and its message names the likely cause.
   The proposal is that of spec question 0022, item 1: an optional `base` in
   `gate.evaluated`.
4. **The dispute signal.** SPEC says only "raises a signal to the deciders of
   the team". Implemented (decision 0086):
   - team scope;
   - `severity` 2;
   - anchors `pr` and `commit` for a PR target, none for a task target (no
     anchor kind names a task);
   - one signal per dispute that no signal names yet.

   Proposal: appendix A states these. The anchor table could gain a `task`
   anchor kind, or a signal could get an optional `task` field.
5. **A re-evaluation's own history.** A re-run is emitted on the node's heads,
   so its history can hold evidence newer than the history it was computed
   on (item 1). Proposal: with item 1's `evidence` field, a re-run of the
   re-run reads the listed evidence. Without it, SPEC could let a
   re-evaluation take the original evaluation as its only parent.

## Proposed SPEC wording

- Section 8, "Gate evaluations": "Evidence rules are evaluated on the State of
  the evaluation's causal history. The ids of the evidence they read are
  listed, sorted, in `evidence` and are part of the dispute inputs.
  `scanner_version` and `index_hash` are `none` when no structural rule is in
  force."

## Proposed vectors

- Two evaluations of a `close` gate with `requires_evidence`, one before and
  one after the CI evidence, each listing what it read: no dispute.
- The same two with the same `evidence`: disputed.

## Resolution

Resolved by the maintainer on 2026-10-24, in PR #42, "Spec answers 2: gate
evaluations and disputes":

1. **Evidence in the dispute inputs** (Agatha decision 51739b28, alternative 0;
   decision 0100). `gate.evaluated` lists in `evidence` the evidence its rules
   read; it joins the dispute inputs. Vectors: `dispute_inputs`,
   `requires_evidence_rule`, `threshold_rule`.
2. **No index.** `scanner_version` and `index_hash` are `none` when no
   structural rule is in force (SPEC section 8).
3. **The base** is recorded in `base` (as 0022, item 1).
4. **The dispute signal.** Appendix A states its conventions: severity 2, one
   per dispute no signal names, the dispute's scope, `pr` and `commit` anchors
   for a PR target and the new `task` anchor for a task target (decision
   0101). Vector: `dispute_inputs`.
5. **A re-evaluation's own history.** A re-run reads the evidence the
   evaluation it repeats lists (decision 0100).
