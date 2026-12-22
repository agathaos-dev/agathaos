# 0041. Code-overlap dependencies and proposal actions: readings left open

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:dc3c1afc9cefe742b91aad84d0a2d26afb4397513d6768fa38fd19e5e972b977`,
  alternative 1 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 6, code overlap (decision 0117) and dismissals (decision 0118)
- Pinned by:
  - `node/tests/test_planning.py`;
  - `node/tests/test_inbox_api.py::test_queue_and_dependency_proposals_carry_their_actions_and_are_acted_on`;
  - `spec/vectors/projection/proposal_dismissals.json`.

## Ambiguities and the reading implemented

1. **Files, not symbols.** Spec 06 says symbols; tasks record files, so overlap
   is by file for now. Two tasks editing different functions of one file are
   proposed as dependent.
2. **Attempts count.** A discarded attempt's files count as touched, like a
   step's: the task worked there.
3. **Merge commits.** A PR's merge commit with two parents shows no files
   (`git diff-tree` without `-m`); a squash merge shows them all. The PR's own
   commits (its `commit` anchors) carry the files anyway.
4. **Which task waits.** In review before in progress before the rest, then the
   older `task.created`. Queue order and priority do not count.
   - Options: (a) as implemented; (b) the task earlier in the queues' own
     orders goes first.
5. **Never again.** Once any dependency between two tasks exists, in either
   direction and whatever its state, the node never proposes the pair again,
   even if new files overlap after a withdrawal.
6. **Withdrawing from the web.** A confirmed dependency is withdrawn from the
   CLI (`agatha dependency withdraw`) or the node's draft API; the Task view
   has no button yet (the view is being changed by task 5b). Proposed: a
   "Withdraw" next to the task a blocked task waits for, from core's
   `proposal_actions`.
7. **A dismissal is not final.** A dependency or queue proposal dismissed can
   still be confirmed, a task proposal still accepted (decision 0118); the
   inbox no longer shows it, so that is done from the CLI.

## Proposed SPEC wording

None: items 1 to 5 are node behavior; 6 and 7 are the web's and the CLI's.

## Proposed vectors

None.
