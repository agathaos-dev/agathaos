# server

The Agatha server: one node in hosted mode, configured by environment
variables, in a Docker image with Postgres for events and Caddy in front for
TLS. It implements the hosted MVP slice of `docs/specs/07-hosted.md`; the
choices are in decision record 0140 and the signed C0 decisions.

Copyright (C) 2026 Luis Fuentes. Licensed under AGPL-3.0-only; see `LICENSE`.

## What runs

- `agatha-server` (package `agathaos-server`) serves the node API and the web
  app on port 7340 of the container, in hosted mode at `AGATHA_ORIGIN`. People
  sign in there with a passkey (decision 0139).
- Every minute it syncs the team log over git with the deploy key, then
  proposes queues, evaluates close gates and, every five minutes, pulls the
  repositories in `AGATHA_REPOS` and ingests their commits, PRs and CI runs
  with the GitHub token, like `agatha serve`.
- Events and the node's tables (projection cache, log-file marks, ingestion
  cursors) live in Postgres, one schema per team. The node home (config, node
  and encryption keys, the log clone, drafts, separable content) lives on the
  `/data` volume.
- The relay (decision record 0144): nodes post the events they write to
  `/api/t/{team}/events/relay` and subscribe to `/api/t/{team}/events/stream`
  (WebSocket, through Caddy as is), both signed with a registered node key.
  The server fans out valid events only; its sync pushes them to git. A node
  opts in with `agatha relay set https://app.<domain>`.
- `GET /health` answers `{"status": "ok"}`, or 503 when the config fails or the
  server's last attempt to open the Postgres events failed; it opens no
  connection itself (docs/decisions/0186).
- One organization (docs/decisions/0146): with its organization log and project
  logs joined, an organization admin or observer signs in to the organization
  log and reads `/api/o/{org}/admin` (projects, people, roles, keys) and
  `/api/o/{org}/admin/replication` (which projects lack a replica); an admin drafts
  replicas at `/api/o/{org}/admin/replicas` and signs them across the project logs
  with one passkey assertion. A person signs in to each project they hold a
  role in and reads that project only. `GET /api/login/providers` lists the
  login providers (passkey and password).
- `agatha-server agatha <args>` runs the node CLI with the server's
  environment, e.g. `docker compose exec server agatha-server agatha verify`.

## Settings

Environment variables only. Secrets are files that a variable names; the
server refuses to start when a secret-looking variable holds a value or the
database URL holds a password.

| Variable | Meaning |
| --- | --- |
| `AGATHA_ORIGIN` | Required. `https://app.<domain>`, where people sign in. It must be one of the team's WebAuthn origins (`agatha team origin --add`). |
| `AGATHA_LOG_REMOTE`, `AGATHA_PERSON` | The team log's git URL (ssh) and the service person the node acts for, e.g. `p_agatha_server`. Joined on first start, retried every minute until it works. |
| `AGATHA_LOG_REMOTES` | More logs of the organization, space or comma separated: its organization log and its other project logs, joined like `AGATHA_LOG_REMOTE`. `AGATHA_REPOS` link to the first log. |
| `AGATHA_REPOS` | `github.com/owner/name` repositories to ingest, separated by spaces or commas. |
| `AGATHA_NODE` | The node name on first start (compose: `n_agatha_server`). |
| `AGATHA_DATABASE_URL` | `postgresql://agatha@db:5432/agatha`, no password. Without it, events and node tables stay in SQLite on the volume. |
| `AGATHA_DATABASE_PASSWORD_FILE` | File holding the database password. |
| `AGATHA_GIT_SSH_KEY_FILE` | The deploy key (write access) of `AGATHA_LOG_REMOTE`'s repository, and of every log when `AGATHA_GIT_SSH_KEY_FILES` is unset. Copied to a tmpfs with mode 0600. Empty file: no ssh key. |
| `AGATHA_GIT_SSH_KEY_FILES` | One key file per entry of `AGATHA_LOG_REMOTES`, in the same order, space or comma separated, absolute paths. GitHub refuses a deploy key on a second repository, so each log repository has its own (docs/decisions/0148). git's ssh command then picks the key by the repository it reaches. |
| `AGATHA_GIT_KNOWN_HOSTS` | A known_hosts file to pin the git host's key. Without it the first key seen is remembered on the volume. |
| `AGATHA_CLICKUP_TOKEN_FILE` | A file holding the ClickUp personal token (`pk_...`) the ClickUp connector uses for every project of the server (docs/decisions/0188). Copied to the volume with mode 0600 on each start; never in the log or a page. |
| `AGATHA_SHORTCUT_TOKEN_FILE` | A file holding the Shortcut API token the Shortcut connector uses for every project of the server (docs/decisions/0192). Copied to the volume with mode 0600 on each start; never in the log or a page. |
| `GITHUB_TOKEN_FILE` | File holding a GitHub token that reads the repositories, their PRs and Actions runs. |
| `AGATHA_SYNC_INTERVAL`, `AGATHA_INGEST_INTERVAL` | Seconds; defaults 60 and 300, ingestion 0 turns it off. |
| `AGATHA_PASSKEY_ONLY` | `1` turns off password sign-in (docs/decisions/0203). |
| `AGATHA_PORT`, `AGATHA_LISTEN`, `AGATHA_DATA`, `AGATHA_HOME`, `AGATHA_RUNTIME_DIR`, `AGATHA_WEB_DIR` | Defaults 7340, `0.0.0.0`, `/data`, `/data/home`, `/run/agatha`, the image's web build. |

## Run it

On any machine with Docker and the compose plugin (self-hosting; agathaOS's own
server runs on Render), from `server/`:

1. Put the secrets in `server/secrets/` (ignored by git). Keep the directory
   0700 and the files 0644, so the container's user (uid 10001) reads them
   and nobody else on the machine does:
   - `db_password`: a long random string;
   - `deploy_key`: the private half of a deploy key with write access to the
     log repository;
   - `github_token`: a fine-grained token with read access to contents, pull
     requests and actions of the repositories in `AGATHA_REPOS`.
2. Write `server/.env`:

   ```
   AGATHA_ORIGIN=https://app.example.com
   AGATHA_DOMAIN=app.example.com
   AGATHA_LOG_REMOTE=git@github.com:owner/agatha-log.git
   AGATHA_PERSON=p_agatha_server
   AGATHA_REPOS=github.com/owner/app
   ```

3. Start it: `docker compose --profile tls up -d --build`. Caddy gets a
   certificate for `AGATHA_DOMAIN`, whose DNS must point to the machine.
4. `docker compose exec server agatha-server agatha verify` checks that the
   store agrees with the log.

## Register the server (C0.3)

The server's keys belong to a service person with role observer, so it reads
what an observer reads and decides nothing. Once, by an admin (Luis):

1. Add the person `p_agatha_server` (Settings, Add person) and grant it
   observer: `agatha role grant --role observer --person p_agatha_server`.
2. Add the hosted origin to the team: `agatha team origin --add
   https://app.example.com`, signed with a passkey that already works.
3. On the server, `docker compose exec server agatha-server agatha key request
   --presence --person p_agatha_server` prints a link and a token: create a
   dedicated passkey for the service person at the hosted origin. The admin
   registers it with `agatha key register --presence --person p_agatha_server
   --request <token>`, after comparing the fingerprint.
4. With that passkey, register the server's node and encryption keys:
   `docker compose exec server agatha-server agatha key register --node
   --encryption` and sign the drafts at the hosted origin.
5. Revoke the service person's passkey. The node and encryption keys stay.

On Render the same steps run through `agatha-render agatha ...`
(`docs/self-hosting/render.md`, section 8).

## Deploy, backups and restore

Two things hold state: the `pgdata` volume (events and node tables) and the
`data` volume (node keys, config, log clone, drafts, content). The team log
repository is also a full copy of the valid events.

On Render (decision records 0142 and 0180), a service runs the published image
of the Dockerfile's last stage, `render`. Its entry point `deploy/agatha-render`
gives the disk at `/data` to the server's user and runs a daily
`deploy/backup-render.sh`: an age-encrypted `pg_dump` and archive of `/data`,
copied off Render with rclone. The guide, `docs/self-hosting/render.md`, covers
what to create in Render, registering the server and people at the domain,
backups, restore and rotation. Compose builds the `runtime` stage.

## Develop and test

- `uv run pytest server/tests` runs the unit tests.
- `AGATHA_DOCKER=1 uv run pytest -m docker server/tests` builds the image and
  runs the compose smoke test (CI job `server-image`).
- The Postgres store tests use `AGATHA_TEST_POSTGRES_URL`, or a throwaway
  cluster when `initdb` is on PATH.
