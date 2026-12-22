# 0202. Visual polish of the web app: weights, one active state, quiet Board tags, Progress chart

- Status: Accepted
- Date: 2026-11-18
- Source: Agatha task "Visual polish of the web UI: weights, one active state in
  the sidebar, quiet Board tags, Progress chart and figures"
  (`sha256:349253c0…`). The maintainer approved items 1 to 5 of the audit on 2026-11-18.
  Web only: nothing here changes core, the node, the event format or the
  node's routes.

## Context

An audit of Inbox, Board and Progress against the unslop checklist
(github.com/heydamir/unslop, CC BY 4.0) found minor points only: no emoji,
exclamation marks, hype, glows, gradient text, uppercase tracked labels or
idle animation, and spacing already on the 4 px scale. What it found:

1. Hierarchy by weight: 15 rules at 700 and about 20 at 600, every card title
   and heading bold, so nothing stood out.
2. The sidebar marked the current place twice: the area bold, the page bold in
   mostaza with a bar.
3. Each Board card repeated its initiative as a tinted block that competed
   with the title.
4. The tasks-per-week chart had no week names, no grid and every bar in the
   accent.
5. Each initiative's "N% complete" was bold, a second heading on every row.

The eight themes (decision 0181) had to stay as they are.

## Decision

- Two weight tokens per theme in `tokens.css`: `--weight-heading` (600) for
  headings, avatars and titles, `--weight-strong` (500) for emphasis, the
  sidebar's current area and page, `strong`, `b` and `th`. `main.tsx` loads
  Atkinson Next at 500 and 600. Corporate bored, Hacker3000, Melancholic
  poetic sunset, Deep work abyss, Touch grass and Synthwave overtime load their
  font only at 400 and 700, so they set both tokens to 700 and draw as before.
  Ours (light and dark) and No-excuses contrast get the lighter weights. The
  logotype keeps Bold (brandbook).
- Sidebar: the page keeps mostaza and the bar on the left; the area around it
  is only medium.
- Board card: the initiative is a muted line in the code size, no background.
- Throughput chart: past weeks in `--field-border`, the latest week in the
  accent, a dashed mid grid line and an axis line, counts in mono with tabular
  figures above each bar, and the first and last week's dates under the axis.
- "N% complete" is tabular at weight 400, except in the project's own heading.

## Alternatives considered

- One weight for every theme: would have drawn the 400/700 themes with
  synthesized or Regular faces, changing their look.
- Muted text color for past bars: in berenjena de noche it is nearly the
  accent, so the latest week did not stand out.
- A surface step for the sidebar's current page: added a second new mark
  instead of removing one.

## Consequences

- A new rule that needs emphasis uses `var(--weight-strong)` or
  `var(--weight-heading)`, not a number, so every theme keeps its weights.
- The first page loads two more font files (Atkinson Next 500 and 600, Latin
  and Latin Extended), served by the node like the others.
- The throughput chart's test pins the accent on the latest week and the
  dates under the axis.
