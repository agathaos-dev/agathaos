# Agatha OS brand in the web app

The source is the brandbook `agatha-os-brandbook.pdf` (version 1, October 2026,
by Luis Fuentes). This page holds the rules the UI applies. The values live in
`web/src/tokens.css`, the only file of the web app with color values
(`web/src/tokens.test.ts` enforces it and checks every contrast pair below).

## Name

- In running text, write **Agatha OS** the first time (capital O and S, one
  space), then **Agatha**.
- The logotype is "Agatha" in Bold and "OS" in Regular: "OS" reads as a surname
  and does not compete with the name. "OS" is ciruela on light backgrounds and
  mostaza on dark ones. The logotype has no tagline.

## Color

| Token | Value | Use |
| --- | --- | --- |
| berenjena | `#3C1E40` | Brand color, icon, dark backgrounds; primary buttons in light |
| mostaza | `#E3B23C` | Accent and signals; "OS" on dark |
| ciruela | `#7A5A7E` | Secondary text; "OS" on light; field borders |
| papel | `#F6F1E7` | Light background |
| tinta | `#1E0F20` | Main text; dark background |
| línea | `#E3DCD0` | Borders and dividers |

Proportions: papel 50%, tinta 25%, berenjena 15%, ciruela 6%, mostaza 4%.

State colors:

| Token | Value | Use |
| --- | --- | --- |
| señal | `#E3B23C` | What needs a person's attention, always with tinta text |
| mostaza texto | `#7E5A0A` | Mostaza that reads as text on papel |
| éxito | `#2A7354` | Gate passed, done |
| error | `#B3261E` | Errors and violated rules only |

Gradient `#26122A → #5B2B5E → #8E4E6E`: only the secondary icon and banners (in
the app, the logo's mark in the dark theme).

Rules:

- **Mostaza only for what needs a person's attention**: a signal, a severity, a
  conflict, a blocked task. Never decoration.
- **Red only for errors and violated rules**: a failed gate, a dispute, an error
  message, a destructive action. A severity or a conflict is attention, not an
  error, so it is mostaza.
- Mostaza on papel (1.7:1) is never text: in light, use mostaza texto.

## Contrast

WCAG 2.2 AA: 4.5:1 for text, 3:1 for large text, icons and component
boundaries. From the brandbook:

| Pair | Contrast | Use |
| --- | --- | --- |
| White on berenjena | 14.5:1 | Text, isotipo |
| Tinta on papel | 16.3:1 | Main text |
| Ciruela on papel | 5.2:1 | Secondary text |
| Mostaza on berenjena | 7.4:1 | Accent on dark |
| Tinta on mostaza | 9.4:1 | Mostaza badges and buttons |
| White on gradient (light end) | 6.1:1 | Secondary icon |
| Mostaza on papel | 1.7:1 | Never as text |

Each pair the app draws text with is checked in every theme by
`tokens.test.ts`, the navigation bar's included.

## Themes

Since P15.10 both themes come from the brandbook alone (they replace the
Solarized-like themes of P15.9):

- **Light, "papel"** (the default): papel page, `#FFFCF6` cards and panels with
  línea borders, tinta text, ciruela secondary text. Primary buttons berenjena
  with white text; secondary buttons a `#CFC5B5` border with berenjena text.
  Mostaza marks what needs attention, with tinta text; mostaza as text on light
  is `#7E5A0A`.
- **Dark, "berenjena de noche"**: tinta page, `#2A1730` cards and panels, papel
  text. Primary buttons mostaza with tinta text; secondary buttons a `#5E4264`
  border with papel text.
- **Navigation bar**: berenjena across the whole width in both themes, papel
  text, mostaza for the current page (also medium and marked on the left) and the inbox
  count. In dark a 1px `#4E2D53` bottom line sets it above the page. Solid
  berenjena rather than the gradient: mostaza on the gradient's light end is
  below 4.5:1.
- The app follows `prefers-color-scheme` until the person picks a theme in
  Settings → Appearance (or, before signing in, with the icons in the bar: sun:
  light, moon: dark, monitor: the system's); the choice is kept per browser
  (`localStorage`, key `agatha.theme`) and applied before the first render.

### Eight themes with personality (decision 0181)

Our own theme, **Cool design by ourselves**, is the brand: papel in light,
berenjena de noche in dark, Atkinson, today's shapes, and the default ("as the
system is"), with "always light" and "always dark" beside it. The seven others
are product themes that may change color, font and shape (`docs/decisions/0181`):
Corporate bored (grey, navy sidebar, Arial, 2px corners), Hacker3000 (black,
phosphor green, JetBrains Mono, square outlined buttons, a block caret and a
blinking cursor after the page title that reduced motion removes), Melancholic
poetic sunset (dusk violet and peach, Fraunces italic headings, pill buttons),
Deep work abyss (near-black blues, bioluminescent cyan, Inter), Touch grass
(sage and moss, Nunito, soft corners), Synthwave overtime (night purple, neon
pink and cyan, Space Grotesk) and No-excuses contrast (black and white, AAA
text, larger text, 3px borders, a thick blue focus ring). Names stay in English
in every language; each tagline is translated and shows only in Appearance.
None of the seven takes a brand color: the logo, the current page and Create
take the sidebar's own colors, and an amber of each theme's own marks what
needs attention. Red still means an error, each with its own hue.

### Product colors

Colors the app uses that are not in the brandbook, derived from it
(`web/src/tokens.css`). Contrast at WCAG 2.2 AA: 4.5:1 for text, 3:1 for field
borders. The two field borders are the one adjustment to the approved palette:
`#CFC5B5` and `#5E4264` reach only 1.5:1 and 2.1:1, so fields use them moved
toward tinta (33 %) and papel (18 %), the least that reaches 3:1; buttons keep
the approved values.

| Theme | Color | Use | Contrast |
| --- | --- | --- | --- |
| Light | `--papel-panel` `#FFFCF6` | Cards and panels | Tinta on it 17.9:1 |
| Light | `--linea-control` `#CFC5B5` | Button borders | 1.5:1 on papel (a label identifies a button, WCAG 1.4.11) |
| Light | `--linea-campo` `#958984` | Field borders | 3.0:1 on papel, 3.3:1 on panels |
| Light | `--ciruela-oscura` `#5A4560` | Body copy on cards | 8.4:1 |
| Light | `--exito-fondo` `#E3EFE8` | Success chips and messages | Éxito on it 4.8:1 |
| Light | `--error-fondo` `#F7E3E1` | Error chips and messages | Error on it 5.3:1 |
| Light | `--chip-texto` `#5B2B5E` on `--chip-fondo` `#EDE6EE` | Neutral and in-review chips | 8.8:1 |
| Dark | `--noche-panel` `#2A1730` | Cards and panels | Papel on it 14.8:1 |
| Dark | `--noche-linea` `#452A4B` | Lines between panels | Decorative |
| Dark | `--noche-control` `#5E4264` | Button borders | 2.1:1 on tinta (a label identifies a button) |
| Dark | `--noche-campo` `#79627C` | Field borders | 3.4:1 on tinta, 3.0:1 on panels |
| Dark | `--noche-texto-2` `#C9B8CC` | Secondary text | 9.8:1 on tinta, 8.9:1 on panels |
| Dark | `--noche-cuerpo` `#DCCFDD` | Body copy on cards | 11.1:1 |
| Dark | `--noche-exito` `#7FD1A8` on `--noche-exito-fondo` `#1E3A2E` | Success | 6.8:1; 9.2:1 on panels |
| Dark | `--noche-error` `#F2958D` on `--noche-error-fondo` `#45161A` | Errors; danger buttons with tinta text | 6.8:1; tinta on it 8.3:1 |
| Dark | `--noche-chip` `#D9B8DD` on berenjena | Neutral chips, links | 8.2:1; 10.4:1 on tinta |
| Dark | `--noche-nav-linea` `#4E2D53` | The bar's bottom line | Decorative |

## Layout

One page grid for every view and the bar: `--page-max` (68rem) and `--gutter`
(24 px, 16 px on narrow screens). Spacing comes from the scale `--space-0` to
`--space-7` (2, 4, 8, 12, 16, 24, 32, 48 px). The Board alone reaches past the
grid to the window's right edge and scrolls sideways.

## Type

- Text: **Atkinson Hyperlegible Next**, Regular, Medium, SemiBold and Bold.
  Titles 24 to 48 px SemiBold; emphasis inside text Medium; text 15 to 17 px
  Regular (the app uses 16 px). Hierarchy comes from size and color, not
  weight (record 0202). Bold stays for the logotype. Themes whose font ships
  only Regular and Bold keep Bold for both (`--weight-heading`,
  `--weight-strong` in `tokens.css`).
- Code, ids, hashes and commits: **Atkinson Hyperlegible Mono**, 13 to 14 px.
- Both are under the SIL Open Font License and bundled with the app
  (`@fontsource` packages, built into `web/dist/assets`): the node serves them,
  and no request leaves it to load a font, so the app works offline. The
  node's Content-Security-Policy (`default-src 'self'`) would block any other
  origin anyway.
- The other themes' fonts (decision 0181) are bundled the same way, Latin and
  Latin Extended only, and loaded only once their theme is drawn: JetBrains
  Mono, Fraunces (italic Bold, headings), Inter, Nunito and Space Grotesk, all
  under the SIL Open Font License 1.1. Corporate bored uses the system's Arial.

## Logo and favicon

- Isotipo: a schnauzer seen from the front, with a halo; the brows and the
  bridge of the nose form the "A". One ink, always complete (halo, ears, brows,
  nose, beard). Minimum 24 px on screen; below 32 px use the favicon.
- `isotipo.svg` here and `web/src/logo.tsx` hold the isotipo **extracted from
  the vector brandbook PDF** (page 12, "Berenjena sobre papel"). It is not the
  kit's file: the kit folder `agatha-os-elementos` did not exist yet. Replace
  both with the kit's SVG once it does.
- In the navigation bar, the isotipo sits in white without its square, as on
  the brandbook's cover, followed by the logotype set in Atkinson Hyperlegible
  Next: "Agatha" Bold white, "OS" Regular mostaza. The brandbook's logotype
  artwork is raster in the PDF, so the app sets it as text.
- Favicon (`web/public/favicon.svg`, and PNG at 16, 32, 48 and 64 px): the
  isotipo enlarged in white inside a berenjena circle, as the brandbook shows.

## Voice

- Clear and direct. No advertising language, no exclamation marks, no emoji.
- Humor only in empty states (and terminal messages, release notes, social
  media), and sparingly: "Nothing pending. Agatha is still watching."
- Never humor in errors, security alerts, reports for auditors, contracts,
  pricing or reference documentation: there the tone is neutral and precise.
- Name what happened and what to do: "3 decisions wait for your signature",
  "PR 482 breaks the rule «payments does not depend on inventory»".

## Strings and languages

Every string the app shows lives in `web/src/i18n.ts` (and the signing
sentences in `web/src/explain.ts`), in English, Spanish and Brazilian
Portuguese. `web/src/i18n.test.ts` fails when a key or a placeholder is missing
from a locale, when a component shows a literal string (JSX text, an
`aria-label`, `title`, `placeholder`, `label` or `hint`, a string child, a
message's `text`), or when a string breaks a rule below. The logotype and
three example values (two paths and a URL) are its only allowed literals.

Terms, kept the same across the app:

| English | Español | Português (Brasil) |
| --- | --- | --- |
| role | rol | função |
| key (signing or encryption) | clave | chave |
| security key | llave de seguridad | chave de segurança |
| passkey prompt | solicitud de passkey | solicitação de passkey |
| trace level | nivel de traza | nível de rastreamento |
| merged (pull request) | integrado | mesclado |
| Drafts to sign, Settings (page names) | Borradores por firmar, Ajustes | Rascunhos para assinar, Configurações |
| Work, Settings (areas of the sidebar) | Trabajo, Ajustes | Trabalho, Configurações |
| My account, Team, Connections, Repos, Appearance (sections of Settings) | Mi cuenta, Equipo, Conexiones, Repos, Apariencia | Minha conta, Equipe, Conexões, Repos, Aparência |

- Quotes: “ ” in English and Portuguese, « » in Spanish.
- In Portuguese, Agatha is feminine: "a Agatha", as in "A Agatha segue atenta".
- The CLI follows the same voice in lowercase sentences; its empty state is
  "nothing to sign. Agatha is still watching."
