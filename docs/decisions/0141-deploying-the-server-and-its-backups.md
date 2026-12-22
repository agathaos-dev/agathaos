# 0141. Deploying the server and its backups

- Status: Superseded by 0142
- Date: 2026-10-28
- Source: Agatha task "Deploy and use the hosted MVP"
  (`sha256:a9ae99f4…`), session `sha256:a4471627…`. Builds on the signed hosting
  decisions: the source-of-truth decision (the server is one more node), the server-identity decision (a service person) and
  the hosting decision (a VM with Docker and Caddy, daily backups off the VM,
  `sha256:3c8a10c9…`), and on the server package (decision 0140).

## Context

- **This task deploys the server package on a VM the maintainer chooses** and needs a runbook for deploy,
  backups, restore and rotation. Creating the VM, the DNS record, the deploy
  key, the token and the bucket waits for the maintainer; everything else is prepared
  in the repository.
- **The `/data` volume holds the server's private keys** (node and
  encryption). A backup of it is as sensitive as the keys.
- **`agathaos-dev/agathaos` is private.** A VM that clones it needs another
  credential.

## Decision

- **Scripts in `server/deploy/`**, run by hand or by systemd, documented in
  an internal document: `vm-setup.sh` (Docker from Docker's apt
  repository, age, rclone, ufw with 22, 80 and 443), `ship.sh` and
  `activate.sh` (deploy a commit), `backup.sh` and `restore.sh`, a daily
  systemd timer, and `env.example`, `backup.env.example` and
  `known-hosts.yaml` (pinned GitHub host keys).
- **Code reaches the VM as `git archive` over ssh**, from the maintainer's machine.
  The VM holds no credential for the code repository, and the image is built
  there; no registry.
- **Releases hold code only.** `/opt/agatha/app` is the running release; its
  `server/.env` and `server/secrets` link to `/etc/agatha`. The previous
  release stays as `app.previous` for a rollback.
- **Backups are encrypted with age before they reach the disk**, to a public
  key whose private half stays off the VM. Each backup is a `pg_dump`
  (custom format) of the database and a tar of `/data`, with SHA-256 sums,
  copied with rclone to a bucket whose lifecycle rule keeps 30 days; 14 days
  stay on the VM.
- **A restore replaces, never merges.** It checks the sums, decrypts both
  files before changing anything, stops the server, drops and recreates the
  database, restores the dump, refills the volume, starts the stack and runs
  `agatha verify`. The next sync imports what the log gained since. Only
  `restore.sh --yes-replace` does this; no application code path deletes
  events (invariant 2).
- **A drill in CI.** `server/tests/test_backup_restore.py` backs up the
  compose stack, changes it, refuses a wrong identity and restores, checking
  the events, the volume, `/health` and `agatha verify` (job `server-image`,
  with a stand-in for age). The compose fixture moved to
  `server/tests/dockerkit.py`, shared with the smoke test.

## Alternatives considered

- **Clone the code on the VM with a read-only deploy key.** One more secret
  on the VM for no gain; `git archive` from a reviewed `main` does the same.
- **Build the image in CI and push it to a registry.** Needs a registry and
  its credentials (a cloud resource); later, when there is more than one
  server.
- **Provider snapshots of the volumes.** Tied to one provider, not
  encrypted with a key the maintainer holds, and a crash-consistent copy of Postgres
  instead of a dump.
- **Backups unencrypted in a private bucket.** The node and encryption keys
  would then be as safe as the bucket's credentials.
- **`restic` instead of age and rclone.** Deduplicates, but one more tool
  with its own repository format and password to keep; two small daily
  files do not need it.

## Consequences

- Deploying needs only ssh to the VM and the secrets the maintainer creates.
- The age private key is the only way to read a backup: losing it loses the
  backups, not the server (the log rebuilds the events; new keys can be
  registered).
- The data volume is archived while the server runs: the log clone or a
  draft may be caught mid-write. The log repository is the authority for
  events, so a restore re-syncs; drafts are lost at worst.
