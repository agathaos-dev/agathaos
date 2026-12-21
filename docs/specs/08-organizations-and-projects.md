# Spec 08 — organizations and projects (open)

Status: the events are normative since phase 9 (SPEC section 6,
"Organizations and projects"; decision record 0143), with these differences
from "Proposed events" below: `organization.created` carries `initial_key`
like `team.created`; `team.created` names its `project.created` in
`project_event` (not `registered_by`), like `team.organization_set`; a role at
scope `organization` is replicated at scope `team`; replicas of access events
are signed one by one, since a batch never signs `person.added`, `key.*` or
`role.*` and a node key is registered only by its own person (proposed
decision `sha256:840c1d0e…`). Phase 11 implements "Project selection on a
node", "Node identity across organizations" and the node's side of the
migration (`agatha team organization`, `agatha team upgrade`; decision record
0145). The server is phase 10's (decision record 0146). Creating organizations
and projects (`agatha org create|import|replicate`, `agatha project create`,
Settings → Organizations in the web, `/settings/organizations`) and the migration runbook
(`docs/dogfood/migrate-to-org-example.md`) are decision record 0147.

Decisions this spec depends on (proposed 2026-10-28, all waiting for a
signature):

| Decision | Subject |
| --- | --- |
| `sha256:898e4d4c…` | Open core: everything that exists today stays open |
| `sha256:4596f872…` | Organization → projects in the open spec |
| `sha256:3eba5b35…` | Open server: one organization with N projects |
| `sha256:63cad4c5…` | Portal proprietary; `observer`, `client` and scope reads stay open |
| `sha256:fc728349…` | SSO proprietary; passkeys sign person events in every edition |
| `sha256:41c05d08…` | The log stays in a git repository the customer owns |
| `sha256:6d7ffa98…` | Open question: a log per project or one per organization |

The recommended answer to the open question (a log per project, with a small
organization log) is assumed below. If Luis signs another alternative, the
sections "Log layout" and "Proposed events" change; the rest does not.

## Model

```
organization  (org log: people, keys, org roles, project registry)
├── person ×N           shared across the organization's projects
└── project ×N          isolated; today's "team"; one project log each
    ├── repo ×1..N      code repositories linked to the project
    ├── people ×N       organization people with project roles
    └── initiatives, tasks, decisions, gates, rules …   (unchanged)
```

- **Organization.** The unit of administration and of people. It has a name, a
  stable id (`org_<slug>`), its own small git log (the *organization log*) and
  at least one organization admin. A company is one organization. A consultancy
  is its own organization and is also a member of each client's organization
  (see "Continuity").
- **Project.** The unit of isolation. It has its own log repository, its own
  scope keys and its own roles. It is exactly what `team` is today: the
  `team` field of an event names the project, and a project's state is
  computed from its log alone. A member of project A learns nothing about
  project B, not even its titles, unless they are also a member of B.
- **Repos.** A project has one or more code repositories. A repository is
  linked to exactly one project of a given organization (one `repo.toml` per
  repository, see "Project selection"). Two organizations may link the same
  repository (a freelancer's shared library); each keeps its own log of it.
- **People.** A person is added once, to the organization, with their presence
  keys (passkeys). The same person id and keys are valid in every project of
  that organization they are added to. People are never shared across
  organizations: the same human in two organizations is two persons, with
  separate ids, passkeys (different RP IDs) and node keys.
- **Roles.** Unchanged names: `admin`, `decider`, `dev`, `observer`, `client`.
  New scope `organization` in the organization log, for organization admins
  (who create projects and add people) and for organization-wide observers
  (auditors of every project). Project roles keep scopes `team` (read
  "project") and initiative. Being in the organization gives no project role:
  a person reads a project only with a role granted in it. The `client` and
  `observer` scope-read rules stay as in SPEC section 3 (decision `63cad4c5…`).

## Log layout

One git repository per project, as today, plus one per organization:

| Repository | Holds | Who clones it |
| --- | --- | --- |
| organization log | `organization.created`, people, keys, organization roles, `project.created`/`project.archived` | organization admins, the organization's server, any node that adds people |
| project log | everything a team log holds today, plus replicated people, keys and roles | the project's members' nodes, the server, CI |

Both have the layout of SPEC section 10 (`events/`, branch `content`).

**Replication.** A project log must verify on its own (no cross-log causal
history; invariant 3). So the people, keys and roles a project needs are
copied into it as new events signed by an organization admin, each naming the
organization-log event it replicates. A node or server holding both logs
drafts the copies; the admin signs them with one batch assertion
(decision 0113; a batch that spans logs is a proposed extension below).
Revocations are replicated the same way and first: a node that sees a
`key.revoked` in the organization log refuses that key for the person's
drafts in every project at once, before the replica lands, so the window is
bounded by the node's view of the organization log, not by every project's
sync.

## Proposed events (not normative)

Names and fields are proposals for the spec PR. All are person events signed
with a presence key (invariant 4), and none is emitted by an MCP tool or
agent API (invariant 5).

In the organization log (`team` = the organization id):

| Type | Role | Data |
| --- | --- | --- |
| `organization.created` | — (first presence key, like `team.created`) | `name`, `key` (first presence key), `webauthn_origins` |
| `person.added`, `key.registered`, `key.revoked`, `role.granted`, `role.revoked` | as today, scope `organization` | as today |
| `project.created` | `admin` in `organization` | `project` (the project id, `tm_…` kept as prefix for compatibility), `name`, `repos` (slugs), `log` (a label, not a URL: remotes stay in node config) |
| `project.repo_added` / `project.repo_removed` | `admin` in `organization` | `project`, `repo` |
| `project.archived` | `admin` in `organization` | `project`; the project log stays, read-only by convention |

In a project log:

| Type | Role | Data |
| --- | --- | --- |
| `team.created` (kept) | — | gains optional `organization` and `registered_by` (the `project.created` id); a project log still starts here |
| `team.organization_set` | `admin` in `team` | `organization`, `project_event`: links an existing team log to an organization (migration) |
| `person.added`, `key.registered`, `key.revoked`, `role.granted`, `role.revoked` | as today | optional `replicates`: `{organization, event}`, the id of the organization-log event it copies |
| `repo.linked` / `repo.unlinked` | `admin` in `team` | `repo`: the project's repositories become log state instead of only `repo.toml` and `initiative.created.repos` |

Rules the spec PR must settle (each needs vectors):

- A replicated event is valid on its own signature and roles in the project
  log; `replicates` is informative for the projection, checked by the node
  (it warns when the referenced event is missing or differs).
- A person who is not in the organization cannot be added to a project of it
  (checked by the node and server, not by core, since core sees one log).
- *Cross-log batch.* Normative since decision `840c1d0e…` (alternative 1,
  SPEC section 3): a batch may sign replicas of access events, across the logs
  of one organization, so one Touch ID replicates a person into every project.
  Each event still verifies alone. Node and encryption key replicas stay with
  their owner, who approves theirs in one batch of their own.

## Project selection on a node

A node holds several organizations and projects in `config.toml` (it already
holds several teams). Every command, the MCP server and every hook resolve the
project the same way, first match wins:

1. `--project P` (alias of today's `--team`) on the command line.
2. `AGATHA_PROJECT` in the environment (set by a hook install for one
   repository, never globally).
3. The `.agatha/repo.toml` of the git repository containing the working
   directory, read from the main checkout for a worktree (decision 0132). The
   hook payload's `cwd` is the working directory for hooks; the MCP server's
   is its process directory.
4. The only project in the node's config, when there is exactly one.
5. Otherwise: refuse, listing the projects. Never guess; never fall back to
   the first or most recent project.

`repo.toml` gains `organization` next to `team`. A repository linked to two
projects of one organization is an error at `agatha repo link`; linked in two
organizations it is allowed and needs one of steps 1–2.

Consequences:

- `agatha mcp` no longer needs `--team` when launched in a linked repository;
  the agent's tools only ever see that project. An MCP server resolved to
  project A answers nothing about project B (isolation between clients: an AI
  account working for company A never reads company B).
- Hooks resolve per payload, so one installed hook command serves every
  repository on the machine.
- `agatha serve` serves every project of every organization on the node;
  the HTTP API stays `/api/t/{project}` (`/api/o/{org}` adds organization
  views).

## Node identity across organizations

- A node keeps **one node key and one encryption key per organization**
  (`keys/<org>/<node>.ed25519`), registered by that organization's person.
  Two clients never see the same public key, and revoking one organization's
  key leaves the others untouched.
- The same key is registered in each project of the organization (replicated
  `key.registered`).
- Passkeys are per origin (SPEC section 3, RP ID): a person has at least one
  passkey per organization origin (`http://localhost:7340` or the
  organization's server).

## Continuity across people, tools and organizations

Every use case ends the same way: a session continues a task from the state
its project log leaves, whoever worked on it before, with whatever AI tool or
account. What carries continuity is only:

- the project log (task, brief, decisions with rationale, attempts, session
  summaries, evidence, PRs), read through `agatha_task_context` and the
  SessionStart hook (phase 6 T4 acceptance, decision 0108);
- the code repository and its commits with `Agatha-Session` trailers.

Nothing in an AI tool's own memory, account or chat history is needed or
trusted. The agent's identity is `{person, tool}` (SPEC section 4); the AI
*account* (which Claude or OpenAI subscription) is not part of it and is not
recorded. `tool` is a catalog value or `other:<name>`.

**Use case 1 — one developer, projects of different companies, different AI
accounts.** Ana is `p_ana` in org `org_acme` and `p_ana2` in org `org_globex`.
Her node holds both organizations with a node key each. In `~/acme/api` the
`repo.toml` selects project `tm_acme_api`; Claude Code there uses Acme's
Claude account. In `~/globex/web` Codex with Globex's OpenAI account resolves
`tm_globex_web`. Each MCP server sees one project; each commit carries a
session of the right project; Acme's log never mentions Globex. When Ana
leaves Acme, Acme revokes her keys in its organization log; nothing changes
for Globex.

**Use case 2 — several isolated projects of one organization, 1+ repos each,
different AIs.** `org_bank` has `tm_payments` (repos `payments-api`,
`payments-web`) and `tm_kyc` (repo `kyc`). Bruno is a dev in both, Carla only
in `tm_kyc`. A task of `tm_payments` with PRs in both repos closes when both
merge (multi-repo closure, already in core). Bruno starts it with Codex;
Carla cannot see it. Diego, added to `tm_payments` later, continues it with
Claude Code: `agatha_task_context` gives him the brief, the decisions, Bruno's
discarded attempts and session summary. The organization's auditor holds
`observer` at scope `organization`, replicated as `observer` in each project.

**Use case 3 — developers with different AI accounts on projects of
different organizations.** A consultancy `org_studio` builds for two clients.
Each client has its own organization and project logs, owned by the client
(decision `41c05d08…`). The consultancy's developers are added as persons to
each client organization; the consultancy's own organization tracks its
internal work only. A task started by Elena (Claude Code, consultancy
account) in `tm_client1_app` is continued by Felipe (Codex, client's
account): continuity comes from the client's log, so it survives the
consultancy leaving and the client hiring someone else.

What this needs that does not exist: the organization log and replication
(phase 9 spec, phase 10 server), project selection and per-organization keys
on the node (phase 11), Codex hooks (phase 12, spec 10).

## Out of scope here

Multi-organization tenancy, SSO, the portal and billing (spec 09). Hooks of
other agent tools (spec 10). The relay (spec 07).
