# 0054. Inbox view: actions are person drafts the node makes for open inbox items

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha session on task "Web: Inbox view"
  (`sha256:23026cc7f37b61c69b2170a758290b3a8fb05ae62c3086ef0624eca0e27abe77`),
  from the brief of the orchestrating session; for review in its PR

## Context

The inbox is the web app's home (`docs/specs/06-web-queues-connectors-report.md`,
"Web app"): it lists the items of `GET /api/t/{team}/inbox/{me}` with sign and
confirm actions, and the browser computes no state. Items, recipients and order
come from core's projection (decision 0038). Person events are signed with a
passkey on drafts the node builds (decision 0036); until now only the CLI made
drafts, and a web session from a one-use code reached only the draft and
passkey routes. The page did not know the node's person in a team, and nothing
stopped two drafts acting on the same item (the second, once signed, would be
stored invalid with `decision_closed` or `already_handled`).

## Decision

- **Actions are drafts.** `POST /api/t/{team}/drafts {type, data}`, behind the
  API token or a web session, makes a draft of this node's person for an inbox
  action: `decision.signed` and `decision.rejected` (item `decision`, named in
  `proposal`), `signal.handled` (item `signal`, in `signal`) and `task.created`
  (item `task_proposal`, in `proposal`). The node answers 403 for any other
  type, 422 when core's payload model refuses `data` or the item field is
  missing, 409 when the item is not open in the person's inbox (read from the
  State `inbox`, nothing recomputed) or when an unsigned draft already acts on
  it, and 201 with the draft as `GET /api/drafts` shows it. The browser sends
  only `data`; the node builds the body (parents, clock) as for CLI drafts.
- **Signing stays on the Sign page.** After a draft is made, the page goes to
  `/sign?draft=<short id>`, which marks that draft and says it came from the
  inbox; the person reads it and signs with the passkey through the existing
  routes (`webauthn/sign/options`, `drafts/{id}/signature`). Drafts keep their
  order: an inbox draft made after a CLI draft waits for it.
- **The inbox response attaches** to each item `drafts` (this node's unsigned
  drafts of that person acting on it: id, short id, type) and, when the scope
  is an initiative, `scope_title`. The page shows a waiting draft with a link
  to sign it instead of the actions.
- **Getting in.** `agatha inbox [--team]` prints the number of open items for
  the node's person in each team and a one-use link to `/` (the inbox), like
  `agatha sign`. The session from any one-use link reaches the inbox, the Sign
  page and the draft routes; the page has a nav between Inbox and Drafts.
  `GET /api` adds `persons` (the node's person in each team), so the page knows
  whose inbox to read.
- **Only the actions the inbox table gives these items.** Choosing an
  alternative sends its `id` when it has one, otherwise its index; signal
  handling asks what was done (`signal.handled.action`); a task proposal
  becomes a task with the proposal's initiative and an editable title. Other
  item kinds (conflicts, queue and dependency proposals, rule violations) are
  listed with no action yet.

## Alternatives considered

- A generic draft route for any person type: the inbox needs four types; a web
  session would also draft `role.*` and `key.*`, which raises the stake of a
  leaked session token (spec question 0006) for no current use.
- Action routes per item (`/decisions/{id}/sign`, `/signals/{id}/handle`, ...):
  four routes with the same checks, and the CLI's `data` shapes would differ
  from the web's. One route keyed by the event type keeps `data` equal to the
  event's.
- Building `task.created` data in the node from the proposal (as `task create
  --from-proposal` does): the page already has the proposal's initiative and
  title from the State, and the title must be editable.
- Signing in place on the inbox card (draft, then Touch ID, without leaving
  the page): fewer clicks, but the person would not see the draft as it will be
  signed, nor a draft made earlier that must be signed first.
- Reading the inbox without a session (loopback reads need no token): the page
  would show items it cannot act on; one session model for every page is
  simpler to explain and to test.

## Consequences

- The web inbox can decide what the CLI can, for these four types, with the
  same Touch ID and the same order of drafts.
- Inbox drafts have no terminal that printed their short id, so the check of
  spec question 0006 does not apply to them; the Sign page says so. Recorded in
  `docs/spec-questions/0010-inbox-actions-from-the-web.md`.
- Comments ("ask" in the inbox table), dismissing proposals and the actions of
  the other item kinds are left for their tasks.
