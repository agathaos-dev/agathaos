# 0118. Dismissals, and proposal actions in the inbox, the Board and the CLI

- Status: Accepted
- Date: 2026-10-26
- Source: Agatha session `sha256:cc4f935f…` on task "Queues and dependencies"
  (`sha256:3ddeb8a8…`), phase 6 plan (the maintainer approved the dismissal event,
  spec question 0007 item 6); for review in its PR.

## Context

Spec 04's inbox table offers "dismiss" for dependency and task proposals and
"reorder and confirm" for queue proposals, but the catalog had no dismissal
event (spec question 0007, item 6), the web confirmed a queue only to resolve
a conflict, and dependency proposals had no action in the web or the CLI.
Spec 06 asks the Board to reorder a queue proposal by drag.

## Decision

- **`proposal.dismissed {proposal}`** (person; catalog roles `dev`, `decider`,
  `queue_owner`) names a task, dependency or queue proposal. Authority (SPEC
  section 9, "Dismissals"), by kind: `dev` of the task proposal's initiative;
  `decider` of the dependency's `from` initiative; the queue's person or a team
  decider. The proposal must still be open in canonical order
  (`invalid_transition`). A dismissal is not final: a later acceptance or
  confirmation of the proposal is valid and wins, so concurrent "yes" and "no"
  never lose work. State: `dismissed` with `dismissed_by` on task proposals,
  dependencies and queue proposals; a dependency confirms from `proposed` or
  `dismissed`. One type for the three kinds keeps the catalog and the batch
  rules small.
- **What a person may sign** on a proposal is core's
  (`agatha_core.proposals.proposal_actions`), read by the node: accept or dismiss
  a task proposal; confirm or dismiss a dependency, withdraw a confirmed one;
  confirm (again, in another order) or dismiss a queue proposal.
- **Inbox** (`agatha_node.inbox`, web `InboxPage`): proposal items carry
  `actions` and the titles of the tasks they name (`task_titles`). A queue
  proposal is reordered with drag or arrow buttons and confirmed; a dependency
  confirmed; any proposal dismissed. The node refuses a confirmation that does
  not list exactly the proposal's tasks (422) before anyone signs it. Drafts on
  a queue proposal act on the person's queue: one at a time.
- **Board** (`BoardPage`, `agatha_node.board.queue_view`): a section "Your queue"
  shows the queue proposal open in the viewer's inbox, reordered by drag (or
  the arrows) into a `queue.confirmed` draft signed on the Sign page, which
  links back to the Board; without one, the confirmed queue, read-only. Task
  cards stay without buttons and not draggable, and nothing moves a task
  between columns (phase 6 acceptance 4). `BoardApi` widens to `draft`, pinned
  by `BoardPage.test.tsx`.
- **CLI**: `agatha queue show | propose | verify | confirm [--order] | dismiss`
  and `agatha dependency confirm | withdraw | dismiss | overlaps`, checked as
  the web's drafts are. `agatha_my_queue` adds the proposal waiting for the
  person.
- **Withdrawing** a confirmed dependency is in the CLI and the node's draft API;
  the Task view's button is left for after task 5b (spec question 0041, item 6).

## Alternatives considered

- `dependency.dismissed` and `task.dismissed` (spec question 0007's proposal):
  three types for one act.
- A final dismissal (acceptance after it invalid): two people answering
  concurrently would lose the acceptance, by canonical order.
- Drag on the task cards to reorder: the cards sit in state columns, and a drag
  there reads as moving a task between states.

## Consequences

- The catalog has one more person type; `proposal.dismissed` can be batch
  signed, and agents never emit it (invariant 5: the emitter refuses person
  types).
- The Board is no longer read-only: it drafts `queue.confirmed`, and only from
  its queue section. Phase 6 acceptance 4 still holds, pinned by
  `BoardPage.test.tsx` and `test_e2e_board.py`.
- A web confirmation of a queue no longer needs a conflict: the phase 4 inbox
  test that said so now checks a confirmation that is not a reorder (422).
