# 0140. The server package and events in Postgres

- Status: Accepted
- Date: 2026-10-28
- Source: Agatha task "The server package (Docker, Caddy, sync, ingestion)"
  (`sha256:ca84999f…`), session `sha256:e1f92802…`. Implements the signed hosting
  decisions: the source-of-truth decision (the server is one more node, `sha256:35484657…`), the storage decision
  with alternative 1, Postgres from the start (`sha256:bc5a9516…`), the server-identity decision (a
  service person, `sha256:1cdadf71…`) and the hosting decision (a VM with Docker and Caddy,
  `sha256:3c8a10c9…`).
- Implements: decision `sha256:95c3a5bc…` (server package brief adjustment), alternative
  1 chosen by the maintainer: events and node-local tables in Postgres, the volume holds
  only the git clone and keys.

## Context

- **The storage decision was signed with Postgres from the start.** The server package brief predates it
  and names no database. Spec 07 asks for a Postgres store with the same
  schema as SQLite, all storage behind the `EventStore` protocol, and no
  assumption of one team per process.
- **The store's rules were tied to SQLite.** `SQLiteEventStore` held the
  digest dedup, pending resolution, causal-history keys and origins, and its
  SQL, in one class. The node also wrote its own tables (projection cache,
  log-file marks, ingestion cursors) through `store.conn`, with SQLite SQL.
- **The brief asks for** an app in `server/` configured by environment
  variables, a Dockerfile, `/health`, a Caddyfile, a persistent volume, a
  sync loop through a deploy key, GitHub ingestion with a token kept as a
  secret, the server's node key registered by a person, and no secret in
  images or logs.

## Decision

- **`LogStore` in core holds the rules once.** `SQLiteEventStore` and
  `PostgresEventStore` only run its statements (`?` placeholders; Postgres
  translates them and uses `RETURNING seq`). Invariant 1 holds: nothing
  outside core checks or orders events.
- **Postgres has the same table and rules.** `events` with the same columns
  (`BYTEA` body, identity `seq`), the partial unique index on valid ids, and
  one trigger that refuses DELETE, TRUNCATE and any change but a pending
  row's single move to valid or invalid. Schema creation takes an advisory
  lock, so two processes starting at once do not race.
- **One schema per team.** The team id is the schema name when it is a plain
  identifier, else `t_` and a digest of it (`postgres_schema`).
- **`AGATHA_DATABASE_URL` selects Postgres** for every team of a node; without
  it a node is unchanged. `AGATHA_DATABASE_PASSWORD_FILE` supplies the
  password from a file. psycopg comes with the `agathaos-core[postgres]`
  extra, which the server package requires.
- **Node-local tables live next to the events** (decision 95c3a5bc,
  alternative 1). `agatha_core.sqldb.Database` runs the node's statements on
  SQLite or Postgres: `?` placeholders, upserts as `ON CONFLICT` (no `INSERT
  OR REPLACE`), explicit transactions. `TeamNode.db` wraps the store's own
  connection, so on Postgres the projection tables, `node_log_files`,
  `node_cursors`, `node_deferred` and `node_ci_open` sit in the team's schema
  and no SQLite file is created. The projection tables' read and write moved
  from `projection` to `sqldb`, so the pure projection module still imports
  no storage.
- **`server/` is the package `agathaos-server`** (AGPL), command
  `agatha-server`. It reads only environment variables, creates the node home
  on the volume on first start (the node key never leaves it), sets hosted
  mode to `AGATHA_ORIGIN`, joins `AGATHA_LOG_REMOTE` for `AGATHA_PERSON`
  (retried every round until the deploy key works), clones `AGATHA_REPOS`
  over https with the token and links them, and runs `agatha serve`'s loop
  (sync, ingestion, planning, close gates) with that preparation first.
  `agatha-server agatha ...` runs the node CLI with the same environment.
- **It listens on all interfaces inside the container, in hosted mode only.**
  `AGATHA_ORIGIN` is required, so loopback is never trusted (decision 0139).
  Caddy in front terminates TLS for `AGATHA_DOMAIN`.
- **`/health`** loads the config and runs `SELECT 1` on Postgres: 200
  `{"status": "ok"}` or 503 `{"status": "unavailable"}`, the failure logged by
  exception type only. The image's HEALTHCHECK calls it.
- **Secrets are files, never values.** The deploy key, the GitHub token
  (`GITHUB_TOKEN_FILE`, also read by `agatha ingest`) and the database
  password are compose secrets. `agatha-server` refuses to start with a
  secret-looking variable that holds a value, or a password in the database
  URL. The deploy key is copied to a tmpfs with mode 0600 for ssh. The token
  reaches git as an `http.https://github.com/.extraheader` set through
  `GIT_CONFIG_*` variables of the clone and pull only, never in a URL.
- **Content custody follows the server-identity decision.** The server's node and encryption keys
  belong to a service person with role observer, registered with a passkey
  that is revoked afterwards (server/README.md). The node already withholds
  plaintext from persons without a reader role (decision 0139).
- **The image** is built in three stages (web with pnpm, Python with uv from
  the lock, a slim runtime with git and ssh) and runs as uid 10001.
  `server/compose.yaml` runs it with Postgres and, in profile `tls`, Caddy.
  CI builds it and runs a compose smoke test (`server-image` job); the
  Python job runs the store tests on a Postgres service.

## Alternatives considered

- **A second store implementation for Postgres.** Two copies of the pending
  and history rules would drift; the SQL is the only difference.
- **Node-local tables kept in SQLite on the volume** (the recommended
  alternative 0 of 95c3a5bc). Smaller, but the volume would hold database
  state beside the git clone and keys; the maintainer chose alternative 1.
- **A separate Postgres connection for node tables.** Sharing the store's
  connection keeps one search_path and one place that opens the schema.
- **Postgres in node instead of core.** The store's rules live in core
  (invariant 1), and core already keeps storage behind `EventStore`.
- **Secrets as environment values.** They show in `docker inspect` and crash
  reports.
- **The server's node key under the maintainer, like `k_ci`.** The brief says "like
  `k_ci`", but the signed server-identity decision chose a service person; the mechanism is the same
  (a person registers the key), the owner is the service person.

## Consequences

- A server keeps its events and node tables in Postgres. `/data` holds the
  node home: config, node and encryption keys, the log clone, and the files a
  node already kept there (drafts, separable content blobs). Backups cover
  both (the hosting decision).
- A local node needs nothing new. `SQLiteEventStore`'s behaviour is
  unchanged; its tests and the Postgres tests cover the same cases.
- Left for later: shared numbered migrations (both schemas are still created
  with `IF NOT EXISTS`), drafts and separable content in Postgres, the relay,
  and more than one server process writing a team at once.
