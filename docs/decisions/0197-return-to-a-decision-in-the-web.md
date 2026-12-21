# 0197. Return to a decision in the web: who sees it, when its drafts are made, what is checked before the passkey

- Status: Accepted
- Date: 2026-11-15
- Source: Agatha task "Decision graph (4/4): \"Return to this decision\" in the
  web — what will be undone, typed confirmation, passkey" (`sha256:c1d14bbd…`),
  implementing Agatha decisions `sha256:2b48a131…` (a return undoes every merge
  after the decision's point) and `sha256:1b7ac920…` (a person confirms in the
  web, typed confirmation then passkey; an agent reverts on a branch and opens a
  PR; history is never rewritten). Builds on records 0195 (the graph) and 0196
  (the plan, the drafts and the routes). Nothing here changes the event format or
  the node's routes.

## Context

The node drafts a return and signs it only through a person's passkey (record
0196): `GET .../return-plan` says what would be undone, `POST .../return` makes
three drafts (proposal, signature, task) for one batch, and `DELETE
/api/drafts/{proposal}` discards them. The web has to decide who is offered the
action, when to make the drafts, and how sure the person can be that the passkey
signs what the dialog showed.

## Decision

- **Who sees the button.** A person holding `decider` in the project's scope
  (their roles in the members view, as core lists them) and an initiative where
  core lets them create a task (the Board's per-initiative `actions`, core's
  `initiative_actions`): the two checks `agatha_node.returns.check_roles` makes,
  which still answers 403 if the web is wrong. Only then is the plan read; the
  section otherwise says why (the roles, no point, nothing after it).
- **Drafts at "Sign with passkey", not when the dialog opens.** The initiative
  is chosen in the dialog and the POST takes it; opening and cancelling leaves
  nothing to discard, and no draft waits on the Sign page because a tab was
  closed with the dialog open. Any failure after the drafts exist (the passkey
  sheet cancelled, a challenge for another batch, the node refusing an event)
  discards them: the proposal, which takes the drafts naming it along, or, if
  the proposal is already in the log, the drafts left unsigned one by one.
- **What is checked before the prompt.** The drafts must return to this
  decision and their `commit` anchors must be the plan's merge commits in the
  order shown; otherwise the log moved since the dialog opened, the drafts are
  discarded and the plan is read again. The batch challenge is checked against
  the drafts' ids as on the Sign page (`batch.signBatch`, now shared).
- **The dialog.** A native `<dialog>` opened with `showModal()` (the page behind
  is inert), `role="alertdialog"` described by the warning, Tab wrapped inside
  it, Escape and Cancel closing it with the focus back on the button; neither
  closes it while the ceremony runs (the browser's passkey sheet has its own
  cancel, which discards the drafts). The typed short id is compared trimmed and
  case-insensitively; it guards against a slip, the passkey is the signature.
- **The map.** `returns_to` arcs over the lane like a supersession, dashed, with
  its own arrowhead; `reverts` dips under it like a shared task, dotted. A return
  has a back arrow inside its shape and a reverted decision a dashed ring, and
  both say so in the node's name, so none is told by color alone. The legend
  lists them only when the graph has a return.

## Alternatives considered

- Drafting when the dialog opens, to show the drafts' short ids: every change
  of initiative would redraft, and an abandoned tab leaves drafts behind.
- A `may_return` field on the plan, computed by the node: one more field on a
  route the orchestration asked not to change; the members view and the Board
  already carry what core says.
- Showing the button to everyone and letting the node answer 403: the brief
  asks for the action to show only to those who may sign it.

## Consequences

- `web/src/fixtures/decision-graph-return.json` (core's graph of a return) and
  `decision-return-plan.json` (the node's plans of the map's log) are checked
  against their producers (`core/tests/test_decision_graph.py`,
  `node/tests/test_web_return_fixture.py`).
- `node/tests/test_e2e_return_dialog.py` runs the whole return in Chromium on a
  scratch project and repository: the dialog, one passkey prompt, the plan run
  by an agent in a clean checkout, the revert merge, and the map after it.
