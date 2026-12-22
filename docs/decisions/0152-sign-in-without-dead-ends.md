# 0152. Sign-in without dead ends: links that survive prerendering, auth states with a way out, one passkey prompt at a time, named passkeys

- Status: Accepted
- Date: 2026-10-29
- Source: Agatha task "Sign-in and sessions without dead ends"
  (`sha256:172b40b0…`), session `sha256:e997265a…`.

Decisions, signed by the maintainer on 2026-10-29: 12de6389 alternative 1 (a sliding
local web session), 438e6989 alternative 1 (one sign-in button on a hosted
node), 814b489f alternative 2 (passkey name and domain node-local now, spec
fields later).

## Context

- In Chrome a fresh `#c=` link often showed "expired" on first open while the
  node had redeemed the code once. Chrome prerenders a URL typed or pasted into
  the address bar before Enter: the prerendered page ran the exchange, burned the
  code, and the page shown afterwards found it used. The same link worked in a
  clean browser (no prerender history).
- An expired link only said "expired"; a tab without a link listed commands in
  prose.
- A double click, or two passkey buttons, reached the browser's "A request is
  already pending".
- Settings listed passkeys by key id only.

## Decision

- **Links.** `whenShown` (web/src/api.ts) resolves once `document.prerendering`
  is false (the `prerenderingchange` event). The page reads the code, but it
  neither removes it from the address bar nor redeems it until then. Exchanges
  are kept per code, so a second run of the effect, or a hash change that
  repeats the code, reuses the first exchange instead of redeeming it again.
  The invitation page (`/invite`) redeems its code the same way.
- **Auth states** (web/src/AuthState.tsx). No link, a used or expired link: a
  sentence and the command that prints a new link for this page
  (`linkCommand` in routes.ts: `agatha inbox`, `agatha sign`, `agatha open
  board`, `agatha open <id> --project <team>`...), with a copy button. A hosted
  node: a primary link to its sign-in page. A session that ends mid-use says to
  run `agatha inbox`.
- **One prompt at a time** (web/src/webauthn.ts). `createPasskey` and
  `signChallenge` refuse a second ceremony while one is open (`PasskeyBusy`,
  shown as "A passkey request is already open"), so it never reaches the
  browser. Buttons stay disabled while a request runs; a cancel gives them back.
- **A sliding local session** (12de6389). `WebSessions.valid` renews a token
  for an hour on each use, never past 12 hours after the link opened it.
  Still per tab, still from a one-use link.
- **One hosted sign-in button** (438e6989). `POST /api/login/options` and
  `POST /api/login` in login.py: the assertion is checked against every team
  of the node, and the cookie holds a login for each team where the passkey
  is an active key of a person with a role (`LoginSessions` keeps several
  `Login`s per token; `get(token, team)` picks one). The per-team routes stay
  for API clients. The login page shows one button.
- **Named passkeys, conservative reading of 814b489f.** No spec change: the node
  that runs a registration ceremony stores `name` (typed in Settings, default
  the browser and OS; at most 64 characters) and `rp_id` (the host of the
  verified origin) in its credential map, next to the credential id (as in
  0036). The members view adds them for presence keys this node knows, and
  `added_ms`, the clock of the key's `key.registered`, for every key.

## Alternatives considered

- Redeem the code on `visibilitychange` to visible instead of
  `prerenderingchange`: a link the CLI opens in a background tab would wait for
  no reason, and prerendered pages are hidden anyway until activated.
- Make the node accept a code twice within a few seconds: weakens one-use codes
  for every client to fix one browser behavior.
- Single-flight per button with a ref: misses two different buttons, and the
  Sign page has several.

## Consequences

Not done:

- "Last used" of a passkey and names on every node (814b489f, the spec fields
  of alternative 2's second step): a projection and spec change in a later PR.
- Credentials a node learns from the log (at a login or a signature) carry no
  name or RP ID.
