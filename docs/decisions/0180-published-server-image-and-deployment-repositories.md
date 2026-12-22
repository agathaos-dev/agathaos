# 0180. A published server image; each organization deploys from a repository of its own

- Status: Accepted
- Date: 2026-11-02
- Source: Agatha task "Published server image, generic Render template and
  self-hosting guide; organization deployments leave agathaOS"
  (`sha256:a28fb4ad…`). Implements decision `sha256:03ba7746…`, signed by the maintainer
  with alternative 0. Supersedes record 0177.

## Context

Record 0177 put a second organization's Render Blueprint, `render/acme.yaml`,
and its runbook in agathaOS. Render built that organization's server from
agathaOS's `main`. So agathaOS, which is released as open source, carried one
customer's domain, resource names and log layout, and every merge redeployed a
server agathaOS does not run. Decision `03ba7746…` moved each organization's
deployment to a repository the organization owns, built on an image agathaOS
publishes and a generic guide. Acme's deployment repository lives in Acme's
GitHub.

What the documentation says (read 2026-11-02):

- GitHub, "Publishing Docker images" (`docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images`):
  a workflow logs in to `ghcr.io` with `github.actor` and `secrets.GITHUB_TOKEN`,
  with `packages: write` and `contents: read` on the job, and pushes with
  `docker/metadata-action` and `docker/build-push-action`.
- GitHub, "Working with the Container registry": publishing from a workflow
  connects the package to the repository, and the
  `org.opencontainers.image.source` label links it (metadata-action sets that
  label). "When you first publish a package, the default visibility is private."
- GitHub, "Configuring a package's access control and visibility": an admin of
  the package changes it to public in Package settings, Danger Zone. "Once you
  make a package public, you cannot make it private again." A linked package
  inherits the repository's access permissions, but not its visibility.
- `docker/metadata-action` v6.2.0 README: `type=sha` gives `sha-<7 characters>`;
  `type=semver,pattern={{raw}}` gives the Git tag as is (`v1.2.3`); each entry
  takes `enable=`; `flavor: latest=false` turns the automatic `latest` off.
- Render, "Blueprint YAML Reference": `runtime: image` pulls a prebuilt image
  declared as `image: {url, creds: {fromRegistryCreds: {name}}}`, with `creds`
  "only if you're pulling a private image". `autoDeployTrigger` "has no effect
  for services that deploy a prebuilt Docker image".
- Render, "Deploy a Prebuilt Docker Image": GHCR is supported; public images
  need no credential. An image service does not redeploy when its tag moves:
  Manual Deploy, "Deploy latest reference", or the deploy hook (with `imgURL`
  for another tag or digest). Render pulls on every deploy, does not cache, and
  needs `linux/amd64`. A rollback fails once the image is gone from the
  registry.
- Render, "Persistent Disks": a disk attaches to a paid web service, private
  service or background worker. The page does not say outright that an
  image-backed service takes one; its file-transfer steps mention a
  "Docker-image-backed service" with a disk. The guide tells the admin to stop
  if the Blueprint preview refuses the disk.

## Decision

- **The image.** `.github/workflows/server-image.yml` builds
  `server/Dockerfile`, stage `render` (the one Render uses today), for
  `linux/amd64`, and pushes it to `ghcr.io/<owner, lowercase>/agatha-server`,
  i.e. `ghcr.io/agathaos-dev/agatha-server`. Tags: `main` and `sha-<short>` on every
  push to `main`; `vX.Y.Z` and `latest` on a tag `v*.*.*`. It uses the
  workflow's `GITHUB_TOKEN` with `packages: write`, so no person configures a
  secret. Actions are pinned by commit SHA, like CI's.
- **The template.** `deploy/render/render.yaml` declares the image service, the
  disk at `/data`, the health check and a Render Postgres 17 database. Resource
  names and `AGATHA_NODE` carry a `<slug>` placeholder; `AGATHA_ORIGIN`, the log
  remotes, `AGATHA_REPOS` and the backup values are `sync: false`. The
  variables are those of the root `render.yaml`, so the server's settings are
  the same.
- **The guide.** `docs/self-hosting/render.md` replaces the Acme runbook with
  one for any organization: the repositories, `agatha org create` and
  `agatha project create` (through the new-organization quickstart), deploy
  keys and token, the deployment repository, Render, DNS, registering the
  server, the first passkey and inviting people with copied links (record
  0179). Docker Compose points at `server/README.md`.
- **Removed:** `render/acme.yaml` and an internal document.
  The quickstart's example organization is now Acme. Only decision records
  name Acme (a test checks it).
- **Kept:** the root `render.yaml` and an internal document. org_example's
  server still builds from agathaOS; it moves to a deployment repository in its
  own task. A test pins `render.yaml`'s hash.

### One step only the maintainer can do: the package's visibility

The first push publishes the package **private**, because new packages are
private and agathaOS is a private repository today. The maintainer makes
`example/agatha-server` public in the package's settings, once. The change
cannot be undone, which suits a product released as open source.

If it stays private, every Render workspace that pulls it needs a registry
credential: a GitHub username and a personal access token (classic) with
`read:packages`, added in Workspace Settings, and `creds: fromRegistryCreds` on
the service (commented in the template). That token reads every package the
account can read, and a person of another organization would need access to
Example's packages. That is why public is the expected setting.

## Alternatives considered

- **Keep one Blueprint per organization in agathaOS** (record 0177). agathaOS
  would name every customer, and each merge would redeploy them all.
- **Each deployment repository builds from agathaOS's source** (a submodule or
  a Dockerfile that clones it). Every organization would build the same image
  again, and its builds would depend on reaching agathaOS's repository.
- **Docker Hub instead of GHCR.** It needs an account and a token stored as a
  secret; GHCR works with the workflow's own token.
- **A `latest` tag on every push to `main`.** `latest` would then move with
  unreleased work. `main` names that, and `latest` follows releases only.
- **Publishing on pull requests.** Images of unmerged code would be pullable;
  CI's `server-image` job already builds them without pushing.

## Consequences

- Organizations update when they choose: Render does not redeploy an image
  service on its own. The guide gives Manual Deploy, the deploy hook, and
  pinning a release tag in `render.yaml`.
- Until a `v*` tag exists, `latest` does not exist; the template uses `:main`.
- The image is built for `linux/amd64` only, which is what Render runs.
- A rollback needs the earlier image in the registry, so release tags are not
  deleted.
- org_example's own server still builds from `render.yaml` at the root, with
  `autoDeployTrigger: checksPass`. Moving it to a deployment repository is a
  later task.
