# 0178. A label grows to 14rem only in the rows that share it out; Fields spaced, inputs styled

- Status: Accepted
- Date: 2026-11-02
- Source: Agatha task "Fix: Field labels 14rem tall (sign-in email and every
  Field form) from the global label rule" (`sha256:6a90b1f3…`). A bug fix under
  the UX v1 freeze (record 0172), after record 0176.

## Context

The global `label` rule (`web/src/styles.css`) gave every label
`flex: 1 1 14rem`. In a wrapping row that basis is a width; in a column it is a
height. `Field` (`web/src/ui.tsx`) puts its label in `.field`, a column flex, so
every Field label stood 224 px tall with an empty gap before its control: the
sign-in email, Settings → invitations by email, adding a server, Organizations
and Get started. Record 0176 worked around the same rule with scoped overrides
and left the rule in place.

## Decision

- **The rule leaves `label`.** The basis goes only to the labels laid out side
  by side in a wrapping row, found by measuring every view of `web/a11y/views.ts`
  at 1440 and 375 px with its folded parts open: `.grant`, `.team-settings form`,
  `.lookup`, `.inbox-selects`, `.item-actions` and Appearance's
  `fieldset > label.choice`, each a direct child. Every other label kept its box
  to the pixel; only the Field labels changed (224 → 22 px).
- **Workarounds removed.** `flex: none` on `.project-picker` and on the Create
  kinds (0176) and on `details.edit form label` existed only to undo the rule.
  `.project-picker` keeps `flex-direction: row`: the global label is still a column.
- **Guard.** `web/a11y/layout.a11y.tsx` opens every view with a form (sign-in,
  Settings sections, Organizations with its forms unfolded, adding a server,
  Create, Get started, invitation and register pages) at 1440 and 375 px and
  checks that no label is taller than three lines of its text or 80 px, its
  controls aside, and that each Field's control starts within 16 px below its
  label. It fails at main ed6c1a3 on six views at both widths.
- **The forms around it (asked in review of the PR).** Every text input looks
  like the others: `email`, `url`, `password`, `number` and `tel` join the
  rule of `text` and `search` (the sign-in email was a bare native box).
  `.field` takes `margin-block: var(--space-3)`, so a Field stands apart from
  the label, radio, Field or button stacked next to it; in a row (the
  invitation form) every Field has the same margins and they stay aligned.
  Radios and checkboxes take `accent-color: var(--control-accent)`, a token of
  `tokens.css` set to each theme's `--primary` (the color of its buttons)
  instead of the browser's blue.
- **The guard covers them.** The same check fails when a Field is less than
  8 px from what is stacked above or below it, when a text input or textarea
  lacks the field border, or when a radio or checkbox has `accent-color: auto`.
  Without these CSS changes it fails on 13 views at both widths.

## Alternatives considered

- Another scoped override, `.field > label { flex: none }`: the fourth one for
  the same rule, and the next column of labels breaks again.
- A class that opts a row in to growing: touches the TSX of every such form;
  the direct-child selectors give the same result in CSS only.

## Consequences

- A new row of labels that should share its width says so in CSS; a label in a
  column takes its content's height by default.
