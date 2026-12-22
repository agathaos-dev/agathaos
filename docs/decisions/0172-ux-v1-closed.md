# 0172. UX v1 closed: a copy pass, then a freeze until the phase 15 task 8 pilot reports

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "UX v1 close: copy pass (team vs project, empty
  states, Board vs Work, queue confirm once) and freeze" (`sha256:1ac15a11…`),
  session `sha256:8c474286…`. The maintainer chose on 2026-11-01 to close UX v1 with these
  fixes and a copy pass, and then to freeze it until the phase 15 task 8 pilot session.

## Context

phase 15 tasks 15 to 23 reshaped the web app (inbox triage, areas and sidebar, Board,
Task view, themes, Settings, names, words instead of hex). What was left were
inconsistencies in the words: "Team" in headings but "Project" in the Inbox,
a page titled "Work" under a sidebar entry "Board", the queue confirmed in two
places, empty states that stopped at "None" or at a CLI command, and words
such as node, log, draft, MCP, relay and baseline used without explanation.

## Decision

- **"Project", everywhere in the UI.** No glossary in `docs/` settled it, and
  the spec uses both ("Team (project) that owns the log"; section 6,
  "Organizations and projects"). The question went to the deciders as Agatha
  decision `sha256:3bcc375f…`, and the maintainer signed its first alternative,
  "Project" everywhere in the UI. Every visible string says project in the
  three languages: headings ("Project {name}"), "This computer is in no
  project yet.", the Inbox details and filter, the batch preview, Register,
  invitations, Members, Setup, the warnings of a revocation, the labels of
  `team.created` ("Create project") and of the log field ("Project log"), and
  the plain-language sentences of drafts ("the whole project {team}").
  Identifiers stay: the `team` field and event types, `tm_…` ids, URLs,
  placeholders, CSS classes and test ids, and the `agatha team create`
  command.
- **Every empty state names a next step.** `EmptyState` (ui.tsx) takes a
  `next`, shown under the message (`empty-next`):
  - Inbox: a link to Next and queue.
  - Drafts: where drafts come from, the Inbox first (in words: the sidebar
    already links there).
  - No project on this computer (Board, History, Settings): `NoTeam`, a link
    to Get started.
  - Register: a link to Get started; `agatha team create` stays as the
    alternative, no longer the only guidance.
  - Board: with no filter and no task, "No task yet." and either "Create the
    first one with New task or initiative." or who creates tasks; a column
    with no card reads "No task" instead of "None". With no initiative, the
    message names the button when the viewer may create one, else who does.
  - History: what to check, and which files have a history at all.
  - Organizations: the form below.
- **Sidebar and page title match.** The Board view is titled "Board", as its
  sidebar entry; Work stays the name of the area. A Sign page that returns to
  Work names the view: "Back to the Board", "Back to Next and queue", "Back
  to Initiatives".
- **The queue is confirmed in one place, Next and queue.** In the Inbox, a
  proposal for the viewer's own queue links there ("Reorder and confirm in
  Next and queue") and keeps only Dismiss. A proposal for another person's
  queue, which Next and queue does not show, keeps its confirmation in the
  Inbox, and so does a queue conflict, whose resolution is a choice between
  two confirmed orders. The Inbox's "Go to signing" link is gone: its note
  says the prepared signatures wait in Drafts, the sidebar entry.
- **Jargon.** Outside Technical details: "node" becomes "computer" or
  "Agatha" ("Agatha refused the signature…", "This computer cannot read…");
  "draft" is explained where the Inbox and the Sign page first use it; "log"
  where Get started first uses it; MCP in Setup's agent tools section, whose
  heading becomes "Agent tools"; "relay" in Setup's servers section; the
  scanner baseline reads "Code map (scanner baseline)". Commands keep their
  names (`agatha serve`, `agatha sync`).
- **Freeze.** UX v1 is phase 15 tasks 15 to 24: phase 15 task 15 inbox triage (#96), phase 15 task 16
  areas (#95), phase 15 task 17 sidebar and one Settings (#98), phase 15 task 18 Board (#100),
  phase 15 task 19 Task view (#101), phase 15 task 20 themes (#102), phase 15 task 21 Settings regrouped
  (#103), phase 15 task 22 names and Technical details (#105), phase 15 task 23 words instead of
  hex (#104) and phase 15 task 24, this copy pass. **Until phase 15 task 8 (the usability session
  with the first pilot) reports, UI changes are bug fixes only**: a change
  that adds, moves or renames a view, a control or a term waits for that
  report.
- **The one exception: phase 15 task 25.** The maintainer made one explicit
  exception to the freeze: Agatha task "Board shows one project at a
  time with a project selector; Create moves to the sidebar"
  (`sha256:ab2fd5e9…`, decision record 0174). The Board stacked a full board
  per project, and its toolbar carried "New task or initiative". Everything
  else stays frozen until phase 15 task 8 reports. Its empty states now name Create in
  the sidebar instead of the button that left the Board.

## Alternatives considered

- "Team" everywhere, or "team" for the people and "project" for the log
  (the other alternatives of decision 3bcc375f). Not chosen: the maintainer signed
  "Project".
- Remove the Inbox's queue action entirely, for every queue. Rejected: a
  decider confirming another person's queue has nowhere else to do it in the
  web app.
- A link in every empty Board column. Rejected: six identical links in one
  view; the next step is given once, for the whole Board.

## Consequences

- Tests pin each empty state's next step (InboxPage, SignPage, BoardPage,
  HistoryPage, OrganizationsPage), the queue link in the Inbox, and the
  "Project" term in headings, the Inbox filter and the batch preview. The e2e tests follow the Inbox link to
  Next and queue and check the empty Inbox's next step.
- New strings live in `web/src/i18nCopy.ts`, in the three locales.
