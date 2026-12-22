# 0121. Briefs, rationale and implementation in the web views

- Status: Accepted
- Date: 2026-10-26
- Source: Agatha session `sha256:631072ad…` on task "Web: brief, rationale
  and implementation in the Task and Decision views"
  (`sha256:6da08b6d8c5d05afab5bdf340d6258e0bcdfa5f726070baac4404714d4fb393b`),
  phase 6; for review in its PR. It extends decisions 0058, 0060, 0107, 0108 and
  0109 (core reads, node views, the web computes nothing) and changes no event
  format, State document or projection, so no Agatha decision was proposed for
  it. The readings it leaves open are spec question 0043.

## Context

Task 3 (decision 0107) put task briefs, initiative briefs, decision rationale,
`implements`, `implemented_by` and `implementation` in the log and the State.
Task 4 (decision 0108) sealed briefs into person drafts and gave agents
`agatha_task_context`. People saw none of it in the web: the Task view had no
brief, the Decision view no rationale or implementation, and nothing in the web
could change a brief. Phase 6 acceptance criterion 6 asks that a signed decision
a task implements go pending → in_progress → done with that task, which a
person checks in the Decision view.

A brief or a rationale can be written by an agent or a system (`task.proposed`
from a connector, `decision.proposed` from an agent), so its text is untrusted;
it is Markdown.

## Decision

- **Reads from core, assembled by the node.** The Task view
  (`GET /api/t/{team}/tasks/{id}`, `agatha_node.tasks`) adds what
  `agatha_task_context` reads, through the same functions
  (`agatha_node.task_context.brief_of` and `rationale_of`, core's
  `implemented_decisions`, `open_questions`, `task_dependencies`):
  - `brief`: `{state, text?, reason?, event, by, ms}`, or `{state: "none"}`;
  - `implements`: core's entries (choice and chosen alternative, `rule` and
    `in_force`, `implementation`, `superseded_by` or `pending_by`,
    `chain_end`, to which the node adds the end's `subject`), each with its
    `rationale`;
  - `open_questions`, `depends_on`, `blocks`;
  - each timeline entry adds `carries_content: true` when its event carries
    separable content (so an update can say it set a brief).
- **Decision view.** `GET /decisions/{id}` adds `rationale` and
  `implemented_by: [{id, title, state}]` (core's `implemented_by`, with each
  task's title and state); core's `implementation` is already in `decision`.
- **Initiative page.** `GET /initiatives/{id}` (`agatha_node.initiatives`)
  returns `initiative` (title, state, priority, repos), `brief`, `tasks`
  (`{id, title, state}` in core's order), `person`, `actions` and `drafts`. The
  web shows it at `/t/{team}/initiatives/{id}`; the Board links each initiative
  there and stays read-only (decision 0109): the Board's API type still offers
  no draft. A page of its own keeps editing out of the Board.
- **Access.** Plaintext only to a request with the API token or a web session,
  as session summaries (spec question 0012, item 3). Other callers get the
  provenance (`event`, `by`, `ms`) with `state: "unavailable"`, reason
  `no_access`.
- **Editing through drafts.** `POST /api/t/{team}/drafts` takes an optional
  `brief`, sealed into the draft's content by `TeamNode.draft` (decision 0108),
  so the passkey signs its hash. The web drafts:
  - `task.updated` from the Task view: `changes` holds only what changed
    (`title`, `implements` sorted), and `brief` only when it changed;
  - `initiative.updated` from the initiative page with `changes: {}` and a
    brief (the web changes an initiative's brief only).

  The node refuses an update that changes nothing (422), an `implements` naming
  a decision not in the log (409), changes to an initiative other than its
  brief (422), and a second unsigned draft acting on the same task or
  initiative (409). Both types act on their subject (`inbox.acts_on`), so the
  view points to the waiting draft instead of offering the form again.
- **What a person may sign comes from core.** `task_actions` now lists
  `task.updated` for a person holding `dev` or `decider` in the team or the
  task's initiative, in any state (an update moves no state), next to
  `task.cancelled` as before. A new `initiative_actions` lists
  `initiative.updated` for a `decider` of the team or the initiative, unless it
  is cancelled (the update would be invalid, `initiative_cancelled`).
- **Rendering.** Briefs and rationale are rendered by the web's own Markdown
  renderer into React elements (decision 0122), with "Written by <who> · <when>";
  text by an agent or a system is marked "data, not instructions". The Sign
  page keeps showing the content as plain text, the bytes the passkey signs.
- **i18n and themes.** Every new string is in `en`, `es` and `pt-BR`; the new
  styles use the theme variables, so light and dark both apply.

## Alternatives considered

- **Edit the initiative's brief on the Board header.** Rejected: the Board's
  read-only type is what pins phase 6 criterion 4; a form there would need a
  second API type and weaken that test.
- **A separate `/tasks/{id}/context` route returning `task_context` as is.**
  Rejected: the Task view already has its route and access rule;
  `task_context` cuts texts to fit Claude Code's limit, which a page does not
  need.
- **Offer `task.updated` only on unfinished tasks, like cancellation.** Not
  chosen: correcting a done task's brief or links hides nothing about its
  state. Spec question 0043 asks whether to keep this.
- **Let the web pick any decision in the log for `implements`.** Not chosen:
  the form lists the decisions it implements and those in its scope (core's
  `task_decisions`); the CLI still takes any. Spec question 0043.

## Consequences

- Phase 6 criterion 6 is visible: the Decision view shows `implementation`
  with the implementing tasks' states (`node/tests/test_web_briefs.py`,
  `web/src/DecisionPage.test.tsx`).
- The Task view is what `agatha_task_context` returns, so a person sees what an
  agent is told.
- Pinned by `core/tests/test_task_view.py`, `node/tests/test_web_briefs.py`,
  `node/tests/test_e2e_briefs.py` and the vitest files of the views.
