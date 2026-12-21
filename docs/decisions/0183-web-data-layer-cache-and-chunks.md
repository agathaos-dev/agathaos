# 0183. The web app keeps its reads in the Api, refreshes on showing the tab, and loads pages and languages as chunks

- Status: Accepted
- Date: 2026-11-02
- Source: Agatha task "Performance: web app data layer (shared info and cache,
  no refetch storms, code splitting, sign page)" (`sha256:d96698db…`), session
  `sha256:ef86a88e…`.

## Context

Every page called the node through a bare `fetch` (`Api.call`): no cache, no
sharing of a request two components made at once. `/api` was read 4 times per
page load, the sidebar read `/api`, every log's members, every project's board
and onboarding again on each page change, the inbox badge read the inbox on each
change and each focus, and about twelve `focus` listeners reloaded their pages
whenever the window got the focus back, including when a passkey sheet closed.
The build was one 651 kB chunk (185 kB gzip) holding every page and the strings
of the three languages.

## Decision

- **The Api keeps its reads** (`web/src/api.ts`). A GET answers from a cache by
  path while fresh (30 s; `/api` until a write or a refresh), two callers at
  once share one request, each caller gets its own copy (`structuredClone`),
  and a failed read is asked again. Any write (any non-GET but the passkey
  `…/options` routes) empties the cache and tells listeners `changed`. A page
  that polls forgets its paths first (`api.forget`). The Api stays the one
  injectable object the tests build with their own fetcher, now with an
  injectable clock.
- **One refresh on showing the tab** (`web/src/refresh.ts`). One
  `visibilitychange` and window `focus` listener per Api (focus too: a person
  back from a terminal beside the browser never hid the tab), at most once every 30 s, never while a
  request is in flight, and not within 2 s of a passkey sheet closing
  (`webauthn.ts` records when it closed). It empties the cache and every page
  mounted reloads (`useRefetchOnFocus`). The sidebar and the inbox badge also
  reload, 200 ms after the last write, and no longer on a page change.
- **No context for the node's info.** The brief offered `useNodeInfo`; with the
  cache, every `api.info()` of a session is the request App made, so the pages
  keep calling it and no prop or context threading was added.
- **Inbox drafts.** A team's drafts chain on each other in the order made
  (`node/src/agatha_node/drafts.py`, `_body` over `earlier`), so the Inbox
  drafts each team's events in order and the teams at once; no batch endpoint.
- **Chunks.** Each route but Sign is a `React.lazy` chunk (Sign shares its
  cards with Register, shown before any session). Spanish and Portuguese live in
  `i18nEs.ts` and `i18nPtBR.ts`, loaded by `loadLocale`; English stays in
  `i18n.ts` and the `i18n<Area>.ts` files and is the fallback. App waits for the
  first load of a chosen language and keeps the shown one while switching.
  The isotipo's path is an SVG asset drawn with `<use>`; Atkinson imports its
  Latin subsets only. `pnpm size` (`web/scripts/bundle-size.mjs`, in CI) fails
  when the entry chunk reaches 300 kB or any chunk 500 kB.

## Alternatives considered

- **TanStack Query.** A dependency and a rewrite of every page's loading state
  into its hooks; the in-house cache is about 80 lines and leaves the pages'
  code as it was.
- **Stale-while-revalidate with subscriptions per query.** Would render cached
  data and then the fresh answer; the pages would need a subscription each.
  The freshness window plus the refresh on showing the tab covers the brief's
  cases with less change.
- **Keeping `<main key=…>` and remounting pages.** Kept: a remounted page now
  answers from the cache, so the remount costs no request.

## Consequences

A page shows data up to 30 s old after a page change, or what the person saw
before leaving the tab until 30 s passed; what this page writes is read again at
once. Before the first paint in Spanish or Portuguese the page waits for that
language's chunk.

Measured:

`web/src/requests.test.tsx` counts requests in happy-dom with a fake node.
Before (85431a6) → after: loading `/`, `/board`, `/sign`, `/settings/account`:
9-10 → 5-6 requests, `/api` 4 → 1, endpoints asked twice 1-3 → 0; five page
changes after the Inbox: 44 → 2 requests, `/api` 15 → 0. Build: one 651.8 kB
chunk (185.4 kB gzip) → entry 272.0 kB (83.5 kB gzip), first page 365 kB in 3
scripts, Spanish and Portuguese 59-60 kB each when chosen, no Vite warning.
