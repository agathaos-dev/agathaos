# 0177. One Render Blueprint file per organization

- Status: Superseded by 0180
- Date: 2026-11-02
- Source: Agatha task "Second organization server on Render: a Blueprint and
  runbook for Acme at app.acme.example" (`sha256:7cdaef2b…`). Luis chose on
  2026-11-02 to give Acme a second Render server at `app.acme.example`. The open
  server hosts one organization (decision `sha256:3eba5b35…`), and the server
  runs on Render (decision `sha256:d8d2e594…`, record 0142).

## Context

`render.yaml` describes org_example's server: its service, disk and database
names, its log remotes and its code repositories. A second organization needs
its own service, disk and database, and its own logs, repositories and
secrets.

What Render's documentation says (read 2026-11-02):

- "Infrastructure as Code": Render looks for `render.yaml` at the repository
  root by default, but a Blueprint file can be anywhere. The **Blueprint Path**
  field sets a custom path when the Blueprint is created. Each Blueprint
  manages its own set of resources. Do not manage a resource with more than one
  Blueprint. Changes to a Blueprint never delete a resource.
- "Blueprint YAML Reference": each resource needs a unique name in the file. If
  a name matches an existing service or database, Render applies the
  Blueprint's configuration to that existing resource. `dockerfilePath` and
  `dockerContext` are relative to the repository root, wherever the Blueprint
  file is. Render asks for a `sync: false` value only when the Blueprint is
  first created, and ignores it on later syncs.
- "Custom Domains": a workspace includes custom domains by plan (Hobby 2). Each
  one beyond that costs $0.25 a month.

## Decision

- **`render.yaml` stays org_example's, byte for byte.** Renaming or moving it
  would mean recreating its Blueprint in the dashboard. Renaming its resources
  would recreate them.
- **Each further organization gets `render/<org>.yaml`**, starting with
  `render/acme.yaml`. It is chosen through Blueprint Path when the Blueprint is
  created. The Dockerfile paths are the same, since they are relative to the
  repository root.
- **Resource names carry the organization as a prefix**: `acme-agatha-server`,
  `acme-agatha-data`, `acme-agatha-db`. A name shared with `render.yaml` would
  make Render apply Acme's configuration to org_example's service or
  database. `server/tests/test_render_blueprints.py` checks that no names
  overlap. It also checks that org_example's names and region are unchanged.
- **Values not yet known are `sync: false`**: the log remotes and
  `AGATHA_REPOS`. Luis gives them when he creates the Blueprint. Values known
  now are in the file: the origin `https://app.acme.example` and the paths of
  the secret files. Secret files are per service, so they keep the same names.
- **Isolation of keys** needs nothing new. Each server makes its node and
  encryption keys on its own disk. On a person's node, phase 11 gives each
  organization its own keys (`test_two_organizations_never_see_the_same_public_key`).

The runbook is `docs/dogfood/hosted-second-organization.md`.

## Alternatives considered

- **One Blueprint file with both organizations.** A single Blueprint would
  manage both servers. A change for one would sync both. A mistake in one
  organization's block could change the other's resources.
- **Render's Blueprint replication** (a copy of an existing Blueprint, with a
  suffix on each name). The names and `sync: false` values would live only in
  the dashboard, not in the repository, and nothing would check them.
- **A template rendered per organization** (placeholders filled by a script).
  It is more machinery than two organizations need, and Render reads only a
  committed file.
- **Moving `render.yaml` to `render/example.yaml`** for symmetry. The
  existing Blueprint's path would then need changing in the dashboard. Its
  behavior on a path change is not documented, so this was not done.

## Consequences

- A change to the server's image deploys both organizations once CI passes,
  because both use `autoDeployTrigger: checksPass` on `main`.
- A change to the shared env vars (a new setting, say) is made in each file.
  The test compares the two files' keys, so a key missing from one fails.
- A third organization copies `render/acme.yaml` with its own prefix and adds
  its file to the test's list.
