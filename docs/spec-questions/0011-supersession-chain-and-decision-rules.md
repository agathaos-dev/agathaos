# 0011. Supersession chain, conflicted decisions and decision rules: what the Decision view reads

- Status: Resolved by the maintainer on 2026-10-23: a chain of decisions (`decision.superseded.data.by`); `superseded` means replaced; a supersession resolves a signature concurrent with a rejection; the rule version (item 4) was resolved on 2026-10-24 in the phase 5 plan: the id of the `decision.proposed`.
- Found in: phase 4 (web Decision view, decision 0058)
- Pinned by: `core/tests/test_projection.py` (supersessions and actions),
  `node/tests/test_decision_view.py`, `web/src/DecisionPage.test.tsx`,
  `node/tests/test_e2e_passkey.py`

The Decision view shows a decision's supersession chain, the choice in force,
its rule and the gates that evaluate it. Four points are not settled by the
spec, the catalog or the component specs.

## Ambiguities and the reading implemented

1. **A chain of transitions or a chain of decisions.** SPEC sections 5 and 9
   and the catalog give `decision.superseded` the fields `original` and
   `choice`; core checks `choice` against the original's alternatives and
   keeps one decision document whose `choice` is the latest. Spec 04's diagram
   ("original superseded, new in force") and decision 0013 ("waivers are new
   decisions that supersede the original") read as a chain of decisions: a new
   proposal, with its own alternatives or rule, replacing an older one.
   Implemented: the chain is the transitions of one decision; core's
   `supersedes` links each supersession to the transitions it follows. A
   supersession cannot bring a new alternative or drop a rule, so a waiver is a
   new proposal that nothing links to the old decision.
2. **State `superseded` while in force.** After a supersession the decision is
   still in force with the new `choice`, but its state is `superseded`, the
   word an original has once a newer decision replaces it. Implemented: the
   view shows the state as core names it and marks the alternative in force.
3. **A conflict that includes a rejection.** A supersession with every
   concurrent transition in its history resolves a `decision_concurrent`
   conflict, but `decision.superseded` is invalid with a rejection in its
   history (`decision_not_signed`). So signed ‖ rejected, or rejected ‖
   rejected, can never be resolved. Implemented: `decision_actions` offers
   nothing on a conflicted decision; the view explains the conflict.
4. **Rule of a decision: version and gate binding.** Spec 04 puts `rule` in
   `decision.proposed.data` and says the projection treats it as defined once
   the decision is signed; spec 05 says every rule's version is the id of the
   event that defined it (the proposal or the signature?), and
   `gate.configured.rules` is a list with unspecified items. The rule does not
   depend on the alternative chosen. Implemented (display only, core does not
   project decision rules before phase 5): the view shows the rule as recorded
   in the proposal and lists the gates whose `rules` contain the decision's id,
   with their results.

## Proposed SPEC wording

- Section 9, "Decisions", if the one-decision reading stays: "The transitions
  of a decision form its supersession chain: a `decision.superseded` follows
  the latest signatures and supersessions in its causal history. The choice in
  force is the `choice` of the last transition when the decision is not
  conflicted." Rename the state after a supersession to `signed` with
  `superseded_by`, or keep `superseded` and say it is in force.
- If chains of decisions are wanted instead: `decision.superseded.data.by`
  (optional), the id of a `decision.proposed` whose signature takes over;
  `original` stops being in force when `by` is signed. This changes the event
  format and needs vectors.
- Section 9: a `decision.rejected` concurrent with a signature is resolved by
  a later `decision.superseded` that has both in its history (lift
  `decision_not_signed` for that case), or the conflict is resolved by a new
  decision only.
- Spec 05: "A rule carried by a decision has the decision's id as its version;
  `gate.configured.rules` lists rule versions (ids of `rule.defined` events or
  of decisions carrying a rule)."

## Proposed vectors

- A projection vector with three supersessions in a chain and one resolving
  concurrent signatures, checking `supersedes` and the choice in force (task
  "Supersession chain of three decisions in UI and API").
- If item 3 changes: signed ‖ rejected, then a supersession, resolved.

## Update (signals and conflicts in the inbox, decision 0062)

Item 3 now reads: core's conflict items carry `resolution`
(`decision.superseded` when no transition of the decision is a rejection,
absent otherwise), and `decision_actions` offers the supersession on a
conflicted decision whose conflict it resolves. A conflict that includes a
rejection still has no action; the inbox card and the Decision view say so.
More conflict readings: `docs/spec-questions/0013-conflicts-in-the-inbox.md`.

## Resolution

Resolved by the maintainer on 2026-10-23:

1. **A chain of decisions.** A supersession is a new decision that takes the
   place of the old one: `decision.superseded.data.by` is the id of a
   `decision.proposed` whose signature takes over, and the original stops
   being in force when `by` is signed. `by` replaces `choice` (decision 0064):
   a supersession that only switched the alternative would leave no new
   decision in force.
2. **States.** `superseded` means replaced by another decision; the new
   decision is the one `signed` and in force. Until `by` is signed the
   original stays `signed`, with `pending_by` while `by` is a proposal.
3. **A conflict with a rejection.** Resolved by a later supersession that has
   both events in its causal history: `decision_not_signed` no longer applies
   to a rejection concurrent with a signature in the supersession's history.
   Two concurrent rejections still cannot be superseded.
4. **Rule version.** Deferred to phase 5; the Decision view keeps showing the
   rule as recorded in the proposal.

SPEC sections 5, 9, 11 and appendix A, the catalog and the vectors
(`superseded_decision`, `supersession_chain`, `rejection_conflict_superseded`)
changed in the same PR; implemented in core, the node, the CLI and the web
(decision 0064). Edge readings that remain:
`docs/spec-questions/0014-supersession-chain-edges.md`.

## Item 4 resolved (phase 5, decision 0069)

Resolved by the maintainer on 2026-10-24, in the phase 5 plan:

- A decision's rule has the id of its `decision.proposed` as version; a
  `rule.defined` rule its own id. It is in force once the decision is signed and
  stops being in force when a new decision supersedes it (the chain above); the
  new decision's rule is another version.
- `gate.configured.rules` lists rule versions (event ids), each a rule version
  in the gate's causal history.

SPEC section 8 ("Rules") and 9 ("References"), appendix A ("Rules"), the vectors
`decision_rule_versions` and `gate_rule_versions`, and core changed in the same
PR. Edge readings: `docs/spec-questions/0018-rules-in-force-and-gate-versions.md`.
