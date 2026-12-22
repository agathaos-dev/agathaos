# 0175. Projects only, by name, at the top left; swimlanes ordered by active work

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "Fix: Board lists the organization as a project, the
  project selector is misplaced and shows ids, grouping breaks the card layout"
  (`sha256:4a64edd4…`). Bug fixes allowed under the UX v1 freeze (record 0172),
  after phase 15 task 25 (record 0174).

## Context

`GET /api` lists every log on the node in `teams`, the organization's own log
among them, so the Board offered `org_example` as a project and could pick it
by default. The selector sat alone above the toolbar and showed ids. Grouped by
initiative, every lane carried the Done column at full height, lanes whose tasks
were all done came first, and the cells had no column frame.

## Decision

- **The node says which logs are organizations.** `GET /api` adds `kinds`: for
  each listed log, `project` or `organization` (core's catalog rule for an
  organization id, `CATALOG.is_organization_id`). The web lists projects with
  `projectsOf(info)` (`web/src/project.tsx`) on the Board, Next and queue,
  Initiatives, Create, the sidebar's Create check and the Inbox's project
  filter. A node too old to send `kinds` has all its logs offered, as before.
  Organization logs stay in Settings → Organizations; their inbox items still
  show in the Inbox (under All projects).
- **The selector.** At the top left, in one header row with the page's title
  (`WorkHead`: `agathaOS / Board`), like Shortcut's team switcher. It shows each
  project's name, read from its members view (`name`); the id is in Technical
  details at the right of the header row. With one project, the name alone.
  The default is the remembered project, else the first project: never an
  organization, even when an address or the browser names one.
- **Swimlanes.** `lanes()` (`web/src/board.ts`) orders lanes with open, in
  progress, blocked or in review tasks first, in the node's order; lanes whose
  tasks are all done, deployed or cancelled come last, folded behind their title
  (a button with `aria-expanded`; it only shows or hides the lane). Lanes keep
  the ungrouped Board's columns. Each cell is framed like a column (background,
  border, radius) and is at most 22rem tall, scrolling on its own past that, so
  a long Done column no longer makes a lane about 1000px tall. The phone's
  grouped column uses the same order.

## Alternatives considered

- A `tm_`/`org_` prefix check in the web: refused by the task; the node owns it.
- Project names in `GET /api`: it would read every log's state on each call
  (the call runs on every navigation for the Inbox badge); the members view
  already carries the name and the Inbox reads it.
- Hiding Done from lanes: the task asks lanes to follow the ungrouped Board's
  columns.

## Consequences

- The Inbox, Board and Create read each project's members view once for its
  name; when it cannot be read, the selector shows the id.
- An organization log reached by `?project=` or a remembered choice is ignored.
- `web/a11y` checks a grouped Board whose log lists a finished initiative first
  (`board, grouped, finished initiative first`) at 1280x800 and 800x600.
