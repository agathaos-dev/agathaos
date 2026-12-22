# Self-hosting: an organization's Agatha server on Render

> **Not available yet.** The published image is still private, so Render cannot
> pull it and this guide stops at the first deploy. Until it is public, run the
> server with Docker Compose, which builds the image from source: see
> [`server/README.md`](../../server/README.md#run-it).

This guide takes an organization admin from nothing to people signing at
`https://app.<domain>`. The server is one more node of each project of the
organization. The log repositories stay the source of truth. The open server
hosts one organization and its projects (spec 07, decision 3eba5b35).

The organization keeps its deployment in a **repository of its own**. That
repository holds one file, `render.yaml`, copied from
[`deploy/render/render.yaml`](../../deploy/render/render.yaml). It runs the server
image that agathaOS publishes, `ghcr.io/agathaos-dev/agatha-server`, so nothing is
built from agathaOS and agathaOS holds nothing of the organization. Decision
record 0180 explains the choice.

For Docker Compose on a machine of your own instead of Render, see
[`server/README.md`](../../server/README.md). The server's settings are listed
there too.

Each step marked **[admin]** creates a cloud resource, a DNS record, a secret
or a signature: an admin of the organization does it with their own accounts.

## Placeholders

Replace these everywhere. The organization and project names follow
[`docs/quickstart/new-organization.md`](../quickstart/new-organization.md).

| Placeholder | What | Example |
| --- | --- | --- |
| `<org>` | the organization id | `org_acme` |
| `<slug>` | its slug, the prefix of the Render resources | `acme` |
| `<project>` | the first project's id | `tm_acme_app` |
| `<owner>` | the GitHub owner of the repositories | `acme-co` |
| `<org-log>` | the organization log repository | `agatha-org-log` |
| `<project-log>` | the first project's log repository | `app-log` |
| `<repo>` | the project's code repositories | `app` |
| `<deploy-repo>` | the deployment repository | `agatha-deploy` |
| `<domain>` | the domain people sign in under | `acme.example` |
| `<admin>` | your person id | `p_ana` |

Render's behavior used here comes from its documentation, read 2026-11-02:
"Blueprint YAML Reference" (`render.com/docs/blueprint-spec`), "Deploy a
Prebuilt Docker Image" (`render.com/docs/deploying-an-image`), "Persistent
Disks" (`render.com/docs/disks`) and "Custom Domains"
(`render.com/docs/custom-domains`). Check them again if something behaves
differently.

## 1. [admin] The organization and its first project

Follow [`new-organization.md`](../quickstart/new-organization.md), steps 1 to 9,
on your own node. It creates the two log repositories `<owner>/<org-log>` and
`<owner>/<project-log>`, runs `agatha org create` and `agatha project create`,
and links `<owner>/<repo>`. In step 4 name the hosted origin as well, if you
know the domain already:
`--origin http://localhost:7340 --origin https://app.<domain>`.

Check that both logs verify and are pushed:

```bash
agatha verify --project <org>
```

```bash
agatha verify --project <project>
```

Do not pass `--adopt-keys` to `agatha org create`: that flag only migrates a
team into an organization. Without it the organization gets keys of its own on
your node, and no other organization ever sees them.

## 2. [admin] Deploy keys, one per log repository

GitHub refuses a deploy key on a second repository (decision record 0148), so
each log has its own.

```bash
ssh-keygen -t ed25519 -N '' -C <slug>-render-project-log -f <slug>-render-deploy-key
```

```bash
ssh-keygen -t ed25519 -N '' -C <slug>-render-org-log -f <slug>-render-org-log-deploy-key
```

Add `<slug>-render-deploy-key.pub` to `<owner>/<project-log>` and
`<slug>-render-org-log-deploy-key.pub` to `<owner>/<org-log>` (Settings,
Deploy keys), both **with write access**.

## 3. [admin] The GitHub token

A fine-grained token with resource owner `<owner>` and only the repositories in
`AGATHA_REPOS`: read access to Contents, Pull requests and Actions, and an
expiry of 90 days. If the organization requires approval of fine-grained
tokens, an owner of `<owner>` approves it.

## 4. [admin] Host keys and backups

1. **GitHub's host keys:**

   ```bash
   ssh-keyscan -t ed25519,ecdsa,rsa github.com > known_hosts
   ```

   ```bash
   ssh-keygen -lf known_hosts
   ```

   Compare the fingerprints with "GitHub's SSH key fingerprints" in GitHub's
   documentation.
2. **Backups (optional).** Without them, Render's database recovery and disk
   snapshots are the only copies besides the logs. With them:
   - an age key pair, `age-keygen -o agatha-backup.key`, kept in the
     organization's password manager; it prints the public key `age1…`;
   - a bucket off Render (any rclone backend) with a lifecycle rule that
     deletes objects after 30 days, and credentials limited to it;
   - an `rclone.conf` with one remote named `backup` for it.

   Without backups, the server never reads `rclone.conf`. Still add the secret
   file in step 6, with one comment line such as `# no backups`, since the
   Blueprint names it.

## 5. [admin] The deployment repository

Create a **private** repository `<owner>/<deploy-repo>` and copy the template
into its root:

```bash
gh repo create <owner>/<deploy-repo> --private --clone
```

```bash
curl -fsSLo <deploy-repo>/render.yaml https://raw.githubusercontent.com/agathaos-dev/agathaos/main/deploy/render/render.yaml
```

In `render.yaml`, replace each `<slug>` with the organization's slug: the
service, disk, database and `AGATHA_NODE`. Each name must differ from every
other Blueprint's in the same Render workspace, because Render applies a
Blueprint to an existing service or database of the same name. Choose the
region now (`oregon` in the template): it cannot change later. Pin the image to
a release tag (`:vX.Y.Z`) once agathaOS publishes one; until then `:main` is the
image of agathaOS's `main`.

Commit and push. The repository holds no secret: the secret files are added in
Render's dashboard.

## 6. [admin] Render: Blueprint and secret files

1. **Workspace.** A Hobby workspace is enough. A disk needs a paid instance.
   Anyone with access to the service's Environment page reads its database URL
   (section 10), so keep the workspace's members few.
2. **GitHub access.** Render's GitHub app needs read access to
   `<owner>/<deploy-repo>` only. It reads the Blueprint there; the image comes
   from the registry.
3. **Blueprint.** New, Blueprint, repository `<owner>/<deploy-repo>`, branch
   `main`, file `render.yaml`. Name it `<slug>-agatha`. The preview must list
   only **new** resources: `<slug>-agatha-server`, `<slug>-agatha-data` and
   `<slug>-agatha-db`. If it shows a change to an existing one, stop and rename.

   Render asks for the `sync: false` values, only this once:
   - `AGATHA_ORIGIN`: `https://app.<domain>`
   - `AGATHA_LOG_REMOTE`: `git@github.com:<owner>/<project-log>.git`
   - `AGATHA_LOG_REMOTES`: `git@github.com:<owner>/<org-log>.git`
   - `AGATHA_REPOS`: `github.com/<owner>/<repo>`, comma-separated if there are
     more
   - `AGATHA_BACKUP_REMOTE`: e.g. `backup:agatha`, or empty for no backups
   - `AGATHA_BACKUP_RECIPIENT`: the `age1…` public key, or empty

   It creates the web service (0.5 CPU, 512 MB), the 1 GB disk at `/data` and
   the database (PostgreSQL 17). The first deploy fails until the secret files
   exist; that is expected.
4. **Secret files** on `<slug>-agatha-server`, Environment, Secret Files. The
   names must be exact:
   - `deploy_key`: the private key `<slug>-render-deploy-key` (project log)
   - `org_log_deploy_key`: the private key `<slug>-render-org-log-deploy-key`
     (organization log)
   - `github_token`: the token from step 3
   - `known_hosts`: from step 4
   - `rclone.conf`: from step 4

   Saving deploys the service. Then delete the local copies of the deploy keys
   and the token.

A further project log later goes into `AGATHA_LOG_REMOTES` and, at the same
position, its own key file into `AGATHA_GIT_SSH_KEY_FILES`. The server refuses
to start when the two lists differ in length.

## 7. [admin] Domain and DNS

1. On `<slug>-agatha-server`, Settings, Custom Domains, add `app.<domain>`.
2. At the DNS provider of `<domain>`, create the record the dashboard shows for
   `app`. For a subdomain this is a `CNAME` to the service's Render
   host name. Behind Cloudflare, set the record to DNS only. Remove any `AAAA`
   record for `app`.
3. Click **Verify**. Render issues the certificate and redirects HTTP to HTTPS.
   A 502 right after means routing is not updated yet; wait a few minutes.

Check the deploy:

```bash
curl -fsS https://app.<domain>/health
```

It answers `{"status":"ok"}`. The service's Logs show the server joining `<org>`
and `<project>` as `p_agatha_server` within a minute. A `Permission denied
(publickey)` or `Repository not found` for one log means its deploy key is
missing on GitHub or in the wrong secret file.

Server commands below run in a shell on the service (`render ssh
<slug>-agatha-server`, or the dashboard's Shell) through `agatha-render`. The
shell is root; `agatha-render` runs each command as the server's user, so files
under `/data` keep their owner. Never run `agatha-server` there directly.

## 8. [admin] Register the server

The server's keys belong to the service person `p_agatha_server`, role
observer. Settings, **Add a server**, on your local node walks through these
steps in the web app. By hand, on your node (`agatha serve` running):

1. `agatha team origin --add https://app.<domain> --project <project>`, sign.
   Then the same with `--project <org>`, and sign: organization admins sign in
   at the domain to the organization views. Skip this if step 1 named the
   origin.
2. `agatha person add --person p_agatha_server --name "Agatha server" --project
   <project>`, sign. Then `agatha role grant --role observer --person
   p_agatha_server --project <project>`, sign.
3. `agatha sync --project <project>` and `agatha sync --project <org>`.

On the service, after `agatha-render agatha sync`:

4. `agatha-render agatha key request --presence --person p_agatha_server
   --no-open` prints a link, a request token and a fingerprint. Open the link
   and create a passkey named `<slug>-server (temporary)`.
5. On your node: `agatha key register --presence --person p_agatha_server
   --request <token> --project <project>`. The fingerprints must match. Sign,
   then `agatha sync --project <project>`.
6. On the service: `agatha-render agatha sync`, then `agatha-render agatha key
   register --node --encryption --no-open`. At `https://app.<domain>`, sign in
   with the temporary passkey, sign both drafts, and sign out.
7. On your node: `agatha sync --project <project>`. Revoke the temporary
   passkey in Settings, or with `agatha key revoke --key <key id> --project
   <project>`, and delete it from the authenticator. Run `agatha sync --project
   <project>` again: your node wraps the initiatives' keys for the server's
   encryption key.
8. On the service: `agatha-render agatha sync`, then `agatha-render agatha
   verify --project <project>` and `agatha-render agatha verify --project
   <org>` must pass.

The organization log needs only the origin, not the server's person: the
server signs nothing there.

## 9. [admin] Your first passkey at the domain

A passkey is bound to its RP ID, the host `app.<domain>`. Your localhost
passkey does not sign there.

1. On the service: `agatha-render agatha key request --presence --person
   <admin> --no-open`. Open the link and create the passkey.
2. On your node: `agatha key register --presence --person <admin> --request
   <token> --project <project>`. Compare the fingerprint, sign, then `agatha
   sync --project <project>`.
3. After the server syncs, sign in at `https://app.<domain>` with that passkey
   and sign something from the inbox.
4. Register a second authenticator the same way. That is the recovery path
   (spec question 0016: two admins or two passkeys).

## 10. Inviting people

Sign-in is by passkey only. Access without a passkey comes from a link the
admin copies and sends (decision record 0179):

1. At `https://app.<domain>`, Settings, Invitations, **Invite a person**: their
   person id `p_<name>`, name and role. **Copy link**, then **Sign the
   drafts**.
2. Send the `/join#i=…` link yourself, over a channel you trust. It works once,
   for 7 days. **New link** issues another and revokes the old one.
3. They open it and read their inbox at once. The first time they sign, they
   create their passkey; you approve it from your inbox ("Passkeys to
   approve").
4. For a node of their own and agent sessions:
   [`second-developer.md`](../quickstart/second-developer.md) and
   [`admin-add-a-developer.md`](../quickstart/admin-add-a-developer.md).

## 11. Running it

- **The one secret in an env var.** `AGATHA_DATABASE_URL` carries the database
  password: the Blueprint binds it with `fromDatabase`, and
  `AGATHA_DATABASE_URL_FROM_ENV=1` allows it (decision 121eb700). Every other
  secret is a file.
- **Updates.** Render does not redeploy an image-backed service when the tag
  moves. To update: on `<slug>-agatha-server`, **Manual Deploy**, **Deploy
  latest reference**, which pulls the tag again. Or call the service's deploy
  hook (Settings, Deploy Hook), from a scheduled workflow in
  `<owner>/<deploy-repo>` for example; keep the hook URL secret. To move to a
  new release, change the tag in `render.yaml` and push: the Blueprint sync
  applies it. Each deploy has a few seconds of downtime (the disk), and
  people signed in at the domain sign in again.
- **Size.** 0.5 CPU / 512 MB is enough for a log of 1,000 events: every page
  answers in under 150 ms and the server stays near 110 MB, 180 MB with an
  `agatha-render agatha` command beside it (decision record 0182; measure
  yours with `server/tests/bench_signed_in.py --docker`). The log shows one
  `sync round: <ms> ms` line per round, by default every 60 s.
- **Rollback.** The service's Events page lists deploys; redeploy an earlier
  one. That works only while its image is still in the registry, so prefer
  release tags. The database schema only grows, so an older release reads it.
- **Backups, restore and rotation**: section 12.

## 12. Backups, restore and rotation

Three layers of backup:

- **Render Postgres point-in-time recovery**: 3 days on Hobby, 7 on Pro.
- **Render disk snapshots**: daily, kept 7 days.
- **The off-Render copy**, encrypted to a key only you hold.
  `agatha-render serve` wakes hourly and runs `backup-render.sh` once the last
  success is a day old (`AGATHA_BACKUP_INTERVAL`, seconds). Each backup is
  `<AGATHA_BACKUP_REMOTE>/<UTC stamp>/` with `agatha.pgdump.age` (`pg_dump` of
  the database), `data.tar.age` (the `/data` disk: node and encryption keys,
  config, log clone, drafts, content) and `SHA256SUMS`. Both files are
  encrypted to `AGATHA_BACKUP_RECIPIENT` before anything is written; let the
  bucket's lifecycle rule expire them.

The log repositories are one more copy of every valid event. After the first
day, and monthly, check that the service's Logs show `backup: copied <stamp>`
and that the bucket has the stamp. To run one now: `agatha-render backup`. A
failure logs `agatha-render: backup failed` and is retried within the hour.

**Restore the database**, in this order of preference:

1. Render's point-in-time recovery (database, Recovery). It creates a new
   database at the chosen time. Check it, point the service's
   `AGATHA_DATABASE_URL` at its internal URL and deploy, and update
   `render.yaml` in `<owner>/<deploy-repo>` so the next Blueprint sync keeps it.
2. The off-Render dump, into the existing database. Copy the backup identity
   to the service (paste it into `/tmp/agatha-backup.key` in the shell), then:

   ```bash
   rclone copy <AGATHA_BACKUP_REMOTE>/<stamp> /tmp/restore && cd /tmp/restore && sha256sum -c SHA256SUMS
   ```

   ```bash
   age -d -i /tmp/agatha-backup.key agatha.pgdump.age | pg_restore --clean --if-exists --no-owner --dbname="$AGATHA_DATABASE_URL"
   ```

   Then trigger a manual deploy, run `agatha-render agatha verify`, and remove
   the identity: `shred -u /tmp/agatha-backup.key`.

**Restore the disk** (the node home) from Render's disk snapshot (service,
Disks), or from the off-Render copy:

```bash
agatha-render restore-data <stamp> /tmp/agatha-backup.key
```

It checks the sums and decrypts before touching anything, moves the current
content to `/data/before-restore-<time>` and puts the backup's in place. Then
trigger a manual deploy, run `agatha-render agatha verify` and remove the
identity. Without any backup, a new service joins the logs again and rebuilds
every event from them, but its node and encryption keys are gone: register new
ones (section 8) and revoke the old ones in Settings.

**Rotation:**

| What | When | How |
| --- | --- | --- |
| Log deploy keys | Yearly, or if exposed | One at a time. New key pair; add the public key to its log repository with write access; replace that secret file; check a sync of that log in the Logs; delete the old deploy key on GitHub. |
| GitHub token | Before it expires | New token, same permissions; replace the `github_token` secret file; revoke the old token. |
| Database credentials | Yearly, or if exposed | Render rotates them from the database's page; the `fromDatabase` binding follows. Deploy if the service does not restart by itself. |
| Bucket credentials | Yearly, or if exposed | New credentials at the storage provider; replace `rclone.conf`; run `agatha-render backup`; revoke the old ones. |
| Backup key | If the private key may be exposed | New pair; set `AGATHA_BACKUP_RECIPIENT` to the new public key. Keep the old private key until the last backup made with it expires. |
| Server node or encryption key | If the service may be compromised | Restore the disk from before the compromise, or start a new service that joins the logs. Revoke the old keys of `p_agatha_server` in Settings and register new ones (section 8). |
| A person's domain passkey | Lost or exposed | An admin revokes it in Settings; the person requests a new one (section 10). |
| TLS certificate | Automatic | Render renews it while the DNS record points to Render. |

## 13. Done

- You and an invited person have each signed an event at
  `https://app.<domain>`.
- `agatha-render agatha verify` passes for `<org>` and `<project>`, and the log
  HEAD on the service equals the one on your node:
  `git -C ~/.agatha/teams/<project>/log rev-parse HEAD` locally,
  `git -c safe.directory='*' -C /data/home/teams/<project>/log rev-parse HEAD`
  on the service.
