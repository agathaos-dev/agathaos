# 0155. Accessibility checks on every view in CI (phase 15 task 7)

- Status: Accepted
- Date: 2026-10-29
- Source: Agatha task "Accessibility: WCAG 2.2 AA checks on every view in
  CI" (`sha256:2a476d34…`), session `sha256:21db99b7…`.

## Context

Phase 15 asks that WCAG 2.2 AA checks pass on every view in CI. The component
tests run in happy-dom, which has no layout and no cascade: axe-core cannot
compute color contrast, target sizes or focus styles there, and the themes are
style sheets. `src/tokens.test.ts` already checks the text color pairs of
`tokens.css`, but not how the views use them.

## Decision

- A second Vitest configuration, `web/vitest.a11y.config.ts` (`pnpm test:a11y`),
  runs `web/a11y/*.a11y.tsx` in headless Chromium through Vitest browser mode and
  `@vitest/browser-playwright`, with the app's own style sheets and fonts.
  `pnpm test` stays in Node and happy-dom.
- `web/a11y/views.ts` lists every view in a fixture state: the inbox empty and
  full (the recorded tm_example inbox), a decision, a task, an initiative, the
  Board, a History, the drafts to sign, Settings (members and gates), the
  organizations, the founder's registration, an invitation, the sign-in page of
  a hosted node, an expired link and a tab without a link; and the views of
  phase 15 task 5 (decision 0154): Get started at each step of the first run, finished and
  on a hosted node, Settings with invitations sent, used and expired, and Add a
  server half done. Each entry is a path,
  the node routes it reads (`a11y/fixtures.ts`, typed by `src/api.ts`) and a
  text that shows it loaded. A route a view calls that the entry does not list
  fails the check. Adding a view is adding an entry.
- For each view, in the light and dark themes: axe-core 4.14 with the tags
  `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22a`, `wcag22aa` finds no
  violation, and no visible element painted in a meaningful color (signal,
  error, danger, success) is without text or a name (WCAG 1.4.1).
- Keyboard: on each view, in both themes, Tab reaches every enabled, visible
  control (one stop per radio group) and each stop shows a focus indicator; and
  one path, keyboard only, signs in with the passkey button, acts on an inbox
  item, signs a draft with the passkey button, adds a passkey in Settings and
  founds the organization on Get started.
- `styles.css` ends motion under `prefers-reduced-motion: reduce`; a check reads
  the rule from the loaded style sheets. The app has no animation today; the
  rule covers the ones later views add.
- Fixes the checks found: the logo's link name now equals its visible text
  (2.5.3); radio buttons and checkboxes sit before their text at 24 by 24 px
  (2.5.8), and the new project's two radio buttons form a group; a Markdown task
  item's checkbox is named by its item (4.1.2). Beyond axe: short ids and hashes
  (`ShortId` in `ui.tsx`) are spelled out one character at a time for screen
  readers, which read "22222222" as a number; error messages are alerts.
- CI's web job installs Chromium with `pnpm exec playwright install --with-deps`
  and runs `pnpm test:a11y` after `pnpm test`. `web/package.json` pins the
  playwright that `pyproject.toml` pins (1.64.0), so both use one browser build.

## Alternatives considered

- **axe in the happy-dom component tests** (`vitest-axe`): no layout, so no
  contrast, target size or focus checks, and no themes.
- **Playwright tests in Python against `agatha serve`** (like the e2e tests):
  real data, but each fixture state needs a log built by events, and the checks
  would sit apart from the web code they check.
- **`@playwright/test` in `web/`**: a third test runner; Vitest browser mode
  reuses the Vite config, React rendering and the same fixtures style.

## Consequences

- A view that breaks AA, hides a control from the keyboard or loses its focus
  outline fails CI. A new view is one entry in `web/a11y/views.ts`; a route it
  reads that the fixture lacks fails too.
- CI's web job installs Chromium for `pnpm test:a11y` (about a minute).
- Automated checks find a part of WCAG failures. Screen reader wording and reading
  order are checked by people in phase 15 task 8's usability session.
