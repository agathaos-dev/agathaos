# 0174. The Board shows one project at a time; Create moves to the sidebar

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "Board shows one project at a time with a project
  selector; Create moves to the sidebar" (`sha256:ab2fd5e9…`). The maintainer made it the
  one explicit exception to the UX v1 freeze (record 0172).

## Context

The Board rendered a full board per project, one under another
(`info.teams.map`), which does not scale past a couple of projects. "New task
or initiative" sat in the Board's toolbar, next to the filters, and opened the
creation forms there.

## Decision

- **One project at a time** (`web/src/project.tsx`). The Board, Next and queue
  and Initiatives show the project picked by a selector at the top of the page,
  like Shortcut's team switcher. The choice is, in order: `?project=` in the
  address (a shared link; it is also remembered), the last project chosen in
  this browser (`localStorage`, key `agatha.project`, every access in
  try/catch), the node's first project. A project the node does not hold is
  ignored. With one project, the selector is the name alone, and links do not
  name the project; with several, the Board writes `?project=` into its
  address with its filters, and a card's `from` keeps it (`FROM_PARAMS`), so
  the Task view links back to the same project. Switching project drops the
  initiative filter, which belonged to the other project. Only the shown
  project's board is read. The Inbox keeps its own filter.
- **Create in the sidebar.** A button at the top of the sidebar, above Inbox
  and Work, opens `/create` through the app's navigation (`nav.ts`, record
  0173). It is shown only when core lets the person create in one of their
  projects: a board's `actions` holds `initiative.created`, or one of its
  initiatives' `task.created`. The sidebar learns it by reading each project's
  board (`useNavState`), as it reads each members view for Settings: no new API.
- **The Create page.** The project first (the same selector and memory), then
  the kind, as radio buttons each with one line: an initiative is the why (a
  goal with a brief that groups tasks and scopes roles and decisions), a task
  the what (the unit a person or an agent takes, with sessions, PRs, evidence
  and a place in a queue). Then the web form (`create.tsx`, record 0133),
  unfolded (`bare`): for a task, the initiative it goes into. A kind the person
  may not create is disabled; with neither, the page says so. A task's draft
  goes back to the Board, an initiative's to Initiatives. The forms and their
  drafts are unchanged: this is a move, not a rewrite.
- **The node serves `/create`** as one more page of the web app (`WEB_PAGES`).
  No API or event-format change.

## Alternatives considered

- Keep every project on the Board with a filter to hide some. Rejected: the
  default still renders N boards.
- A dropdown in the sidebar for the project, shared by every page. Rejected for
  now: the Inbox keeps its own filter by design, and moving the project into the
  sidebar is a broader change than the freeze exception covers.
- Show Create to everyone and explain on the page who may create. Rejected: the
  brief asks for it to be shown only to people who can create; the page still
  says so to a person who opens `/create` by its address.
- A modal instead of a page. Rejected: the brief asks for its own page, which
  can be linked and reached by back and forward.

## Consequences

- Tests: `BoardPage.test.tsx` (one project rendered, the selector switches and
  remembers, `?project=` honoured and an unknown one ignored, blocked storage,
  Next and queue and Initiatives follow, no New on the Board),
  `CreatePage.test.tsx` (a task and an initiative created from `/create`, the
  lines that explain each kind, no rights), `App.test.tsx` (Create shown only
  with rights, opened in place), the a11y views (`create`, and the Board views
  at `?project=`), and the e2e `test_e2e_new_forms.py`.
- Strings live in `web/src/i18nCreate.ts` in the three locales; the Board's
  empty states name Create in the sidebar.
