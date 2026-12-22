# 0160. Account sessions apart from signing, and entering the local node once

- Status: Accepted
- Date: 2026-10-30
- Source: Agatha task "Account sessions apart from signing: persisted
  30-day sessions, local entry without links" (`sha256:9b5e278c…`), sessions
  `sha256:6817cbd9…` and `sha256:3e9ba7e3…`. Implements decisions `5f7c3535…`
  (an account session of 30 days, sliding, persisted, revocable, cut when the
  person's role or keys are revoked) and `ec1fecee…` (`agatha open` sets a
  persisted local account session for the node's person once). They replace
  `8ecead04…` and `9cfa5ffa…`, which were signed by mistake with their third
  alternative (7 days; trust every loopback request); a first version of this
  pull request built those and was reworked. Number 0160, not 0159, because
  phase 15 task 12 ran in parallel.

## Context

Signatures never expire, but access did, and people read it as "my signature
expired": `#c=` codes of 15 minutes, one use and one tab; local web sessions of
1 hour sliding up to 12 hours; a hosted cookie of 12 hours fixed; and every
session in `agatha serve`'s memory, so a restart signed everyone out (0139). A
session opened before a key or role was revoked lasted until it expired (0146).

## Decision

- **One kind of session for both nodes.** `access.AccountSessions` replaces the
  in-memory `WebSessions` and `LoginSessions`: an opaque 256-bit token in the
  `agatha_login` cookie (HttpOnly, SameSite=Strict, Secure on https), stored as
  its SHA-256 in a node-wide `account_sessions` table (`sessions.db` beside
  config.toml, mode 0600, or the Postgres schema `agatha_node`). It lasts 30
  days from its last use, and the cookie is renewed with it.
- **Hosted node.** A passkey sign-in opens a `login` session with one login per
  team. Each request keeps only the logins whose key is still an active
  presence key of their person and whose person holds a role.
- **Local node.** `agatha open` and the commands that print a page print
  `/<page>#s=<code>`, a one-use entry code (15 minutes). A browser without a
  session exchanges it once at `POST /api/web/session` for a `local` session
  of the node's person; one that holds a session drops the fragment unused.
  Later visits in any tab need no link. The session ends when a team of the
  node revokes the node's key or every role of its person. `#c=` stays for
  invitations only.
- **Writes with the cookie** carry the node's own `Origin`: the hosted origin,
  or on a local node the page's own (another site, or another port of
  localhost, is refused).
- **Settings** lists and revokes the signed-in devices of the same person.
- **Authority unchanged.** No path turns a session into an event: stored events
  and agent drafts need the API token, and person events need a
  `webauthn-es256` assertion over the event (invariant 4).

## Alternatives considered

- **No code at all, a cookie set by the CLI.** A command cannot set a browser
  cookie; one exchange from the page is the least that works.
- **A new entry link only when no session exists.** The CLI cannot tell which
  browser holds one, so it always prints a code and the page skips the
  exchange when the browser is signed in already.
- **Ending sessions from the sync loop when a revocation arrives.** Events
  reach a node through sync, the relay, the API and the CLI; a check at each
  request covers every path and stays correct when a revocation arrives while
  serve is down.
- **Storing sessions per team database.** One login spans several teams
  (decision 438e6989), and a local session spans every team of the node, so
  the table is node-wide.

## Consequences

- A person stays signed in across restarts and deploys for up to 30 days idle,
  on a local node in every tab of the browser that was entered once.
- Cookies are not isolated by port: a browser sends the local session's cookie
  to any server on localhost it visits, so a local server the person opens
  could read it. The token only reads and drafts as the node's person; it never
  signs.
- Every request with the cookie reads the projection of each team of its
  session once.
- Left for later: a key revoked in the organization log ends a local session
  only once its replica lands in the project log; a desktop launcher (none
  exists in this repository) would print the same entry link.
