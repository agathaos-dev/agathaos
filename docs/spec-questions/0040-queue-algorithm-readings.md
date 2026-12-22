# 0040. The queue algorithm: readings left open

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:b3fc4081b5aa8dd491b95eefad914d07b2a300b1b8f76447a12c8891f77defce`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 6, queue proposals (decision 0116)
- Pinned by:
  - `spec/vectors/projection/queue_basis.json`, `queue_confirmations.json`;
  - `core/tests/test_queues.py`;
  - `node/tests/test_planning.py`.

SPEC appendix A ("Queues") now defines `queue/1`, and sections 6 and 9 the
form of `basis` and the confirmation. These readings are implemented and could
go another way without a format change, except where noted.

## Ambiguities and the reading implemented

1. **Labels.** Integers order first, ascending, then labels in code point order:
   `"high"` before `"low"`, `"P0"` before `"high"`. A team that writes labels
   gets an order it may not mean.
   - Options: (a) as implemented; (b) a known vocabulary (`critical`, `high`,
     `medium`, `low`) before other labels, a change to appendix A and the
     vectors; (c) `initiative.priority` an integer only, a format change.
2. **A person's reorder does not survive the next proposal.** A new proposal
   comes from the algorithm alone: when a task is added or done, the order a
   person confirmed (say from the Board) is not kept.
   - Options: (a) as implemented; (b) `queue/2`: the tasks of the person's
     confirmed queue keep their confirmed order, before the new ones.
3. **Another person's task in progress.** A person's in-progress tasks are those
   with a session of theirs; a task in progress through someone else's session
   is in no one else's queue, even if they hold `dev` there.
4. **A task in two confirmed queues** (proposals for two people made
   concurrently, both listing it, both confirmed): it is in another person's
   queue for both, so the next proposal of each leaves it out. Once one of them
   confirms that next proposal, the task is back in the other's candidates.
   - Options: (a) as implemented; (b) the last confirmation in canonical order
     owns it.
5. **Cancelled initiatives** drop their tasks from every queue, though the tasks
   keep their state (`open`).
6. **Only the node's own person.** A node proposes the queue of its person only
   (decision 0116); a person whose node never runs `serve` gets no proposal.
   - Options: (a) as implemented; (b) every node proposes every queue, and the
     inbox shows one item per person for equal concurrent proposals.
7. **Empty proposals.** A proposal of no task opens no inbox item; it only
   replaces a proposal that listed tasks.
8. **Reproduction is not authority.** A proposal whose `basis` does not give its
   order stays valid; `agatha queue verify` says so. A team that wants such a
   proposal flagged needs a rule kind (phase 7 or later).

## Proposed SPEC wording

None for items 2 to 8. Item 1 (b), appendix A: "then the labels `critical`,
`high`, `medium`, `low`, in that order, then other labels in code point order."

## Proposed vectors

For item 1 (b), in `queue_basis`: initiatives `"low"` and `"high"` whose tasks
order high first.
