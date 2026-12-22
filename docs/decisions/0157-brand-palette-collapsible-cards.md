# 0157. Brand palette for both themes, wider Board columns, collapsible cards (phase 15 task 10)

- Status: Accepted
- Date: 2026-10-30
- Source: Agatha task "Brand palette for light and dark (replaces
  Solarized), wider board columns, collapsible cards" (`sha256:12b11f78…`),
  session `sha256:2121fea1…`. Supersedes the themes part of 0156.

## Context

The maintainer approved on 2026-10-30 a palette taken only from the brandbook: light
"papel" and dark "berenjena de noche", replacing the Solarized-like themes of
phase 15 task 9. The same review asked for wider Board columns and cards that collapse.

## Decision

- **Tokens** (`web/src/tokens.css`): the brief's values, named as product
  colors (`docs/brand/README.md`, "Product colors"). New semantic tokens where
  one role had two colors across themes: `--primary`/`--primary-text` (berenjena
  and white in light, mostaza and tinta in dark), `--secondary-text`, `--body`
  (body copy on cards), `--chip`/`--chip-bg`, `--ok-bg`, `--error-bg`,
  `--control-border` and `--nav-border`. `--accent` stays for links and
  selections: berenjena in light, `#D9B8DD` in dark, so mostaza keeps meaning
  "needs attention" on dark pages too. State chips are now filled (text on a
  tinted background) instead of outlined.
- **One adjustment to the approved values**: the control borders `#CFC5B5`
  (1.5:1 on papel) and `#5E4264` (2.1:1 on tinta) are below the 3:1 that WCAG
  1.4.11 asks of a field's boundary. Buttons keep them (their label identifies
  them); text fields, selects and checkboxes use them moved toward tinta by
  33 % (`#958984`) and toward papel by 18 % (`#79627C`), the least that reaches
  3:1 on page and panels.
- **Board**: columns are at least 19rem (was 14rem), still on the grid's left
  edge and scrolling sideways. Columns sit on the page color, cards are panels.
- **Collapsible cards** (`web/src/cardFolds.ts`): a button per card with
  `aria-expanded` and `aria-controls`, plus Collapse all and Expand all per
  team's board. A collapsed card keeps its title, its state chip and one line:
  what it waits for, else its latest pull request, else its initiative. A
  column with more than 5 cards starts collapsed, others expanded. The choice
  is kept per browser (`localStorage`, key `agatha.board.cards`, per team: the
  last "all" and each card toggled since); it is presentation only and writes
  nothing to the log.

## Alternatives considered

- Darkening the button borders too: the approved look of the secondary buttons
  would change for no accessibility gain.
- `<details>` per card: its `summary` would hold the title link, and a link
  inside a `summary` is an interactive control inside another.
- Storing the folds per column instead of per card: one card could not be
  opened in a collapsed column.

## Consequences

- No Solarized value is left; `tokens.test.ts` fails if one comes back, and
  checks every text pair at 4.5:1 and the field borders at 3:1 in both themes.
- A view that adds a color picks a semantic token; a new derived color goes to
  the "Product colors" table with its contrast.
- The Board's cards have one button each (the fold); still no control moves a
  task, and folding writes nothing to the log (`BoardPage.test.tsx`,
  `node/tests/test_e2e_board.py`).
- `a11y/views.ts` has a "board, collapsed" view, so axe, the layout and the
  keyboard checks cover both fold states.
