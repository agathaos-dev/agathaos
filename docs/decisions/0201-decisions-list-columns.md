# 0201. The Decisions list keeps its columns' width beside the panel

- Status: Accepted
- Date: 2026-11-17
- Source: Agatha task "Decisions list view: columns that keep their width beside
  the panel" (`sha256:9e2c4d83…`), a follow-up to record 0200 (the Decisions map
  redesigned, PRs #143 and #144). Web only: nothing here changes core, the node,
  the event format or the node's routes.

## Context

The maintainer reported on 2026-11-17 that the List view of the Decisions page did not
work; the map did. Measured on tm_example at 1440 px:

- The Initiative column was 29 px, its header and every initiative title one
  letter per line, so every row was 1404 px tall. `main` sets `overflow-wrap:
  anywhere` so long ids do not push the page sideways. In a table cell that
  setting makes the column's minimum width one letter, and the browser shrank
  Initiative to it.
- The table needed 849 px in a 672 px box (`overflow-x: auto`): "Chosen
  alternative" was cut at the box's edge and "Point" was behind a horizontal
  scroll.
- It happened at every width, with or without a decision open. From 72rem the
  list sat beside the 22rem panel even with nothing selected, where the panel
  only says to select a decision.

## Decision

- **No column narrower than its longest word.** The list's cells take
  `overflow-wrap: normal`. The subject and the chosen alternative already have
  a minimum width (14rem, 8rem) and keep `anywhere`, so a long path or id breaks
  there, inside its clamp.
- **The initiative by its short name**, as the map's tag shows it
  (`shortLabel`): "Phase 15", not "Phase 15 — UI/UX of the open web app: design
  system, sign-in, …". The full title is shown on hover. The rest of the title
  is visually hidden, so screen readers read all of it, as a row's subject on
  the map does (WCAG 2.5.3).
- **The list takes the whole width until a decision is open.** The empty panel
  shows on the map only. On tm_example the seven columns then fit at 1440 px
  (1040 px) and at 1280 px (992 px) in English, Spanish and Portuguese.
- **Beside the panel, from 72rem, the list keeps Decision, State, Initiative and
  Decided.** It leaves out Proposed, Chosen alternative and Point, which the
  panel gives in full. The subject stays the first and widest column: 270 to
  326 px at 1280 and 1440 px.
- **Under 72rem**, where the panel follows the table, every column stays. On a
  phone the table scrolls inside its box, and no column collapses. The box is
  positioned, so the visually hidden rest of a short name scrolls with its cell
  instead of widening the page.
- **The open decision's row stands out**, as on the map. Its cells take the chip
  background and its first cell a 3 px accent bar. Accent lines above and below
  frame it, which still shows in the contrast theme, where the chip background
  is the page's white. It was marked only by a thicker underline under a
  subject that every row underlines.
- **A test pins it** (`web/a11y/layout.a11y.tsx`, "the decisions list"). It runs
  on a fixture with real-length titles: paragraph subjects and alternatives,
  and long initiative titles, one of them in Spanish.
  - With a decision open, at 1440 and 1280 px in each language: no header or
    cell is narrower than its widest word; the table is no wider than its box,
    and the box does not scroll.
  - With nothing open: all seven columns, with the same checks.
  - At 1024 and 375 px: all seven columns, none narrower than its words, and
    the page never scrolls sideways.
  - In each of the nine themes: the open row alone is framed and has the bar,
    and where chips have a background of their own, it differs from the page's
    and the other rows'.

## Alternatives considered

- Keeping Proposed beside the panel, as the brief suggested. In Portuguese a
  date is "15 de nov. de 2026" (144 px). Five columns at 1280 px would need the
  14rem subject plus 498 px in a 624 px box. The subject's minimum would have to
  drop under 7rem, or the list would scroll.
- Hiding columns by the list's own width (a container query) instead of by
  selection. That would also drop columns under 72rem, where the panel follows
  the table and the brief keeps every column. It would also drop them on a
  phone, where the table may scroll instead.
- Keeping the empty panel beside the list. The seven columns then need 900 to
  976 px in 672 (1440 px) or 624 (1280 px), so the list scrolls sideways before
  any decision is open.

## Consequences

- Rows are 61 to 83 px tall on tm_example, against 1404 px before.
- Opening a decision in the list narrows the table and drops three columns. The
  map keeps its layout, since its panel was already beside it.
- Screenshots of the List with a decision open, at 1440 and 375 px, light and
  dark, on tm_example's real log, are in
  `docs/screenshots/decisions-map-redesign/list-selected-*.jpg`.
