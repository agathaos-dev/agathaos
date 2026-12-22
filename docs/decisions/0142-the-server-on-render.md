# 0142. The server on Render

- Status: Accepted
- Date: 2026-10-28
- Source: Agatha task "Deploy and use the hosted MVP"
  (`sha256:a9ae99f4…`), session `sha256:d5e1254a…`. Implements decision
  `sha256:d8d2e594…`, alternative 0 chosen by the maintainer: a Render Docker web
  service, Render Postgres and a persistent disk at `/data`. It supersedes
  the hosting decision (`sha256:3c8a10c9…`) and keeps 95c3a5bc (Postgres). The database URL
  follows proposed decision `sha256:121eb700…`. Supersedes decision record
  0141's VM scripts.

## Context

- **Render's facts** (its docs, read 2026-10-28):
  - A disk needs a paid instance, allows one instance only, and turns off
    zero-downtime deploys. Pre-deploy, one-off and cron jobs cannot read it.
    Render snapshots it daily and keeps snapshots 7 days.
  - Secret files are mounted at `/etc/secrets` and copied into the root of
    the build context. A non-root user reads them through group 1000.
  - Env vars reach Docker builds as build args.
  - `fromDatabase` binds a database's internal URL to an env var; the docs
    show no way to bind it to a file.
  - The web service listens on `PORT`.
  - The disk's owner at runtime is not documented.
- **Decision record 0140 refuses secret values in the environment**, and
  `AGATHA_DATABASE_URL` with a password among them.
- **0141's VM scripts** (vm-setup, ship, activate, compose backup and
  restore, systemd units) have no place on Render.

## Decision

- **`render.yaml`** at the repository root:
  - a web service `agatha-server` built from `server/Dockerfile`, plan
    `0.5c-512mb`, health check `/health`, deploys after CI passes;
  - a 1 GB disk at `/data`;
  - a database `agatha-db` (PostgreSQL 17, `0.1c-256mb`) closed to external
    connections;
  - settings as values, and secrets as secret files the maintainer adds in the
    dashboard;
  - `PORT=7340`.
- **A `render` stage, last in the Dockerfile** (Render builds the last
  stage):
  - it adds age, rclone and pg_dump 17 (from the PostgreSQL apt repository)
    and puts uid 10001 in group 1000;
  - it starts as root through `agatha-render`, which gives `/data` to uid
    10001, changing only what that user does not own, and then runs the
    server as that user;
  - compose and CI build the `runtime` stage, unchanged.
- **One env var may carry a secret**, opt-in:
  - `AGATHA_DATABASE_URL_FROM_ENV=1` lets `AGATHA_DATABASE_URL` hold a
    password; any other value, or none, keeps 0140's refusal;
  - every other secret-looking variable is still refused;
  - a test pins it, and another pins that the Dockerfile has no `ARG`, so
    build args never reach a layer.
- **`.dockerignore`** names each secret file after its last allow rule.
- **The off-Render backup runs inside the service**, because nothing else can
  read the disk:
  - `agatha-render serve` starts a loop that wakes hourly and runs
    `backup-render.sh` once the last success (`/data/backup-last`) is
    `AGATHA_BACKUP_INTERVAL` old (a day). Deploys restart the container but
    do not skip days.
  - The script pipes pg_dump of the database and a tar of `/data` into age,
    to `AGATHA_BACKUP_RECIPIENT`, before writing them, and copies the stamp
    directory to `AGATHA_BACKUP_REMOTE` with rclone.
  - `agatha-render restore-data STAMP KEY` checks, decrypts and swaps
    `/data`'s content, keeping the previous content aside.
  - The database is restored with Render's point-in-time recovery first, or
    with pg_restore of the dump.
- **Operator commands in `render ssh` go through `agatha-render agatha`**, so
  nothing under `/data` is written by root.
- **0141's VM scripts and their compose drill are removed.**
  `server/tests/test_render.py` builds the `render` stage and runs it as
  Render would: started as root on a root-owned, non-empty disk, the URL with
  its password from the environment. It backs up with real age and rclone,
  reads the dump with pg_restore, and restores `/data`. Compose and Caddy stay
  for self-hosting.

## Alternatives considered

- **A Render cron job for the backup.** It cannot read the disk.
- **Running backups from the maintainer's machine over `render ssh`.** It depends on
  the maintainer's machine being on, and Render's docs do not describe piping a
  command's output through `render ssh`.
- **Image built as root without dropping privileges.** The server would run
  as root, and files it writes would differ from compose's.
- **Assuming Render's disk belongs to the image's user.** Not documented, and
  a third-party report shows a root-owned mount. Changing only what uid 10001
  does not own costs one walk of the disk.
- **A separate Dockerfile for Render.** Two files would drift; one more stage
  keeps one build.
- **Database password as a secret file.** The maintainer chose the env var: Render
  rotates database credentials, and a copied file would not follow.

## Consequences

- Every deploy has a few seconds of downtime, and signs everybody out at the
  domain.
- The database URL, with its password, is visible to workspace members who
  can read the service's environment, and to the container.
- Things to check on the first deploy:
  - whether a `render ssh` shell carries the service's environment (the
    runbook says what to do if not);
  - git over ssh from Render to GitHub;
  - the first backup in the bucket.
- About $14 a month on a Hobby workspace (secondary sources; render.com/pricing
  is the authority).
