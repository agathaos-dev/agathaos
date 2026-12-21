# Spec 07 — hosted service

The hosted MVP (C0–C4, below) is built: one team on a server, deployed on
Render. What comes after it is split between the open server (this spec) and
the managed service (spec 09), following decisions proposed on 2026-10-28 and
waiting for Luis's signature:

| Decision | Subject |
| --- | --- |
| `sha256:898e4d4c…` | Open core: everything that exists today, the server included, stays open |
| `sha256:3eba5b35…` | The open server hosts one organization with N projects; the managed service adds multi-organization tenancy |
| `sha256:63cad4c5…` | Portal proprietary; roles `observer` and `client` and scope reads stay open |
| `sha256:fc728349…` | SSO proprietary; passkeys sign person events in every edition |
| `sha256:bfcaf3d4…` | Proprietary code in `<vendor>/agatha-cloud` |
| `sha256:41c05d08…` | The log stays in a git repository the customer owns; the server is one more node, later a relay |

## Open server: one organization, N projects

- Hosts one organization (spec 08): its organization log and every project
  log, one Postgres schema per project (as one per team today), one data
  directory, one origin `https://app.<domain>`.
- Joins every log as a node of the organization's service person (C0.3),
  with role `observer` in the organization and replicated into each project.
- Organization admin views: projects, people, roles, keys, replication status
  (which projects lack a replicated person or revocation). Every change is a
  person draft signed with a passkey; the server signs nothing for people.
- Login with passkeys (C2). A login provider interface is exposed so that
  another provider can be plugged in (spec 09 uses it for SSO); the open
  server ships the passkey provider and a password provider whose sessions
  read and draft, never sign (docs/decisions/0203).
- Role-scoped read API used by the web app, enforcing `observer` and `client`
  reads (SPEC section 3). The open web app shows what these roles may read;
  the client and auditor portal is managed-only (spec 09).
- Webhooks for GitHub and CI (ingestion server-side), as already scoped.
- Backups, restore drill and runbook as in C4, per organization.
- Not here: several organizations in one deployment, SSO, the portal,
  billing. A company that needs a second organization runs a second server.
- As built (docs/decisions/0146): `AGATHA_LOG_REMOTES` joins the organization
  log and the other project logs, each with its own deploy key
  (`AGATHA_GIT_SSH_KEY_FILES`, docs/decisions/0148); `/api/o/{org}/admin` and
  `/api/o/{org}/admin/replication` for organization admins and observers;
  `/api/o/{org}/admin/replicas` and a batch over several logs for replicas;
  `agatha_server.providers` is the login provider interface.
- Account sessions (decision 5f7c3535, record 0160): a login opens a session
  of 30 days from its last use, replacing the 12-hour fixed cookie. It is kept
  as the SHA-256 of its token in the Postgres schema `agatha_node` (table
  `account_sessions`, never in the log), so a redeploy or restart keeps people
  signed in; it is listed and revoked from Settings ("Signed-in devices",
  `/api/account/sessions`) and ends at once when the log revokes its person's
  key or last role. A login provider mints these sessions; signing still takes
  a passkey assertion per event or batch.

- Drafts kept by the account (decision bc23c925, record 0162): a person's
  drafts are kept by their account on the server, whichever node built them.
  A node pushes them with `POST /api/t/{team}/account/drafts`, signed with a
  registered, unrevoked node key of the drafts' person (the relay's
  `Agatha-Node` header, over the body's SHA-256 too), and discards one with
  `DELETE /api/t/{team}/account/drafts/{id}`; both answer the person's chain.
  They join the person's chain (record 0139) and keep their ids; order and
  rebuild-on-discard follow record 0036. On the server each draft file is
  sealed at rest with AES-256-GCM under a key derived for its team and person
  from the node's drafts key (`keys/drafts.key`, mode 0600). Drafts stay
  outside the log until a passkey signs them.

## Relay

The git log stays the source of truth (C0.1, decision `41c05d08…`). The relay
only shortens the time between an event being written and other nodes seeing
it:

- A node that writes events pushes them to the log as today and also posts
  them to the server; the server verifies each event (structural and
  signature checks in core) and fans it out over WebSocket to subscribed
  nodes of that project (`/api/t/{project}/events/stream`, authenticated by
  node key or login).
- Subscribers store relayed events like events read from git (same
  checks, idempotent by id) and keep running the git sync, less often.
- The server pushes relayed events to the git log if their writer has not
  yet (it is a node with push access), so a relayed event always ends up in
  git.
- A relay never orders, rewrites or drops events; ordering is the projection's
  (SPEC section 8). A node with the relay down loses only latency.
- Separable content stays on the `content` branch; the relay carries events
  only.
- The managed service runs the same relay for each of its organizations.

As built (phase 13, decision record 0144), on the team log until projects
exist: `POST /api/t/{team}/events/relay` and the stream, both authenticated by
an `Agatha-Node` header signed with a registered node key; only events valid
after the append (and the pending events they resolve) are fanned out; the
server's sync loop is its push to git. A node opts in with `agatha relay set
<origin>`; `agatha serve` then subscribes and syncs git up to five times less
often while subscribed.

## Managed service: multi-organization tenancy

Many organizations on one deployment, with SSO, the portal, billing and
operations by the vendor. Its boundary and scope are spec 09; its code is in
`<vendor>/agatha-cloud` and builds on released open packages.

## Constraints that stay

- Never assume a single team (project) or organization per process in `core`
  or the server.
- Keep all storage behind the `EventStore` protocol.
- Keep the HTTP API free of node-only assumptions (paths include the project
  id).
- No edition signs person events with anything but a presence key.

## Hosted MVP slice (proposed, task C0)

Luis chose "full hosted Agatha" as the minimum to put on a server: people sign
with passkeys at `https://app.<domain>`, from any machine. Before any code, the
choices below are proposed as Agatha decisions for Luis to sign in one batch.
Tasks C1 to C4 wait for them. Until they are signed this section describes a
proposal, not the plan; the decisions in the log are authoritative.

| # | Question | Recommended | Decision |
| --- | --- | --- | --- |
| C0.1 | Source of truth | The log's git repository; the server is one more always-on node that also serves the web. Relay later. | `sha256:35484657…` |
| C0.2 | Storage | SQLite on a persistent volume; a Postgres `EventStore` next. | `sha256:bc5a9516…` |
| C0.3 | Server identity and content custody | A service person with role `observer`; its node and encryption keys registered with a passkey that is revoked afterwards. No spec change. | `sha256:1cdadf71…` |
| C0.4 | WebAuthn origins | A new admin event that adds an origin (spec change with vectors). | `sha256:0640d001…` |
| C0.5 | Where it runs | A VM with Docker and Caddy (automatic TLS), a domain, daily volume backups. Luis supplies provider and domain. | `sha256:3c8a10c9…` |
| C0.6 | Phase 8 approval | Start phase 8 for this slice only; the rest of this spec stays gated on business validation. | `sha256:910c1ccb…` |

Two constraints the slice must respect, whatever is signed:

- *Server identity.* Roles go to persons only and node keys belong to persons
  (SPEC sections 4 and 5), so the server belongs to some person; an encryption
  key is registered by its owner with a presence key (spec question 0015).
- *Passkeys and RP IDs.* The RP ID is the origin's host (SPEC section 3), so a
  passkey created on the local origin cannot sign at `app.<domain>`. Each
  person registers a new presence key there, with a `key.registered` signed by
  a passkey that already works. C2's login flow covers this. P15.12 (decision
  `sha256:fe6874c9…`, alternative 1; decision record 0159) adds one RP ID per
  team (`team.rp_id_added`): its host serves `/.well-known/webauthn` and the
  team's other origins with a registrable domain sign with passkeys of that
  RP ID through Related Origin Requests. Old per-host passkeys keep verifying
  and signing; `http://localhost` keeps its own (browsers skip it); SPEC
  section 3, "One RP ID".

C2 built the multi-person node and the passkey login (decision record 0139,
spec 02 "As built (hosted mode and passkey login)"). The Docker image, the
reverse proxy and binding beyond loopback are C3's.

C0.2 was signed with alternative 1, Postgres from the start, not the
recommended SQLite. C3 built the server package with it (decision record 0140;
the brief adjustment is decision `sha256:95c3a5bc…`, alternative 1):

- `server/`: package `agathaos-server`, command `agatha-server`, configured by
  environment variables only (`server/README.md`). It serves the node API and
  web app in hosted mode on all interfaces of its container, answers
  `/health`, joins the team log through a deploy key, clones and ingests the
  repositories with a GitHub token, and runs the `agatha serve` loop.
- Events and node-local tables (projection cache, log-file marks, ingestion
  cursors) in Postgres, one schema per team; the git clone, keys and config on
  the `/data` volume.
- `server/Dockerfile`, `server/compose.yaml` (Postgres, server, Caddy in
  profile `tls`) and `server/Caddyfile`. CI builds the image and runs a compose
  smoke test.
- Secrets are files (compose secrets), never values in the environment, an
  image or a log; the server refuses secret values.
- The server's keys belong to a service person with role observer (C0.3); the
  registration steps are in `server/README.md`, run for real in C4.

C4 deploys it on Render (decision `sha256:d8d2e594…`, alternative 0, which
supersedes C0.5; decision record 0142): `render.yaml` builds the Dockerfile's
`render` stage as a web service with a disk at `/data` and Render Postgres.
`AGATHA_DATABASE_URL` alone may carry the password Render binds to it, with an
opt-in (proposed decision `sha256:121eb700…`). A daily age-encrypted backup of
the database and the disk is copied off Render with rclone. The runbook is
`docs/dogfood/hosted.md`; Luis creates the Render resources, domain and secrets.
