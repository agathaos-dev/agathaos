# 0164. The Board laid out like Shortcut's, and the queue shown once

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "Board laid out like Shortcut's, and \"Your queue\"
  shown once" (`sha256:efdfdf58…`), session `sha256:f0f2cb9f…`.

## Context

After phase 15 task 17 the maintainer found two problems on Work → Board: "Your queue" showed on the
Board and again in Next and queue, and the Board was a page that scrolled as a
whole, with folding cards, instead of a board like Shortcut's. The brief asks for
Shortcut's layout and interaction patterns (not its branding): columns side by
side as tall as the window, each scrolling on its own under a fixed header with a
count, compact cards, a slim toolbar with filters and an optional grouping by
initiative as swimlanes, one column at a time on a phone. Drag and drop between
columns only if an existing API lets a person change a task's state.

## Decision

- **The queue shows only in Next and queue** (`/board?view=queue`), where the
  confirmed queue is open. The Board shows the toolbar and the columns only; the
  list of initiatives stays in Initiatives. A queue confirmed from Next and queue
  comes back there: the Sign page's back link keeps the Work view
  (`backFrom`, rebuilt from the known views).
- **Columns fill the window.** BoardPage measures where the row starts
  (`--board-top`) and the CSS makes it as tall as the rest of the window. The row
  scrolls sideways as before (trackpad, Shift+wheel, arrow keys); each column has
  one scroll container (`.column-scroll`) under its header.
- **Compact cards, no folds.** A card is its title, whose link covers the card
  and opens the Task view, then its initiative (when several show), "Blocked by
  N" (the blockers' names on hover), its latest PR number, open decisions,
  evidence, and the owner's initials. The folds of phase 15 task 10 and `cardFolds.ts` are
  gone: a compact card has nothing left to hide.
- **The markers come from the node.** `GET /api/t/{team}/board` adds to each
  card `assignee` (the person whose confirmed queue holds the task, else the
  person of its latest session), `open_decisions` (decisions it implements still
  `proposed` or `conflicted`) and `evidence` (how many). Read from core's State
  document; nothing is recomputed and the projection and spec are unchanged.
- **Toolbar**: initiative, owner (including "Nobody yet"), text (title or
  initiative), group by initiative, "Clear filters" and "New task or initiative".
  The filters live in the address (`initiative`, `owner`, `q`,
  `group=initiative`), so a filtered board can be shared.
- **Swimlanes** when grouped: the state headers once, sticky on top, then a lane
  per initiative that has tasks; the whole board scrolls.
- **Phone** (`max-width: 40rem`): a tab per state with its count, the chosen
  column below, changed by tap, arrow keys or a sideways swipe. Grouped, the
  initiatives become headings inside the column.
- **No drag and drop between columns.** No API lets a person move a task between
  states (a task's state follows its sessions, PRs, gates and deployments, phase
  6 acceptance), so it is left out and proposed as a follow-up.

## Alternatives considered

- *Keep the folds alongside compact cards*: two ways to make a card small, and
  the fold button was the only control on the Board. Dropped.
- *Owner computed in the web from sessions*: the Board API does not carry
  sessions, and invariant 1 keeps state reading near core. The node adds the
  fields from the State document instead.
- *Swimlanes as subheadings inside each column on desktop too*: keeps each
  column scrolling on its own, but lanes do not line up across states. Kept only
  for the phone, where one column shows.

## Consequences

- The Board API grows three fields per card; older web builds ignore them and
  newer ones treat them as optional.
- A person who folded cards in phase 15 task 10 loses that choice; the key
  `agatha.board.cards` in the browser's storage is no longer read.
- The a11y suite checks a board of 36 tasks (columns fill the window, each
  scrolls on its own, swimlane headers stay on top, one column on a phone), and
  `AGATHA_SCREENS` shoots it at 1280, 768 and 375 px.
- Moving a task between columns by hand would need a person-signed event that
  sets or overrides a task's state, which the spec does not have: a decision
  before any drag and drop.
