# 0147. Creating organizations and projects

- Status: Accepted
- Date: 2026-10-28
- Source: Agatha task "Create organizations and projects (CLI and web), and
  migrate tm_example" (`sha256:8bed5b11…`), session `sha256:8f13d453…`.
  Implements decisions `sha256:4596f872…`, `sha256:6d7ffa98…` and
  `sha256:840c1d0e…` (alternative 1) on the node.

## Context

Phases 9 to 11 put organizations and projects in the format, the server and the
node, but nothing emitted `organization.created` or `project.created`: tests
built those logs with the reference log builder, and the migration of
`tm_example` (spec 08) could not run.

## Decision

- **An organization starts like a team.** `drafts.create_team` drafts either
  genesis (`team.created`, `organization.created`) as a pending creation; the
  Register page creates the founder's passkey, or `--passkey KEY` reuses one
  registered through this node, so one passkey signs in every log of the
  organization. `team.found` founds both kinds of log: an organization log gets
  this node's key drafted (no team roles); a project log of an organization
  whose log is on the node gets the founder's node and encryption key
  *replicas* instead of new registrations.
- **A project is two drafts at once** (`agatha_node.organizations`):
  `project.created` in the organization log (`log` is the remote's last two
  path parts, never the URL), and either a pending `team.created` naming the
  organization and that draft's id (a new log; its initial key is the admin's
  passkey of the organization) or `team.organization_set` in an existing team
  log on this node. The project id of an existing log is its team id.
- **Importing a project's people** (`agatha org import --from TEAM`) drafts, in
  the organization log, `person.added` and the active presence keys of the
  team's persons it lacks, the public key read from the registering event.
  They are originals: each signed alone (SPEC section 3, decision 840c1d0e
  alternative 1). Replicas into projects (`agatha org replicate`) are batched.
- **Replication status skips what is in effect.** `replicas.missing_in` no
  longer lists an original whose fact the project holds by its own event (a
  person present, a key id registered or revoked, a role held), so a project
  linked after the fact has nothing to replicate and no draft that core would
  reject (`person_exists`, `key_exists`).
- **Keys across the migration.** `org create --adopt-keys` hard-links the node's
  own keys under `keys/<org>/`, so a team that joins as a project keeps the node
  key its log registers. `team upgrade` refuses when the organization already
  has another key on the node and the team's log registers this node's key id
  with the old one (the team would sign with a key it does not know, and its
  old key file was unlinked). `team join` adopts the node's key when the joined
  log names an organization and registers that key for this node (the CI node).
- **Core members read the log scope.** `agatha_core.members` takes admin at the
  log's scope (`organization` in an organization log), so Settings, invitations
  and `person.added` drafts work on an organization log.
- **CLI and API.** `agatha org create|import|replicate`, `agatha project create`;
  `POST /api/organizations` (local nodes only) and `POST /api/o/{org}/projects`,
  behind a web session or the API token, only drafting. A node's "only project"
  never counts an organization log.
- **Web.** `/organizations`: a form for each action, plain until phase 15. The
  Register and Sign pages treat `organization.created` like `team.created`.

## Alternatives considered

- *A new key for every organization, always.* Spec 08 wants one key per
  organization, but a team linked after the fact already registers the node's
  key; a new one would need a second key id or a revocation in its log.
- *Importing people as replicas in the other direction.* `replicates` names an
  organization-log event (SPEC section 6); project events are not originals.
- *Creating the project log from the server.* The open server's admin views
  stay reads and replicas (decision 0146); a log's creation needs a founder's
  node and an empty remote, which is a person's node.

## Consequences

- The migration is `docs/dogfood/migrate-to-org-example.md`: 5 Touch IDs, run
  by Luis after the merge. A dry run against a copy of the live log
  (`AGATHA_MIGRATION_LOG`, `node/tests/test_organizations_cli.py`) projects the
  same state plus `organization`.
- Left for later: organization admin pages for people and replicas in the web
  (the cross-log batch on a local node signs one log per batch), and checking
  `replicates` against the organization log on a node.
