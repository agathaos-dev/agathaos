# 0148. One deploy key per log remote

- Status: Accepted
- Date: 2026-10-28
- Source: Agatha task "The server reaches each organization log with its own
  deploy key" (`sha256:c577071d…`), session `sha256:dcad4388…`. Implements
  decision `sha256:d8d2e594…` (the server on Render) for an organization's
  logs (decision record 0146).

## Context

The server joins `AGATHA_LOG_REMOTE` and every log of `AGATHA_LOG_REMOTES`
(record 0146) and read a single key, `AGATHA_GIT_SSH_KEY_FILE`, through one
`GIT_SSH_COMMAND`. GitHub's "Managing deploy keys" (read 2026-10-28) says a
deploy key cannot be reused on a second repository, so a server holding
`example-org/agatha-log` and `example-org/agatha-org-log` could sync only one of
them over SSH. Luis chose to fix it before the first Render deploy, rather than
deploy with the project log only or use a GitHub machine user.

## Decision

- **Configuration.** `AGATHA_GIT_SSH_KEY_FILE` stays the key of
  `AGATHA_LOG_REMOTE`. The new `AGATHA_GIT_SSH_KEY_FILES` lists one key file
  per entry of `AGATHA_LOG_REMOTES`, in the same order, space or comma
  separated, as absolute paths. A different count, or a relative path, is a
  configuration error at start. On Render each key is a secret file:
  `/etc/secrets/deploy_key` and `/etc/secrets/org_log_deploy_key`.
- **Choosing the key.** With `AGATHA_GIT_SSH_KEY_FILES` set, the server copies
  every key to the runtime directory (mode 0600), writes `ssh_keys.json` there
  (host and path of each ssh remote, and its key copy) and sets
  `GIT_SSH_COMMAND` to `python -m agatha_server.ssh <map>` with
  `GIT_SSH_VARIANT=ssh`. git calls it with the host and the remote command
  (`git-upload-pack '<path>'`); it adds `-i <key> -o IdentitiesOnly=yes` for
  the remote with that host and path, the default key for any other, and runs
  `ssh`. Remote URLs stay as written, so the node's config, `join` and `sync`
  do not change.
- **One log, one key: unchanged.** Without `AGATHA_GIT_SSH_KEY_FILES`, the
  `GIT_SSH_COMMAND` is the same `ssh -i ...` line as before.
- **Secrets stay files.** The new variable names paths, and the check against
  secret-looking values (`secret_values_in`) is untouched.
- **The organization log needs no registration of the server.** Joining,
  syncing and verifying a log need only git access; the server signs nothing
  in the organization log. Admins signing in there at the hosted origin need
  that origin in the organization log (`team.origin_added`, allowed in
  organization logs by the catalog), which `docs/dogfood/hosted.md` lists.

## Alternatives considered

- **`core.sshCommand` per log clone.** Needs the key before the clone exists
  (`join` clones into a staging directory), so `join`, `LogRepo` and the
  node's config would carry key paths: node changes for a server concern.
- **An ssh config with one host alias per repository**
  (`git@agatha-org-log:example-org/agatha-org-log.git`). Works with plain ssh,
  but the alias becomes the remote URL stored in the node's config, and a
  rename of the alias breaks the match with the team's `log_remote`.
- **Pairs in one variable** (`url=keyfile`). One list instead of two, but an
  `=` is legal in paths and URLs, and it changes the format of
  `AGATHA_LOG_REMOTES`, which compose and tests already use.
- **A GitHub machine user** with one SSH key for every repository. Rejected by
  Luis: one more account, and its key reaches every repository it is added
  to.

## Consequences

- Each new log of the organization on the server is one more deploy key on
  GitHub and one more secret file on Render, listed in the same position in
  both variables. Rotation is per key (`docs/dogfood/hosted.md`, section 10).
- Every ssh call of git starts a short Python process; the server syncs once
  a minute, so the cost is negligible.
- Tests: `server/tests/test_deploy_keys.py` puts two local log remotes behind
  a stand-in `ssh` that refuses any key but the repository's own; the server
  joins both, an event lands in each and syncs, and `agatha verify` passes on
  both. With a single key, the organization log is refused and not joined.
  The settings check counts and paths; the wrapper's matching is checked for
  scp-like and `ssh://` URLs. `server/tests/test_render.py` checks the
  Blueprint's two remotes and key files.
