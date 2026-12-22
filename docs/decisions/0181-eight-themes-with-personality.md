# 0181. Eight themes with personality; ours is the default, in light or dark

- Status: Accepted
- Date: 2026-11-02
- Source: Agatha task "Eight themes with personality: Cool design by ourselves
  (default), Corporate bored, Hacker3000, Melancholic poetic sunset and four
  more" (`sha256:c1a6ae49…`), session `sha256:296354e2…`. The maintainer asked for it on
  2026-11-02 as an explicit exception to the UX v1 freeze (record 0172) and
  approved the table of eight themes in its brief. Replaces the theme list of
  record 0168; the rest of 0168 (one block per theme, previews scoped by
  `data-theme`, dark sidebar, the hue checks) still holds.

## Context

The eight themes of phase 15 task 20 (record 0168) changed only colors. The brief gives
each theme a name, a palette to start from, a font and a shape, and asks for
fonts bundled with the app, contrast checks on every theme, AAA text for the
contrast theme, and preview cards in Settings → Appearance.

## Decision

- **Ids and migration.** `ours`, `corporate`, `hacker3000`, `sunset`, `abyss`,
  `grass`, `synthwave`, `contrast` (`web/src/theme.ts`). A choice stored under
  a phase 15 task 20 id becomes its new look the first time it is read, and is stored
  again: `light` → `ours-light`, `dark` → `ours-dark`, `mustard` → `synthwave`,
  `terminal` → `hacker3000`, `ocean` → `abyss`, `forest` → `grass`; `sunset` and
  `contrast` keep their ids (with their new looks).
- **Ours offers explicit light and dark.** Appearance shows ours three times:
  "as your system is" (the default: no stored value, no `data-theme`,
  `prefers-color-scheme` picks papel or berenjena de noche), "always light"
  (`data-theme="ours-light"`) and "always dark" (`ours-dark`). Dropping the
  explicit choices would have taken from a person on a dark system the papel
  theme they could pick before, and the migration of `light` and `dark` needs
  somewhere to land. So `data-theme` takes nine looks; `themeOf()` maps each
  choice to its theme. Corporate bored is never a default.
- **Names and taglines.** Names are brand jokes and stay in English in every
  locale (`THEME_NAMES` in `theme.ts`, not i18n). Each card's tagline is i18n
  (`look.<choice>`, en, es, pt-BR) and shows only in Appearance; ours' three
  cards carry "Light or dark, as your soul is", "Always light" and "Always
  dark" in place of a tagline.
- **Tokens.** Every color stays in `tokens.css`. Fonts and shapes are tokens
  too: `--font-text`, `--font-display` and `--font-display-style` (headings),
  `--font-mono`, `--size-base`, the radius scale `--radius-tiny`,
  `--radius-small`, `--radius-medium`, `--radius`, `--radius-card`,
  `--radius-large`, `--radius-pill` and `--radius-control` (buttons),
  `--border-width`, `--focus-width`, `--caret-shape` and `--primary-fill` (a
  primary button's background; Hacker3000's buttons are outlined). Their
  defaults, ours, are set on `:root, [data-theme]` before the theme blocks, so a
  preview of ours or of a theme that does not set one takes ours and not the
  page's. Every literal radius and `1px solid` border of `styles.css` now reads
  one of these tokens; ours keeps today's values (a `0.3rem` and a `0.4rem`
  corner round to 4 and 6 px).
- **Palettes.** The brief's values are used as given for the colors it names;
  the others are derived and checked. Where a theme's accent sits near red,
  its error red moves away instead: sunset's peach (hue 21°) gets a rose error
  `#FF7A9C` (hue 345°), so the hue checks of 0168 keep passing without an
  exception. The sidebar stays dark in every theme.
- **Brand colors only in ours.** None of the seven other themes resolves a
  brand color (berenjena, mostaza, ciruela, papel, tinta, línea, señal, mostaza
  texto) in any token. The logo takes the sidebar's colors (`--logo-name` and
  `--mark` are `--nav-text`, the "OS" is `--nav-active`), and so do the current
  page and the Create button (Hacker3000's is phosphor green, No-excuses
  contrast's black on white). What needs attention keeps an amber (hue 35° to
  55°, checked), but each theme's own, not the brand's `#E3B23C`, with its own
  dark label. The preview card's dot is its theme's accent. Ours keeps the
  brandbook's white isotipo, white "Agatha" and mostaza "OS". Requested by the
  coordinator after reviewing the screenshots.
- **Contrast.** `tokens.test.ts` runs every text pair at 4.5:1 and every
  boundary at 3:1 on all nine looks, the primary label against
  `--primary-fill`; No-excuses contrast's text pairs at 7:1 (AAA). No pair
  failed with the palettes above, so none was skipped or adjusted after the
  fact.
- **Fonts.** Bundled `@fontsource` packages, pinned like Atkinson, all SIL Open
  Font License 1.1 (checked in each package's `package.json`): JetBrains Mono
  (Hacker3000, 400 and 700), Fraunces (sunset headings, 700 italic), Inter
  (abyss), Nunito (grass), Space Grotesk (synthwave). Only the `latin` and
  `latin-ext` subset files, with `font-display: swap`; Corporate bored uses the
  system's Arial and contrast keeps Atkinson. `theme.ts` imports a theme's font
  CSS dynamically when the theme is applied, so Vite builds each into its own
  chunk and a theme's font is fetched only once the theme is drawn. Appearance
  also loads them while it shows, since each card writes its title in its
  theme's display font; that is the one page where all of them are drawn.
- **Appearance.** A grid of cards, each a native radio button (as in 0168)
  whose label holds a preview (sidebar strip, an "Aa" title in the display
  font on the theme's panel, a button in its shape and fill, the mostaza mark),
  the name, and the tagline.

## Alternatives considered

- **Ours as one card that follows the system only.** Fewer cards, but loses
  the explicit light and dark choices people had, and `light`/`dark` would
  have to migrate to "system".
- **One card for ours with a light/dark/system switch inside.** Two radio
  groups for one setting; harder by keyboard and screen reader than ten cards
  in one group.
- **Declare every theme's `@font-face` up front.** Browsers fetch a face only
  when text uses it, but the CSS of every font would ship with the first page;
  dynamic imports keep it out until a theme needs it.
- **Taglines everywhere (sidebar, sign-in).** The brief keeps them to
  Appearance; the rest of the app keeps its copy.

## Consequences

- A theme is a set of tokens in `tokens.css`; a component reads tokens only, so
  a new theme is one block plus its font loader in `theme.ts`.
- The bundle carries the five theme fonts as separate chunks (about 15 to 25 kB
  per woff2 face); a person who never picks those themes never fetches them.
- Hacker3000's primary label is green on a dark fill, so text drawn on the
  accent color takes its own token, `--accent-text` (an avatar).
- Tests:
  - `theme.test.tsx`: every old id migrates and is stored again; the default is
    `system`, i.e. ours; each look applies and survives a reload; theme fonts are
    `@fontsource` Latin/Latin Extended files whose `url()`s are all `./files/` and
    which declare `font-display: swap`; no theme font is imported eagerly.
  - `tokens.test.ts`: contrast pairs for every look (AAA text for contrast,
    Create's label on the sidebar accent), each theme's fonts and shapes, the
    starting palettes, and that no theme other than ours resolves a brand color
    in its primary button, Create, its logo or any other token.
  - `SettingsPage.test.tsx`: the ten cards render with preview, name and tagline
    in en, es and pt-BR, and a stored phase 15 task 20 id shows its migrated card checked.
  - `a11y/`: axe-core and the keyboard walk run on every look; Appearance draws
    each card in its own fonts and shapes; after every look is drawn, every font
    file the page fetched came from its own origin and the five theme families
    loaded.
