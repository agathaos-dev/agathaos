# 0184. Server request paths: nothing on the event loop, each log read once per request, drafts read once, a lock per chain

- Status: Accepted
- Date: 2026-11-03
- Source: Agatha task "Performance: server request paths (event loop, repeated log
  opens, drafts, locks)" (`sha256:6395d1bf…`), session `sha256:24ea0687…`. Builds on
  record 0182 (pooled stores, one projection per log change).

## Context

After 0182 a signed-in request opened no new Postgres connection, but four audits
of main at 85431a6 found the rest of the time in the request paths themselves.
With the benchmark of 0182 extended to what the brief asks (three projects, a
person signed in to all of them, 50 of their drafts waiting), on Postgres:

1. **The event loop did database work.** The security middleware (an `async def`)
   asked the sessions' table whether the request renewed the session, under the
   sessions' lock, after every `/api/` response; `POST /events`, `POST
   /agent/events`, the relay's post and stream, and the account routes opened
   stores in `async def` handlers. Every other request waited meanwhile.
2. **Each request opened the same log several times.** The session check opened
   every log it is signed in to, and each project's `presence_keys` opened the
   organization log again; the route opened its own; `team_doc` had four copies
   (passkeys, login, invites, the server's organization routes) and each call
   confirmed the projection tables with a query and parsed the whole document.
   The organization routes read config.toml up to nine times and opened each
   part of a batch three times.
3. **Drafts were quadratic.** `/api/drafts` read and decrypted every draft of
   every person, then summarized each draft by reading its person's chain twice,
   and each read computed every draft's id again (canonical JSON and a hash):
   2,500 ids for 50 drafts. `drafts.find` decrypted everything to find one file
   whose name is the id. The drafts key was read from disk on every draft.
4. **One process-wide lock** held every signature, discard and new draft of every
   person across all its database work.
5. **Separable content** read every registering event and verified and unwrapped
   a wrap record again for each brief, rationale and session summary.
6. **The web app's files** were sent uncompressed, with no Cache-Control.

## Decision

- **Nothing touches a database on the event loop.** `AccountSessions._use`
  returns whether it renewed the session; `of_request` and `local_of_request`
  check a request's session once and note a renewal in `request.state.renewed`,
  which the middleware reads to slide the cookie. The async routes read their
  body (and talk to the relay's subscribers) on the loop and run the rest with
  `run_in_threadpool`.
- **A request reads each log once** (`agatha_node.team.request_reads`, a
  context variable the middleware enters for every request). It remembers which
  projections the request confirmed against the tables and each log's state as
  its last `TeamNode` left it. `fresh_state` confirms a log's tables once per
  log state in a request; `team_doc(home, config, team)` (the one helper that
  replaces the four copies) serves a log the request read already from memory,
  without opening it, unless a `TeamNode` of that log is open in the request
  (it may have appended). Each caller still parses its own copy (0182). Outside
  a request (the sync loop, the CLI) nothing changes.
- **Values derived from a log are kept per log state** (`of_head`): presence keys
  (with the organization's revoked keys), the registered node and encryption keys
  of `Content`, and each log's header (`team_header`: WebAuthn origins and RP IDs,
  for the loops over every team of `/.well-known/webauthn` and the sign-in
  options). Opened scope keys are kept per content folder, scope key and
  recipient, with the log state, the wrap record's bytes and the private key.
- **Drafts are read once.** A draft's id is computed once; the drafts key is read
  again only when its file changes and each person's key is derived once; a
  draft file is opened again only when its stat changes (at most 4,096 kept,
  oldest first); a person's drafts are picked by the file's clear `person`
  before any is opened; `drafts.find` looks up the file named by the id;
  `/api/drafts` on a hosted node lists only the acting person's drafts in the
  teams they are signed in to and passes each chain to `summary` once.
- **A lock per chain.** A person's drafts in a team form one chain: new drafts,
  signatures and discards hold the lock of `(team, person)` (and of the person
  whose drafts a passkey registration rebuilds), taken in one order. Passkey
  registrations and team creations keep one lock; writes of the config's
  credentials have their own. `drafts.team_lock` still orders the files across
  processes. `TeamNode.draft` takes the projection the route read.
- **The organization routes** load the config through `ConfigCache`, check the
  session through `of_request`, read each log through `team_doc`, and open each
  part of a batch signature once for the key check and the submit.
- **The web app's files** go through `GZipMiddleware` (responses over 1,000
  bytes, JSON included); `/assets/*` (named by their content) carry
  `Cache-Control: public, max-age=31536000, immutable`, pages `no-cache`.

No HTTP route, request or response body changes; the projection, the event format
and the log are untouched, and nothing in `core/` changed.

## Alternatives considered

- **Making the async handlers sync**: equivalent for `/events`, but the relay's
  WebSocket and its subscribers' queues must stay on the loop; one pattern for all.
- **One shared parsed document per request**: saves the parse, but a caller that
  changes it would change later answers in the request (as in 0182).
- **Caching `Content` objects per log state**: a `Content` holds its `TeamNode`,
  whose pooled store goes back to the pool on close; only what it derives is kept.
- **A cache of decrypted drafts by id rather than by file stat**: a draft rebuilt
  in place by another process would be served stale; the stat changes with it.
- **Pre-compressed files at build time**: no change to the web build or the
  image; `GZipMiddleware` costs a few milliseconds on a cold asset that the
  browser then keeps for a year.

## Consequences

### Results

`bench_signed_in.py`, now with three projects (1,000, 100 and 100 events), a
person signed in to all of them with 50 drafts waiting in two, and the task,
initiative, members, gates and `/api/o` reads. Medians, ms. Before: main at
d2e3324 (0182), 5 rounds; after: this change, 9 rounds (a first run of 5 rounds
had sign options at 64 ms, the rounds that met a 1.3 s sync round of the 0.5 CPU;
9 rounds give 13 ms). `--docker`: the image with 0.5 CPU and 512 MB, Postgres
with 0.1 CPU and 256 MB:

| request | before | after | with a CLI beside it, before | after |
|---|---:|---:|---:|---:|
| node info (`/api`) | 22 | 10 | 13 | 10 |
| `/api`, link session | 6 | 7 | 7 | 5 |
| inbox | 13 | 11 | 36 | 11 |
| drafts | 295 | 12 | 326 | 10 |
| board | 16 | 12 | 17 | 12 |
| organization | 10 | 8 | 43 | 8 |
| projects (`/api/o`) | 44 | 10 | 15 | 46 |
| task | 12 | 11 | 46 | 12 |
| initiative | 13 | 11 | 33 | 11 |
| members | 13 | 11 | 48 | 9 |
| gates | 11 | 9 | 20 | 8 |
| page load (the eleven at once) | 954 | 289 | 1,333 | 237 |
| sign options | 22 | 13 | 39 | 34 |
| signature | 132 | 104 | 154 | 102 |

Every signed-in route is under 150 ms and sign options and a signature under 300
ms (the brief's targets), also with `agatha verify` running beside the server in
the same 0.5 CPU (two rounds there, so single slow rounds show: a first run had
drafts at 160 ms in them). Memory: 91 MB idle, at most 131 MB during requests,
206 MB with the CLI; no OOM kill or restart.

In process on a local Postgres (`--database-url`), idle: drafts 191 → 8, page
load 319 → 76, sign options 16 → 9, signature 59 → 53; every other route 4 to 11
ms before and after. Postgres statements per request once warm (the brief: may not
grow):

| request | before | after |
|---|---:|---:|
| node info (`/api`) | 24 | 10 |
| `/api`, link session | 8 | 6 |
| inbox | 27 | 11 |
| drafts | 31 | 10 |
| board | 27 | 11 |
| organization | 27 | 11 |
| projects (`/api/o`) | 31 | 10 |
| task | 27 | 11 |
| initiative | 27 | 11 |
| members | 29 | 13 |
| gates | 27 | 11 |
| sign options | 33 | 10 |
| signature | 37 | 19 |

### Tests

- `test_the_middleware_slides_the_cookie_with_no_database_access` and
  `test_no_async_route_opens_a_store_on_the_event_loop` (node), and
  `test_the_relay_opens_no_store_on_the_event_loop` (server): no `TeamNode` and no
  use of the sessions' table while an event loop runs in the thread.
- `test_a_signed_in_request_sends_few_statements_once_warm` (Postgres) pins the
  statements of `/api`, the board, the drafts and the sign options.
- `test_request_paths.py` also covers the request memo (one check of the tables,
  no second open, a request reads its own writes), drafts (each opened once,
  another person's never, found by name, a rewritten file read again), the
  chain locks and two persons signing at once, and the files' headers.

### Left

The store's `get` still reads Postgres for each event it is asked for (the core
task makes it serve from memory); the presence keys and registered keys above
stop asking for the same events once per log state. The sync loop's own costs
belong to the background-loop task.
