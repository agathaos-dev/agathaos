# Accessibility checks

`pnpm test:a11y` opens every view of the app in headless Chromium (Vitest browser
mode, `../vitest.a11y.config.ts`) and checks it at WCAG 2.2 AA
(`docs/decisions/0155`):

- `views.a11y.tsx`: axe-core finds no violation in any look (the eight themes,
  ours in light and dark; `docs/decisions/0181`), and nothing says something by
  color alone; motion stops under `prefers-reduced-motion`, the Hacker3000
  theme's cursor included.
- `layout.a11y.tsx` (`docs/decisions/0156`): at 1280, 1024, 768 and 375 px no
  two pieces of content overlap, no text spills out of its box, the page never
  scrolls sideways, every view sits beside the sidebar or, before signing in, in
  one centered panel; the Board scrolls sideways by trackpad, Shift+wheel and
  keyboard; Appearance's grid of themes works by keyboard and remembers the
  choice, which the pages before signing in follow, and every theme font comes
  from the app's own origin.
- `navigation.a11y.tsx` (`docs/decisions/0173`): Inbox → Board → a task → back
  stays in one document, the sidebar never leaves the DOM, the new page's
  heading takes the focus and back restores the scroll.
- `keyboard.a11y.tsx`: Tab reaches every control of every view with a visible
  focus in every theme, and a keyboard-only path signs in, acts on the inbox,
  signs a draft, adds a passkey and founds an organization on Get started.
- `return.a11y.tsx` (`docs/decisions/0197`): the "Return to this decision"
  dialog, open and filled in, has no violation in any look; it is a modal
  alertdialog described by its warning, Tab stays inside it with a visible
  focus, and Escape closes it with the focus back on its button.

The first time, install the browser: `pnpm exec playwright install chromium`.
Failure screenshots land in `web/.vitest/` (ignored by git).

Screenshots for a review: `AGATHA_SCREENS=<folder> pnpm test:a11y` runs
`screens.shot.tsx` instead of the checks and writes every view in papel and
berenjena de noche, and Inbox, Board and Task page in every look, to
`web/.screens/<folder>/`.

## Adding a view

Add an entry to `VIEWS` in `views.ts`: the path the app opens, the node routes
the view reads (`METHOD /path` without the query, answers from `fixtures.ts`),
`signedIn: false` for a page without a session, and a text that shows the view
has loaded (a text of the view itself, not of the navigation). Both checks pick
it up; they start once the view stops calling the node. A route the view calls that the entry does
not answer fails the check, so a fixture cannot go silently stale.
