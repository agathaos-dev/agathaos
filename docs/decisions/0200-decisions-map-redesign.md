# 0200. The Decisions map redesigned: a vertical graph, short titles, a panel beside it, and the page's read first

- Status: Accepted
- Date: 2026-11-15
- Source: Agatha task "Decision graph (6/6): the Decisions map redesigned — a
  readable graph by area, the path to the present, titles that work"
  (`sha256:fc28a8df…`), implementing Agatha decision `sha256:22aa7fc0…` (areas and
  lineage from the decisions' file anchors, computed in core; signed with
  alternative 0). Part 1 (PR #143) is the layout, the titles, the panel and the
  load; part 2 the area columns, the path to the present and "What led to it",
  on task 5/6's data (record 0198: `area`, `files`, `in_force`, `on_path`,
  `areas`, `present`, `builds_on` edges and `GET .../decisions/{id}/led-to`).
  Builds on records 0195 (the graph) and 0197 (the return dialog). Nothing here
  changes the event format or the node's routes.

## Context

The maintainer reviewed the map on tm_example (96 decisions, 135 merges) and found the
idea sound and the interface weak:

- The SVG was 4510 px wide in an 861 px frame, opened scrolled to its end, with
  bare 8 px dots 32 px apart: no title was visible without hovering.
- Lane names were cut with an ellipsis and could not be read.
- The panel opened below the fold, so the map and a decision were never seen
  together, and its title did not link to the decision's page.
- On a direct load of `/decisions?project=tm_example` the project selector showed
  the raw id before the name; the sidebar did not mark Decisions on a decision's
  page.
- "What came after" listed about a hundred merges, most of them carrying no
  decision.
- The list view showed "Loading…" for about 5 s, while the graph route answers
  in 50 ms.

## Decision

- **A vertical graph, as `git log --graph` draws one.** One row per decision,
  newest first, under a separator per day that counts the day's merges. One rail
  per column on the left; each row carries the decision's short title, its state
  and its date beside the node, so the graph reads without hovering and fits any
  width: no horizontal scroll at 1280 px, titles wrap at 375 px. Rows are HTML
  buttons; the rails, nodes and edges are one SVG behind them whose node
  positions are read from the rows (titles wrap, so rows differ in height).
  Edges run between rails: an S from one rail to the other, or a bow left of the
  rail between two decisions of one column, so an edge is never read as the
  rail. Until task 5/6 gives areas, the columns are the initiatives, with the
  decisions no task implements in one "Team (no task)" column.
- **Newest first**, against the brief's "what led to it above": the page opens
  on the present without scrolling a 4000 px page, the toolbar and the column
  names stay at hand, and it is the order of every log and feed. What led to a
  decision is therefore below it, and what came after it above; the point row
  says so in words ("What came after it is above").
- **Column names in a staircase.** Each name starts at its rail and runs to the
  right edge, wrapping there; the rails of the names above run down beside it. No
  name is cut, at any length or width.
- **Short titles.** The subject when it has 60 characters or fewer. Else its part
  before the first colon, dash, semicolon or sentence end; when that part is a
  label shorter than 28 characters ("Spec question 0013", "P15.2", "Hosted MVP
  (C0.1)"), the clause after it too. Never cut inside brackets, quotes or code; cut
  past 60 characters at the last comma that keeps half, else at a word, with an
  ellipsis. A short title is always the start of the subject, so the full subject
  (the row's accessible name, its tooltip, the panel, the decision's page)
  contains it (WCAG 2.5.3). The rule was checked against the 97 subjects of
  tm_example; "First customers: regulated companies, and consultancies…" showed
  that a clause must not end at a bare comma without an ellipsis.
- **A panel beside the graph.** From 72rem the page is two columns, the panel
  sticky and scrolling on its own; with nothing selected it says what it is for.
  Under 72rem it follows the graph and choosing a decision scrolls to it. Its
  title is the short title, linking to the decision's page, with the full subject
  under it. The decision's page also takes the short title as its heading, the
  full subject under it, and links back to the map opened on it.
- **"What came after" by decision.** The merges after the point, grouped under
  each decision they carry (in the order of its newest merge, a merge carrying two
  decisions under both), with the merges that carry none folded into a count that
  opens to the list. The map marks the point with a row and shades the rows after
  it.
- **The page's read first.** The node's eleven logs made the sidebar ask for a
  members view per log, a board per project and an inbox per log (about thirty
  reads) as soon as it mounted, before the page's lazily loaded code asked for
  the graph: with a few connections per host and a node that answers in turn, the
  graph's 50 ms read waited 1 to 4 s. The app now starts the page's first read
  with the session (`prefetch.ts`, Decisions and Progress), and the sidebar's
  reads wait for `Api.idle()` (nothing in flight, looked at from the next task, at
  most 3 s). Measured on tm_example: the graph is the first read after `/api`
  and answers about 300 ms after the page opens.
- **The project selector never shows the id first.** A project's name is blank
  until its members view answers (`aria-busy`), and the id only if that has no
  name or fails.
- **The sidebar marks Decisions on a decision's page** (`aria-current="true"`; on
  the map itself `"page"`).
- **Columns by area** (part 2). Where the graph has `areas`, the columns are the
  areas in core's order, each named as its directory (`web/`), "Repository root"
  or "Other (no file)", with its count of decisions. Initiatives become a filter
  and a tag on each row. A graph without areas (an older node) keeps the
  initiative columns.
- **The path to the present** (part 2), a toggle on by default: the decisions
  core marks `on_path` (in force, or an ancestor of one) are lit (bold titles, a
  halo, accent edges between them); the rest is dimmed (muted titles, faint marks
  and edges), and each lit row says why in its name, a decision in force also on
  screen ("In force"). On tm_example 90 of 98 decisions are in force and 97 on
  the path, so the toggle dims little today; it says more as decisions are
  superseded, rejected or reverted. Selecting a decision lights what led to it
  (below, newest first) and what came after it (above) instead, following the
  `builds_on` and `supersedes` edges core draws, and the panel lists "What led to
  it" from `GET .../led-to`: each earlier decision, nearest first, with the edges
  that reach it and the files they share, an edge of a nearer ancestor saying
  which ("through Store v2"). Up to 52 ancestors on tm_example: the panel lists
  the nearest 8 and folds the rest.

## Alternatives considered

- Keeping the horizontal timeline with zoom, fit-to-width and an overview: it
  still shows dots, not titles, and 96 titles do not fit side by side.
- Columns wide enough for titles beside their node in each column: eight areas
  in about 600 px leave 75 px per title.
- Oldest first, as the brief sketched: the page would open at its top on the
  oldest decision of the project, or jump to its bottom on load.
- Column names rotated or abbreviated with a tooltip: rotated text is hard to
  read and a tooltip does not reach touch or keyboard; the staircase costs one
  line per column.
- Holding the selector until every project's name answers: a slow members view of
  another project would hold the page's header.
- Making the sidebar read less (a members view and a board per log just to show
  Create and the admin's sections): a change to the navigation's data, out of
  this task's scope; ordering the reads is enough for the page to answer first.

## Consequences

- Every decision of tm_example is readable on the page at once: 97 rows, none
  hidden behind a scroll or a hover. The page is long (about 40 px per row), and
  the filters and the list view stay the ways to narrow it.
- Rows are real buttons: the keyboard check treats the map's rows as one roving
  group (`data-roving`, `web/a11y/keyboard.a11y.tsx`), its one Tab stop reached
  and focused like any control, the arrow keys reaching the others.
- A row's accessible name is its own text, the part of the subject past the
  short title and its column visually hidden, so the name always holds what it
  shows. On a phone the page opens at its top even when a link names a decision,
  since its panel follows the graph there.
- Task 5/6's areas replace the initiative columns without changing the layout:
  a column is a rail and a name, whatever it groups.
- The sidebar still reads one members view and one board per log to show Create
  and the admin's sections; it now waits for the page, but a node with many logs
  still pays those reads.
