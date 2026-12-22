# 0156. Visual polish: navigation bar, Solarized-like themes, one grid (phase 15 task 9)

- Status: Accepted
- Date: 2026-10-29
- Source: Agatha task "Visual polish from the maintainer's review"
  (`sha256:428135f8…`), session `sha256:74223d17…`.

## Context

After trying the phase 15 web app, the maintainer asked for the brandbook's logo without
its tile, a berenjena navigation bar, themes close to Solarized, an icon theme
switch, one page grid with nothing overlapping, and a wider Board that scrolls
sideways. The old dark theme (tinta and berenjena) read as red.

## Decision

- **Navigation bar**: `Shell` (`web/src/ui.tsx`) is a full-width `header`
  outside `main`, solid berenjena in both themes (`--nav-bg`), papel text,
  mostaza for the current page (also bold and underlined, so not by color
  alone) and the inbox count. Solid berenjena, not the gradient: mostaza on the
  gradient's light end is below 4.5:1.
- **Logo**: the white isotipo without its square, "Agatha" Bold white, "OS"
  Regular mostaza (the brandbook's horizontal logo on dark).
- **Themes** (`web/src/tokens.css`): light is papel with Solarized base3 panels,
  base02 text and base01 secondary text; dark is base03 with base02 panels.
  Solarized's base0 and base1 are below 4.5:1 on base02, so dark text is base1
  lifted (`--solar-base1-claro`) and secondary text is base1. Brand colors stay
  as accents (berenjena or lila links and primary buttons, mostaza signals, red
  errors, green success). `tokens.test.ts` checks every pair, the navigation
  bar's included.
- **Theme switch**: a group of three icon buttons (sun, moon, monitor) with
  `aria-pressed`, each named and with a tooltip on hover and keyboard focus
  that Escape hides (WCAG 1.4.13). The per-browser memory (`theme.ts`) is
  unchanged.
- **Grid and spacing**: one `--page-max` (68rem) and one `--gutter` (24 px,
  16 px under 40rem) for `main` and the bar's content. Every margin, padding
  and gap of `styles.css` comes from the scale `--space-0` to `--space-7`
  (2, 4, 8, 12, 16, 24, 32, 48 px); `tokens.test.ts` fails on any other value.
- **Board**: the row of columns reaches past the grid to the window's right
  edge less the gutter, measured in container units of `.app`. Columns keep a
  14rem minimum. The row is a focusable region (arrow keys scroll it), and a
  Shift+wheel turns sideways where the system does not do it already.
- **Checks**: `web/a11y/layout.a11y.tsx` (in `pnpm test:a11y`, so in CI) opens
  every view at 1280, 1024, 768 and 375 px and fails when two pieces of content
  (text, links, controls, badges, ids) cover each other, when text spills out of
  a button, badge, panel or card, when the page scrolls sideways, or when `main`
  leaves the bar's grid. It also tests the Board's scrolling (trackpad,
  Shift+wheel, keyboard) and the theme switch by keyboard with its memory.
- **Screenshots**: `AGATHA_SCREENS=<folder> pnpm test:a11y` writes every view
  at 1280 px in both themes, and the Board and inbox at 768 and 375 px, to
  `web/.screens/<folder>/` (ignored by git) for review.

## Alternatives considered

- The gradient as the bar's background: rejected for mostaza's contrast.
- Pure Solarized greys for text: below AA on base02 panels.
- A select or a single cycling button for the theme: the maintainer asked for icons, and
  a group of pressed buttons shows the current choice without opening anything.
- A Playwright test in Python for the overlap check: the a11y Vitest browser
  suite already renders every view with fixtures in CI.

## Consequences

- A new view is checked for overlaps and the grid as soon as it is in
  `web/a11y/views.ts`, at four widths.
- A new spacing value must be one of the scale, and a new color pair must be
  added to `tokens.test.ts`.
- The maintainer's message names the themes the other way round ("darkmode más parecido a
un solarizado claro y light solarizado oscuro"). This builds dark like Solarized
Dark and light like Solarized Light, as the task's brief reads it; the PR's
screenshots let anyone confirm or flip it.
