# 0145. A node with projects of several organizations

- Status: Accepted
- Date: 2026-10-28
- Source: Agatha task "Phase 11: multi-project node" (`sha256:4f86a16d…`),
  session `sha256:f9a3ff87…`. Implements decision `sha256:4596f872…`
  (organization → projects in the open spec) on the node, following spec 08
  ("Project selection on a node", "Node identity across organizations",
  "Migration of `tm_example`").

## Context

A node already held several teams, but every command took `--team` or the only
team, the MCP server and hooks took the team of the repository's `repo.toml`,
and one node key and one encryption key signed and opened everything. Spec 08
asks for one resolution order everywhere, keys per organization, and a
migration of `tm_example` that keeps its registered keys.

## Decision

- **One resolver** (`agatha_node.projects`): `--project` (alias of `--team`),
  `AGATHA_PROJECT`, the repository's `repo.toml`, the only project, else a
  refusal listing the projects. The CLI resolves steps 1-3 before a command
  runs, from `--path` when the command has one, else the working directory;
  steps 4-5 stay in `Config.team`, so a command that needs no project still
  runs on a node with several. The `Gateway` (MCP server, hooks, session
  commands) runs the same order per call. A `repo.toml` naming a project that
  is not on the node, or the project of another organization, is refused,
  never replaced by the only project.
- **Worktrees** read the main checkout's `repo.toml`, else their own (a
  worktree of a commit that predates the link).
- **Config by organization.** `[orgs.<org>.teams.<team>]` holds an
  organization's projects; `[teams.<team>]` the rest. In memory teams stay one
  flat map with `organization` on each, so a project id is unique on a node.
- **Keys per organization** at `keys/<org>/<node>.{ed25519,x25519}`, created
  on first use (`team join` of a project of an organization). The node name
  and key ids (`k_<node>`) stay the same in every organization; only the key
  material differs. A team with no organization keeps `keys/<node>.*`.
- **`team join`** takes `--organization`, or the organization its log names
  (`team.created.organization` or `team.organization_set`), and refuses a
  mismatch.
- **Migration, node side.** `agatha team organization --set ORG
  --project-event ID` drafts `team.organization_set` for the admin's passkey.
  Once it is in the log, `agatha team upgrade` hard-links the node's key files
  to `keys/<org>/` and removes the old names when no team without an
  organization still uses them (a move), records the organization in the
  config and in the repositories' `repo.toml`. The keys are the same, so
  nothing is registered again. A key file is never overwritten, and a key
  another organization already holds is not linked to a second one.
- **`repo link`.** A repository belongs to one project of an organization;
  linked to a project of another organization too, its `repo.toml` keeps the
  first and the node records the second, selected with `--project` or
  `AGATHA_PROJECT`. `hooks install --project P` pins the Claude Code hooks
  (`AGATHA_PROJECT=P` before the command) and the MCP server (`--project P`).
- **`/api/o/{org}`** lists an organization's projects on the node (name, the
  node's person, tasks by state); `/api` adds `organizations`. On a hosted
  node, only the projects the login acts in.

## Alternatives considered

- *A node name per organization.* It would hide that two organizations share a
  machine, but spec 08 names one node (`keys/<org>/<node>`), and a separate
  name per organization is a separate node: a second `AGATHA_HOME` does that
  today.
- *Resolving steps 4-5 in the CLI before every command.* Commands that need no
  project (`baseline graph`) would refuse on a node with several.
- *Copying keys on upgrade.* Leaves a second copy of a private key behind with
  nothing using it; a move keeps one.

## Consequences

- Node tests run from their temporary directory (`conftest.py`), since a
  command now reads the working directory's `repo.toml`.
- Creating the organization log (`organization.created`, people and
  `project.created`; migration steps 1-2) is not on the node: phase 10's server
  or a later node command does it. Until then `tm_example` cannot be
  migrated, since `team.organization_set` names the `project.created` id.
- Replicas (`replicates`) are not checked against an organization log by the
  node yet: the node clones no organization log.
