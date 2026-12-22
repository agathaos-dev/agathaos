# 0146. The open server for one organization

- Status: Accepted
- Date: 2026-10-28
- Source: Agatha task "Phase 10: the open server hosts one organization with N
  projects" (`sha256:ebbee448…`), session `sha256:43fca50d…`. Implements
  decisions `sha256:3eba5b35…` (open server, one organization), `sha256:41c05d08…`
  (the git log stays the source of truth), `sha256:63cad4c5…` (roles `observer`
  and `client` in the open spec) and `sha256:840c1d0e…` (batches of replicas,
  signed by the maintainer with alternative 1).

## Context

Phase 9 (decision 0143) put organizations, projects and `replicates` in the
format and left the batch exclusion of access events in place until
`840c1d0e…` was decided. Phase 10 hosts an organization log and its project
logs on one server, and replicates a person into N projects with one passkey
assertion. Phase 11 (the multi-project node) and phase 13 (the relay) run in
parallel, so this change stays out of the node's config layout, project
resolution, MCP and hooks.

## Decision

- **Spec (SPEC section 3).** The catalog gains a per-type `batch`: `false` for
  `team.created`, `organization.created`, `team.origin_added` and
  `team.organization_set`; `"replicas"` for `person.added`, `key.*` and
  `role.*`, which a batch signs only when they carry `replicates`. This is
  spec question 0033's alternative 1 (a catalog field, signed as
  `e2c99159…`), extended with the `"replicas"` value. A batch's ids may name
  events of several logs of one organization; each event is still verified
  alone. Who may sign a replica is unchanged: node and encryption key replicas
  are registered by their own person (section 9). Core, the reference, the
  node and the web read the same rule; `webauthn_batch.json` gains replicas
  over two project logs.
- **Node (`agatha_node.replicas`).** It reads both kinds of log a node holds.
  Its originals are the organization log's access events about persons and
  organization roles. A project lacks those about its persons and about holders
  of an organization role (an organization role reaches every project at scope
  `team`). It drafts the missing replicas for the admin who asks, or for the
  owner of a node or encryption key. It plans a batch over several logs: in
  each log the drafts are the first of the person's chain, as `batch.plan`
  requires (`minimum` 1 per log).
- **Revocations first.** `login.presence_keys` and the passkey routes'
  `registered_key` leave out a key the organization log revoked, so a project
  refuses it for sign-in and signatures before its replica lands.
- **Server.** `/api/o/{org}/admin` (projects, people, roles, keys),
  `/api/o/{org}/admin/replication`, `/api/o/{org}/admin/replicas` and a batch sign
  over several logs (`agatha_server.organization`), read by an organization
  admin or observer signed in to the organization log. `AGATHA_LOG_REMOTES`
  joins the organization's other logs. Postgres already keeps one schema per
  log. `agatha_server.providers.LoginProvider` is the login interface (spec
  09's SSO plugs in there), and the open server ships `passkey` only.
- **Reads.** A signed-in person's `/api` lists only the logs they are signed in
  to. Before a login, it lists the ids for the login page, never titles.
  `client` and `observer` reads were already enforced by `content.readers`, and
  a test now walks every read route.
- **Joining an organization log.** `team._team_of_log` and
  `login.registered_public_key` accept `organization.created` as a log's genesis.

## Alternatives considered

- *The organization views in the node API.* Phase 11 (PR #73) adds
  `GET /api/o/{org}` on the node (the projects of an organization on that
  node). The server's admin routes live under `/api/o/{org}/admin`, so they do
  not hide it, and they stay in the server package.
- *Checking revocations in core.* Core sees one log (invariant 1 and decision
  0143); the check is node-side and changes no projection.
- *A batch per log.* That takes one assertion per project, against the
  phase's acceptance.

## Consequences

- An admin still grants a project role in that project's log, one gesture
  there: it is decided there, not copied.
- Left for later: creating a project's log from the server (the end-to-end
  test seeds the organization and project logs, then does everything else
  through the server), web pages for the organization views and the
  cross-log batch, a login session opened before a revocation lasting until
  it expires, GitHub and CI webhooks (ingestion still polls), and a backup and
  restore drill with two projects (a backup is already per deployment, so per
  organization).
