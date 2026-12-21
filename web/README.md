# web

Agatha web app (React + TypeScript + Vite): inbox, board, task and decision
views. Specifications: `docs/specs/04-decisions-inbox.md` and
`docs/specs/06-web-queues-connectors-report.md`. Built from phase 4.

What exists (dogfood Block A, `docs/decisions/0035`, `0036`; phase 4, `0054`,
`0058`, `0060`; phase 6, `0109`, `0113`, `0121`, `0122`):

- `/` (home): the inbox of the node's person in each team, in the order core's
  projection gives it, with kind, severity, scope, anchors and evidence. A
  proposed decision is signed for one alternative or rejected, a signal is
  handled, a task proposal becomes a task: each action asks the node for a
  person draft and opens `/sign?draft=<short id>` to sign it with the passkey.
  `agatha inbox` prints a one-use link to it.
- `/t/<team>/decisions/<id>` (decision 0058): one decision with its
  alternatives (recommended, in force), state, history as a supersession chain
  (each step linked to the ones it supersedes and that supersede it), anchors,
  rule and gate results. Deciders sign an alternative or reject a proposed
  decision, or supersede one in force, through a draft and `/sign`, which links
  back. Inbox decisions and decision conflicts link here.
- `/t/<team>/tasks/<id>` (decision 0060): one task with its computed state and
  why it holds, one timeline in canonical order (sessions with their summaries
  when the node returns them, attempts, deliveries, evidence, gate
  evaluations), PRs per repository, evidence, gate results, decisions in its
  scope and anchors. No control moves its state; a dev or decider of its
  initiative cancels it through a draft and `/sign`, which links back. Inbox
  items and the Decision view link the tasks they name.
- Briefs (decision 0121): the Task view shows the task's brief (Markdown
  rendered by `src/markdown.tsx` into elements, never HTML; decision 0122)
  with who wrote it, the decisions it implements with their rationale and
  implementation, open questions and dependencies, and a form that drafts a
  `task.updated` (title, decisions, brief). The Decision view shows the
  rationale and the implementation with the tasks that implement it.
  `/t/<team>/initiatives/<id>` shows an initiative's brief and tasks and drafts
  a new brief (`initiative.updated`).
- `/register`: creates the founder's passkey (WebAuthn ES256, RP ID
  `localhost`) and signs `team.created`.
- `/sign`: lists the node's person drafts (readable summary and the short id
  the CLI prints), signs them with `navigator.credentials.get` or discards them.
- `/settings` (decision 0066): members, roles and keys. The person adds a
  second passkey (in this browser, or on another device through a one-use
  link), revokes keys and roles after core's warnings, adds a person with a
  role, grants roles and makes invitation links, each through a draft and
  `/sign`, which links back. `agatha settings` prints a one-use link to it.
- `/invite`: exchanges an invitation code for a session that only creates the
  invited member's passkey; the node's person signs its registration.
- The page exchanges the one-use entry code in the URL fragment (`#s=...`) once
  for an account session in an HttpOnly cookie (30 days from its last use,
  every tab; docs/decisions/0160), keeps no token, moves itself from
  `127.0.0.1` to `localhost`, and computes no state: the node builds and checks
  every event. Settings lists the signed-in devices and signs one out.
- Design system (phase 15, `docs/decisions/0151`, `docs/brand/README.md`):
  colors, fonts and shapes per theme only in `src/tokens.css` (eight themes,
  `docs/decisions/0181`, chosen in Settings → Appearance and kept per browser),
  Atkinson Hyperlegible Next and Mono and each theme's font bundled with the
  app, the isotipo in `src/logo.tsx`, the favicon in `public/`, and the base
  components in `src/ui.tsx`. `src/tokens.test.ts` fails on a color outside
  `tokens.css` and on a text pair under WCAG 2.2 AA.
- Every string is in `src/i18n.ts` in `en`, `es` and `pt-BR`; a test checks
  that the three have the same keys and placeholders.
- Component tests (`*.test.tsx`) run in happy-dom with Testing Library
  (`docs/decisions/0055`); the others run in Node.
- Accessibility (phase 15, `docs/decisions/0155`, `a11y/README.md`):
  `pnpm test:a11y` checks every view in headless Chromium with axe-core at
  WCAG 2.2 AA in every theme, and walks them by keyboard. A new view is one
  entry in `a11y/views.ts`.

`agatha serve` serves `web/dist` at `http://localhost:7340` (or `--web-dir`,
`AGATHA_WEB_DIR`). The browser test of the whole flow is Python:
`node/tests/test_e2e_passkey.py` (Playwright and Chromium's virtual
authenticator); run it after `pnpm build` with
`uv run playwright install chromium && AGATHA_E2E=1 uv run pytest -m e2e`.

Requires Node >= 22.12 and pnpm 12 (pinned in `packageManager`). pnpm 12 is a
native binary that corepack cannot run; install it directly, for example
`corepack disable pnpm && npm install -g pnpm@12.14.0`.

```
pnpm install && pnpm typecheck && pnpm test && pnpm build && pnpm size
```

`pnpm size` fails when the entry chunk reaches 300 kB or any chunk 500 kB
(docs/decisions/0183). The Api keeps its reads and the pages read again when the
tab is shown (`src/api.ts`, `src/refresh.ts`); `src/requests.test.tsx` counts
the requests of loading and moving between pages.

Copyright (C) 2026 Luis Fuentes. Licensed under AGPL-3.0-only; see `LICENSE`.
