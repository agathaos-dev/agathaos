# 0055. Web component tests with happy-dom and Testing Library

- Status: Accepted
- Date: 2026-10-23
- Source: Agatha session on task "Web: Inbox view"; for review in its PR

## Context

Until the inbox, `web/` tests were plain functions in vitest's Node environment
(i18n, base64url, WebAuthn encoding, API client); the pages were covered only by
the Playwright e2e (`node/tests/test_e2e_passkey.py`). The inbox view has
behavior worth pinning without a node and a browser: items in the node's order,
what each card shows, which draft each action asks for, refusals, waiting
drafts and translations. Vitest 5.0.5 (in use) takes `happy-dom` or `jsdom` as
optional peers and selects the environment per file with a
`// @vitest-environment` comment. Checked on 2026-10-23 in the npm registry:

- `@testing-library/react` 16.3.3 (2026-08-27), peers React 18 or 19 and
  `@testing-library/dom` ^10; `@testing-library/dom` 10.4.2 (2026-09-13).
- `happy-dom` 20.14.6 (2026-10-08), Node >= 20, seven dependencies; 21.0.0
  is a new major of 2026-10-11.
- `jsdom` 30.1.3 (2026-10-15) needs Node ^22.22.2 or ^24.15; this machine runs
  Node 22.19 (CI uses 24 from `web/.nvmrc`), and it has about twenty
  dependencies.

## Decision

- Dev dependencies, exact versions: `@testing-library/react` 16.3.3,
  `@testing-library/dom` 10.4.2, `happy-dom` 20.14.6. Every new transitive
  package in the lockfile was published at least a week before (the latest,
  `@types/node` 26.6.5, on 2026-10-09).
- Component test files opt in with `// @vitest-environment happy-dom`; the
  other tests keep the Node environment. Tests call `cleanup()` in `afterEach`
  (vitest globals stay off) and use `fireEvent`, so `user-event` is not added.
- Components take their collaborators as props (the `Api` with a fake fetch, a
  `navigate` function), so tests need no module mocks or network.

## Alternatives considered

- jsdom: closer to a browser in some APIs, but it refuses this machine's Node
  and brings more dependencies; nothing in these tests needs it.
- happy-dom 21: a major released twelve days earlier; 20.14 is enough.
- Rendering with `react-dom/client` and `act` by hand: no new dependency, but
  queries by role and label would be written again, and less clearly.
- Only the Playwright e2e: slow to start (a node, a team, a browser) and it
  covers one path; the actions and refusals of every item kind would not be
  tested.

## Consequences

- `pnpm test` runs component tests in about a second, no browser needed.
- happy-dom has no dialogs (`window.confirm` is undefined): tests install a stub.
- Version bumps of these three follow the same one-week rule as the others.
