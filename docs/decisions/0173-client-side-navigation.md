# 0173. Client-side navigation in the web app, without a router dependency

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "Fix: every link click reloads the whole app and the
  screen flickers (client-side navigation)" (`sha256:476ad0bb…`), session
  `sha256:7ee0bc8a…`. A bug fix allowed under the UX v1 freeze (0172).

## Context

Every link of the web app was a plain `<a href>` and every page navigated with
`window.location.assign`: each click loaded index.html and the bundle again,
fetched everything again and painted from blank. Only History used
`pushState`.

## Decision

- **One module, `web/src/nav.ts`.** `navigate(url)` pushes the URL and fires
  `agatha:navigate`; `useHere()` (in `App`) follows it, `popstate` and clicks on
  links of the app, and renders the route from `routes.ts`. The pages' default
  `navigate` is this one; the injectable `navigate` props stay for the tests.
- **What the browser keeps.** Modifier keys and other buttons, `target`,
  `download`, other origins, paths that are not pages of the app
  (`isAppPath` in `routes.ts`: the node's API and files), a fragment of the same
  page, and `/invite` and `/join`, which exchange the code in their URL before
  the app holds a session. `/sign` and `/register` stay in the app: their
  passkey calls do not depend on a fresh load.
- **No blank frame.** The sidebar stays mounted; only `<main>` mounts anew,
  keyed by path and query, so each page reads its URL as on a load. The inbox
  count and the sidebar's sections are read again after each navigation, as a
  load did.
- **Scroll and focus.** `history.scrollRestoration` is manual: the scroll
  position is kept on the history entry when leaving it and restored on back
  and forward, retried while the page loads; a new page scrolls to the top. The
  new page's `h1` (else `<main>`) takes the focus, without scrolling.
- **The session is not asked again.** `App`'s session effect depends on whether
  the page exchanges its own code (invite, join), not on the page itself.

## Alternatives considered

- **React Router or another router.** A new dependency and a rewrite of
  `routes.ts`, its redirects and the `back`/`from` checks, for what fifty lines
  do; phase 15 task 25 builds on `navigate` and `useHere` instead.
- **Keep the previous page shown while the next one loads (transitions,
  Suspense).** The pages load their data in effects, not through Suspense; the
  sidebar staying and each page's own loading state remove the blank flash
  without changing every page.

## Consequences

- A new page or link needs nothing: a same-origin link to a path of `routes.ts`
  stays in the app. A page that must load in full adds its path to `FULL_LOAD`
  in `nav.ts`; a link that must open in full uses `target` or a modifier.
- A page reads its URL when it mounts. A page that rewrites only its query
  (`history.replaceState`, the Board's filters) is not mounted again.
- Each navigation reads the node's info, members and onboarding for the
  sidebar, and the inbox for its count, as a full load did.
- `web/a11y/navigation.a11y.tsx` checks one document, the sidebar, the focus and
  the scroll in Chromium; `web/src/nav.test.tsx` checks which clicks are taken.
