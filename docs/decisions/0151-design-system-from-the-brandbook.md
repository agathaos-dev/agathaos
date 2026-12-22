# 0151. Design system from the Agatha OS brandbook (phase 15 task 1)

- Status: Accepted
- Date: 2026-10-29
- Source: Agatha task "Design system from the Agatha OS brandbook"
  (`sha256:9bc38be0…`), session `sha256:bddaf8d8…`.

## Context

The web app had one style sheet with ad hoc colors and system fonts. Phase 15
starts from the brandbook *Agatha OS* (version 1, October 2026), copied to
`docs/brand/`. Its kit folder (`agatha-os-elementos`, with `tokens.css`, the
SVGs and the fonts) does not exist yet.

## Decision

- `web/src/tokens.css` holds every color: the brand values, the state colors,
  the gradient, and per theme the semantic tokens the views use (`--bg`,
  `--surface`, `--text`, `--muted`, `--accent`, `--signal`, `--ok`, `--error`,
  ...). `styles.css` uses only the semantic tokens. `tokens.test.ts` fails on a
  hex color anywhere else in `web/src` or `index.html`, and checks every text
  pair at 4.5:1 and every boundary at 3:1 in both themes.
- Themes: light by default; dark from `prefers-color-scheme`; a select in the
  header stores Light or Dark per browser (`data-theme` on `<html>`, applied in
  `main.tsx` before the first render). The dark block appears twice in
  `tokens.css` (system preference, manual choice); a test keeps them equal.
- The dark theme needs tones the brandbook does not name (its state colors are
  under 4.5:1 on tinta). They are derived from the brand hues and named in
  `tokens.css`.
- Severity, conflicts and blocked tasks move from red to mostaza: the brandbook
  keeps red for errors and violated rules.
- Fonts come from the `@fontsource/atkinson-hyperlegible-next` and
  `@fontsource/atkinson-hyperlegible-mono` packages (SIL OFL), bundled by Vite.
- The isotipo is extracted from the vector PDF (page 12) into
  `docs/brand/isotipo.svg` and `web/src/logo.tsx`; the favicon is built from it.
  The logotype artwork is raster in the PDF, so the header sets "Agatha OS" in
  the brand font.
- Base components in `web/src/ui.tsx`: `Shell` (logo, navigation, theme
  switch), `Button` (primary, secondary, danger), `Badge` (tones), `Panel`,
  `Field`, `EmptyState`, `Id` (mono, with copy), next to `Message` in
  `feedback.tsx`. Every button of the views is a `Button`, and the empty states
  are `EmptyState`. The views keep their layout and markup otherwise: phase 15 tasks 2 to 5 restructure them on these components.
- Vitest runs with `css: true` so `tokens.test.ts` can read the style sheets as
  text.

## Alternatives considered

- **Load the fonts from Google Fonts**: rejected; the node serves the app
  offline and its CSP allows only its own origin.
- **A temporary mark instead of the isotipo**: not needed; the PDF is vector.
- **Theme stored in the log, per person**: a theme is a device preference, and
  writing it would make an event for nothing.
- **A CSS-in-JS or utility framework**: rejected; plain CSS with custom
  properties is enough and adds no dependency.

## Consequences

- A new color is a token in `tokens.css` with its contrast pair in
  `tokens.test.ts`; the test fails otherwise.
- When the brand kit arrives, its SVGs replace `docs/brand/isotipo.svg`,
  `web/src/logo.tsx` and `web/public/favicon*`, and its `tokens.css` is checked
  against the values here.
- phase 15 tasks 2 to 7 build their views on `ui.tsx`.
