# 0168. Eight themes, chosen from a grid of previews in Appearance

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "Eight themes to make the app more fun, chosen in
  Settings → Appearance" (`sha256:f4541c33…`), session `sha256:d7ad012e…`.
  Number 0168: 0167 went to phase 15 task 19.

## Context

The web app had two themes from the brandbook (phase 15 task 10), "papel" and "berenjena
de noche", plus the system's. The maintainer asked for eight themes that make the app more
fun, each passing the contrast checks of `tokens.test.ts`, with mostaza still
meaning "needs attention" and red still meaning "error".

## Decision

- Theme ids are English (docs/ARCHITECTURE.md, invariant 7): `light` (Papel), `dark`
  (Berenjena de noche), `mustard`, `terminal`, `ocean`, `forest`, `sunset`,
  `contrast`. The first two keep their ids so a choice stored before phase 15 task 20
  still applies. The names shown are in i18n (`look.*`).
- Each theme is one `[data-theme="<id>"]` block in `tokens.css` that sets every
  semantic token; color values of the six new themes are written in their
  block, since they are product colors, not brand values. The system rule is
  now `:root:not([data-theme])`, so under a dark system a chosen theme takes
  none of berenjena de noche's values.
- The selector has no `:root`, so the same block also scopes a theme to an
  Appearance preview (`data-theme` on the preview), and the grid draws each
  theme with its real tokens whatever the page's theme. Papel's block is
  `:root, [data-theme="light"]`; berenjena de noche's block repeats the bar
  tokens for the same reason.
- The bar and the sidebar stay dark in every theme: the logo keeps the
  brandbook's white isotipo, white "Agatha" and mostaza "OS" on a dark
  background, which themes do not change (`--logo-*` and `--mark` are never set
  by a theme). Sunset's gradient is a new token, `--nav-fill` (`--nav-bg` in
  the others), and every text of the bar is checked against each stop.
- `tokens.test.ts` checks every pair in every theme, that each theme sets every
  semantic token, that `--signal` has a mustard hue and `--error`/`--danger` a
  saturated red hue 25° or more from mustard and from the theme's colored
  accents.
- Terminal sets `--font-text` to the mono font. Its blinking cursor after the
  page title is an `::after` with empty alternative text, so screen readers
  skip it; under `prefers-reduced-motion` it is not drawn at all (`content:
  none`), rather than drawn still.
- High contrast sets `--focus-width` to 4px.
- Appearance's themes are native radio buttons (visually hidden) inside labels
  with a preview: one group, arrows move and choose, Tab lands on the chosen
  one, the chosen card has a check mark and a thicker border besides its color.
  The bar's quick switch (pages before signing in) keeps its three buttons;
  while one of the six other themes is on, none of them is pressed.
- The axe check of `pnpm test:a11y` runs every view in all eight themes; the
  screenshots add Inbox, Board and Task page in all eight.

## Alternatives considered

- Spanish ids (`papel`, `mostaza`…): rejected by invariant 7, and they would
  have dropped the stored `light`/`dark` choices.
- A bar in each theme's color (a light bar in Mostaza or Bosque): the logo
  would need "OS" in ciruela on light, a logo change the brief rules out.
- Previews drawn from fixed preview colors in `styles.css`: duplicates every
  theme's values; scoping the theme blocks to the preview reuses them.
- Keeping the Terminal cursor still under reduced motion: the brief asks that
  reduced motion turn it off.

## Consequences

- A new theme is one `[data-theme]` block, one id in `theme.ts` and its names in
  i18n; `tokens.test.ts` then checks its pairs and hues and `pnpm test:a11y`
  runs axe on every view in it, so a theme cannot land below WCAG 2.2 AA.
- A view that adds a semantic token must set it in all nine blocks (papel,
  berenjena de noche twice, six more): the test of complete blocks fails
  otherwise.
- The a11y suite runs every view in eight themes instead of two, about a
  minute and a half on a laptop.
