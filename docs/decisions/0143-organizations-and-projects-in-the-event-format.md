# 0143. Organizations and projects in the event format

- Status: Accepted
- Date: 2026-10-28
- Source: Agatha task "Phase 9: organizations and projects in the event format"
  (`sha256:12de0112…`), session `sha256:b21e784c…`. Implements decisions
  `sha256:4596f872…` (organization → projects in the open spec) and
  `sha256:6d7ffa98…` (a log per project plus an organization log, people
  replicated), both signed by the maintainer with alternative 0.

## Context

Spec 08 ("Proposed events") named the events and left rules for this PR to
settle. The projection sees one log (invariant 3), so a project log must verify
alone and an organization log is projected by the same code.

## Decision

- **One projection, two kinds of log.** The first event decides the kind:
  `team.created` (a team log, one project) or `organization.created` (an
  organization log, whose `team` is an `org_…` id). The catalog's per-type
  `logs` (default `team`) says where a type belongs; anything else is
  `wrong_log`. The log-wide scope is `team` or `organization`; the other names
  nothing there (`reference_unknown`).
- **Organization log.** Access types as in a team log, plus `project.created`
  (`project`, `name`, `repos` non-empty and sorted, `log` label),
  `project.repo_added`, `project.repo_removed`, `project.archived`, all
  `admin` at scope `organization`. In canonical order: a project id is created
  once (`project_exists`); a repo belongs to one active project
  (`repo_exists`); a project keeps one repo; an archived project changes no
  more and frees its repos (`invalid_transition`).
- **Project log.** `team.created` MAY carry `organization` and
  `project_event`; `team.organization_set` (admin) links an existing log once
  (`organization_exists`); `repo.linked`/`repo.unlinked` keep the project's
  repos in `team.repos`.
- **Replicas.** The five access types MAY carry `replicates`
  (`{organization, event}`), informative: valid on their own signature and
  roles, listed in `replicas` for a node to check against the organization
  log. A replica in an organization log is `wrong_log`.
- **Field names.** `organization.created` carries `initial_key` like
  `team.created` (spec 08 said `key`); `team.created` names its project event
  in `project_event` (spec 08 said `registered_by`), the field of
  `team.organization_set`.
- **Batches unchanged.** `organization.created` and `team.organization_set`
  join the types a batch never signs; replicas stay excluded. The question of
  one gesture for N projects is proposed decision `sha256:840c1d0e…`.

## Alternatives considered

- *A separate projector for organization logs.* Two implementations of keys,
  roles and origins; invariant 1 favours one.
- *Checking `replicates` in core.* Core sees one log; a missing original would
  make the project's state depend on another log (rejected by `6d7ffa98…`).
- *Projects referenced by `project.created` id instead of project id.* The
  project id is what the project log carries in `team`; `project.*` name it.

## Consequences

- `projection_version` 14: nodes rebuild stored projections; existing team
  logs keep their state, with `team.repos` (`[]`), `projects` and `replicas`
  (`{}`) added.
- Phase 10 and 11 build on this: the node drafts replicas and checks
  `replicates` against the organization log; the server hosts both kinds of
  log. Until `sha256:840c1d0e…` is signed, each replica is one gesture.
- The migration of `tm_example` (spec 08) needs only `team.organization_set`
  in its log; replaying the live log (1763 events on 2026-10-28) with it gives
  the same state plus `organization`
  (`AGATHA_MIGRATION_LOG=… pytest core/tests/test_organizations.py`).
