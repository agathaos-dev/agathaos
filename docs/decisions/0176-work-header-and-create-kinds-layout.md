# 0176. The project selector and the Create page's kinds, kept from the global label rule

- Status: Accepted
- Date: 2026-11-02
- Source: Agatha task "Fix: Create page and project picker layout broken by the
  global label rule; /create returns 404 on reload" (`sha256:e931c727…`). Bug
  fixes allowed under the UX v1 freeze (record 0172), after records 0174 and 0175.

## Context

The global `label` rule (`web/src/styles.css`) makes every label a column that
grows to `14rem` (`flex: 1 1 14rem`), which the filter forms rely on. Two labels
of phase 15 task 25 inherited it:

- `label.project-picker`, the selector of the Work views' header row, when the
  node holds more than one project: it grew to fill the row, centered its
  select, dropped its "/" under it and pushed the title to the right edge.
- each kind of the Create page (`fieldset.create-kind > label.check`), in a
  column flex: each label grew to 224 px.

The checks of the time ran the header with one project only (a `<p>`, not a
label), so neither showed. `/create` answered 404 on a reload on the maintainer's node:
`create` was in `WEB_PAGES` since #108, but the running `agatha serve` had
started before the runtime checkout moved to that commit.

## Decision

- **Scoped selectors, the global rule unchanged.** `.project-picker` is a row
  that takes its content's width (`flex: none; flex-direction: row`), so the
  header reads `[project ▾] / Board`, Technical details at the far right.
- **The kinds are cards.** `.create-kind` is a grid of two columns that stacks
  under 16rem per card. Each `label.check` is a card (border, surface, pointer,
  a focus ring and a checked frame like Appearance's swatches): the radio over
  two rows, then the name over its one line. The selector names `label.check`
  so it outranks `label:has(> input[type="radio"])`, whose row gap would add 8 px.
- **Guards.** `web/a11y/views.ts` adds "board, two projects" and "create, two
  projects" (a node with a second project, `TWO_PROJECTS_INFO`), so every check
  of every view (axe in eight themes, overlap, spill, grid) covers the selector.
  `layout.a11y.tsx` checks, at 1440x900 in light and dark: the selector, "/" and
  the title on one row in that order; each kind under 80 px, side by side; on a
  phone, stacked. `web.test.ts` checks that every path of `routes.ts` is in the
  node's `WEB_PAGES` and every entry there is a page of the app;
  `test_serve.py` that each `WEB_PAGES` entry serves `index.html`.

## Alternatives considered

- Change the global `label` rule to opt in to growing (a class on the filter
  forms): broader, touches every form under the freeze.
- A label without a select (a button opening a menu) for the selector: a new
  control, not a fix.

## Consequences

- A new page in `routes.ts` fails `pnpm test` until the node serves it.
- A running `agatha serve` serves the pages of the code it started with: after
  the runtime checkout moves, restart it.
