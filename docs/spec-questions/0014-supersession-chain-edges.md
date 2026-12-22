# 0014. Supersession chain: concurrent supersessions, rejections only, the replacement's own state

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:725ce2cc670bfdd8fdfe050b3cb0d9e784493f8a1830e4fb9f911f73e5d45076`,
  alternative 1 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 4 (supersession chain of three decisions, decision 0064)
- Pinned by: `core/tests/test_projection.py` (supersession and chain tests),
  `core/tests/test_inbox.py` (decision conflict tests),
  `spec/vectors/projection/supersession_chain.json`,
  `spec/vectors/projection/rejection_conflict_superseded.json`

Spec question 0011 made a supersession name the new decision that replaces the
original (`decision.superseded.data.by`), in force once signed. SPEC section 9
and appendix A now say when a supersession is valid and which state follows.
Implementing them left these readings open.

## Ambiguities and the reading implemented

1. **Concurrent supersessions of each other.** A by B and, concurrently, B by
   A are both valid: neither has the other in its history, and the checks on
   `by` (no rejection, no supersession of it) look at the causal history only.
   Once both are signed, A and B are superseded by each other and nothing is
   in force. They are transitions of different decisions, so no conflict is
   reported. Implemented: as the rules say; `decision_chain` lists each
   decision once, so the chain ends. Proposal: treat a supersession as also
   acting on `by` for conflicts (concurrent with a supersession of `by` is a
   `decision_concurrent` conflict on `by`), with a vector.
2. **Concurrent supersessions of one decision by different decisions.** A by B
   ‖ A by C, then B and C signed: A is conflicted, and B and C are both in
   force. A later supersession of A (by D) resolves A's conflict, but leaves B
   and C in force and replacing nothing (their `replaces` is empty while A is
   conflicted or replaced by D). Implemented: as the rules say. Proposal: the
   resolving supersession should be of B or C, or the conflict item should say
   that B and C stay in force.
3. **Two concurrent rejections.** Rejected ‖ rejected is a
   `decision_concurrent` conflict, but nothing is in force to supersede, so no
   event resolves it and it stays in the inbox. Implemented: no resolution;
   the inbox and the Decision view say so. Proposal: two rejections are not
   incompatible, so they are not a conflict (SPEC section 8 names "two of
   `decision.signed`, `decision.rejected` or `decision.superseded`"); or a new
   decision resolves it.
4. **When the replacement takes over.** The original is superseded once `by`
   has a signature anywhere in the log, even a signature concurrent with the
   supersession, and even if `by` is later conflicted or itself superseded.
   Implemented: any valid `decision.signed` of `by`. Alternative: only a
   signature that has the supersession in its history.
5. **A pending supersession retargeted.** While `by` is not signed, the
   original is still in force, so a later supersession may name another
   decision; the first one's `by` then replaces nothing, even if it is signed
   later. Implemented: the last transition decides. Alternative: refuse a
   second supersession while the first one is pending.
6. **The choice of a resolved conflict.** After two concurrent signatures
   resolved by a supersession, `choice` is that of the last signature in
   canonical order, which the people never chose over the other. Implemented:
   kept for display; the decision is superseded or about to be.

## Proposed SPEC wording

- Section 8, if item 1 is adopted: "A `decision.superseded` concurrent with a
  transition of its `by` is a conflict on `by`."
- Section 8, if item 3 is adopted: "two of `decision.signed` or
  `decision.superseded`, or one of them and a `decision.rejected`, on the same
  decision".

## Proposed vectors

- Concurrent supersessions of each other: the conflict on the second decision,
  and its resolution.
- Two concurrent rejections: no conflict, the decision rejected.
