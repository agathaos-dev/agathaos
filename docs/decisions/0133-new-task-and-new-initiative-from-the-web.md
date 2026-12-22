# 0133. New task and New initiative from the web

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha task "New task and New initiative forms in the web"
  (`sha256:407d0143…`), session `sha256:9cc2da55…`.

## Context

- **Tasks entered only two ways.** An agent proposed one
  (`agatha_propose_task`) and a person accepted it in the inbox, or a person
  ran `agatha task create`. Without Shortcut, a person working in the web had
  no way to add a task or an initiative.
- **The inbox's draft route refused both.** `POST /api/t/{team}/drafts`
  drafted `task.created` only when it accepted a proposal, and never
  `initiative.created`.
- **An initiative's brief needs an event of its own.** `initiative.created`
  carries no content (catalog), so a brief is an `initiative.updated` with
  `changes: {}`. `agatha initiative update` and the web refused an initiative
  not yet signed. A brief therefore had to wait until the initiative's draft
  was signed.

## Decision

- **Who may create comes from core.** `agatha_core.task_view`:
  - `team_actions(doc, person)` lists `initiative.created` when the person
    holds one of its catalog roles in the team scope (decider).
  - `initiative_actions` also lists `task.created` when the person holds one
    of its catalog roles in the team or the initiative (dev), unless the
    initiative is cancelled. A task in a cancelled initiative is invalid,
    `initiative_cancelled`.
  - `initiative_decisions(doc, ids, initiative)` lists the decisions a new
    task may name in `implements`: those of the team or of the initiative,
    not rejected, in log order. `task_decisions` now reads through it.
- **The node drafts both.** `inbox.check_action` accepts:
  - `task.created` with no `proposal`, in a signed initiative where core
    lists `task.created`, with `implements` naming decisions of the log
    (else 409). Its brief is sealed into the draft's content, as for
    `agatha task create --brief-file` (decision 0108).
  - `initiative.created` when core's `team_actions` lists it. Its repos are
    checked as slugs, like the CLI does (422).

  Neither acts on an inbox item, so neither blocks another draft.
- **Reads.**
  - The Board (`GET /board`) adds `actions` for the node's person. Each
    initiative gets its own `actions`, and `decisions` (`id`, `subject`,
    `state`) when `actions` holds `task.created`.
  - The initiative page (`GET /initiatives/{id}`) adds `decisions` the same
    way.
- **An initiative's brief may be drafted on its unsigned draft.** This fixes
  the old refusal, rather than chaining the brief after signing.
  - `initiative.updated` may name the person's own unsigned
    `initiative.created` draft, when core says they may create an initiative.
  - The CLI's `agatha initiative update` accepts the same draft ids, as
    `agatha task update` already accepted unsigned `task.created` drafts.
  - Drafts are chained, so the update's parents include the creation. Signed
    in one batch, the creation is stored first.
  - Discarding the creation discards the update, because the update names it
    in its data.
- **The web.** "New task" sits on the Board and on an initiative's page. Its
  fields are the title, the initiative (on the Board, the initiative the
  Board is filtered on comes first), the decisions it implements (only those
  of the chosen initiative are sent) and a Markdown brief. "New initiative"
  sits on the Board. Its fields are the title, the repositories (one per
  line), the priority (a number when it is all digits, as the CLI reads it)
  and an optional brief. Each form makes its draft(s) and opens the Sign page
  with a link back. There the person signs them one at a time, or several
  with one passkey prompt.
  - The forms sit outside the Board's columns. Task cards still have no
    control, and a new task starts in the state core computes.
  - No new event type, no spec change.

## Alternatives considered

- **Chain the brief after signing.** The page would keep the brief and draft
  `initiative.updated` once the creation is signed. It needs state kept
  across the Sign page, or a second visit. It also takes two passkey prompts
  where one batch is enough.
- **Let tasks go into an unsigned initiative from the web.** The CLI allows
  it. The Board lists only initiatives of the log, so the web offers signed
  initiatives only. A task drafted on an initiative draft would be discarded
  with it.
- **Compute "who may create" in the node or the web.** That is a reading of
  roles, which belongs in core (docs/ARCHITECTURE.md, invariant 1), like `task_actions`
  and `initiative_actions`.

## Consequences

- `POST /api/t/{team}/drafts` is no longer limited to inbox, Task view,
  initiative page and Settings actions. A person with a web session or the
  API token may also draft a new task or initiative. It is still a person
  draft that only the passkey signs.
- `initiative_actions` lists `task.created` too. Callers that test for
  `initiative.updated` are unaffected. Callers that compared the whole list
  were updated.
- A task in an unsigned initiative still comes only from the CLI.
