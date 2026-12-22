# Architecture

## Purpose

Agatha records what agents and people did on a software project, with what
evidence and who decided, and enforces signed architecture decisions on every
change. It is agent-neutral: code is written by Claude Code, Codex, Cursor or any
other tool; Agatha observes, coordinates and governs.

## Components

| Component | Language | Runs where | Responsibility |
| --- | --- | --- | --- |
| core | Python | inside node and server | Event model, canonical form, ids, signatures, structural and authority checks, ordering, projection |
| node | Python (FastAPI) | each developer machine, CI | Local log (SQLite), git sync, ingestion of git/CI/tracker, HTTP API, MCP server, CLI |
| web | React + Vite | browser, served by node or server | Decision inbox, board, task view, passkey signing |
| scanner | Rust | developer machine, CI | Code index (SCIP), rule evaluation, SARIF ingestion, emits gate evaluations |
| integrations | mixed | agent tools, git, CI | Agent hooks, git hooks (commit trailer), GitHub Action, tracker connectors |
| server | Python | hosted, one organization | Organization and project logs, passkey login, webhooks, relay (spec 07); multi-organization tenancy, SSO and the portal are the managed service (spec 09, private repo) |

## Data flow

1. Agents work with their own tool. Hooks and the commit trailer report sessions,
   attempts and steps to the local node; the MCP server lets the agent read context
   and add proposals and evidence.
2. The node ingests git (commits, PRs, merges), CI runs, deployments and tracker
   items, and emits `system` events signed with the node key.
3. The scanner indexes the code at a commit and evaluates rules; CI submits the
   resulting `gate.evaluated` event.
4. People answer decisions in the web inbox; each answer is a `person` event
   signed with a passkey in the browser and submitted to the node.
5. Every node appends events to its local log and syncs through the team's git
   log repository (`events/<aa>/<hash>.json`).
6. `core.projection` rebuilds state from the merged log. Every view (API, MCP,
   web, reports) reads the projection; nothing writes state directly.

## Invariants

Code comments and specs cite these by number ("invariant 4").

1. **One implementation of the projection.** Canonical form, ids, signature
   checks, ordering and state projection live only in `core/`. Nothing else
   recomputes state; other components produce or consume events.
2. **The log is append-only.** No code path modifies or deletes an event file or
   row. Invalid events are stored and flagged, not dropped.
3. **Determinism.** The projection depends only on the log: no wall clock,
   randomness, network or environment variables inside `core/`'s projection.
4. **Human authority needs a presence key.** Events of `actor.kind = person` are
   valid only with `webauthn-es256` (or a future presence scheme). A node key on
   disk never signs person events. Only code under `tests/` may simulate one.
5. **Agents never decide.** No MCP tool or agent-facing API emits
   `decision.signed`, `decision.superseded`, `queue.confirmed`,
   `dependency.confirmed`, `role.*` or `key.*`.
6. **The spec leads the code.** A change to the event format changes
   `spec/SPEC.md`, `spec/schemas/catalog.json` and the regenerated vectors in the
   same pull request, after a maintainer signs the decision.
7. **English identifiers.** Code, event types, fields, API and CLI are in
   English. UI strings are translated (`en`, `es`, `pt-BR`).

## Trust model

| Source | Signed with | Trusted for |
| --- | --- | --- |
| Person | Presence key (passkey) | Authority: decisions, confirmations, roles, keys, rules |
| Agent | Node key of its person | Proposals, sessions, attempts, evidence claims |
| System (node) | Node key | Observed facts, only with references verifiable at the source |
| System (trusted CI evaluator) | CI node key registered as trusted | Gate evaluations for strict gates |

A compromised developer machine can forge agent and system events for that node,
but cannot produce person events. Gate evaluations are reproducible, so any node
can re-run them and dispute a forged result.

## Storage

- Team log: a dedicated git repository. Files under `events/` are immutable.
- Node: SQLite with an `events` table (append-only) and projection tables that can
  be dropped and rebuilt at any time (`agatha verify` does exactly that and compares).
- Separable content (free text that may need suppression): encrypted, stored
  outside `events/`, addressed by hash, on the log repository's history-free
  `content` branch; scope keys are wrapped for each reader node's encryption
  key (decision 0047).
- Code index: derived; cached per commit; never in the log.

## Processes on a developer machine

- `agatha serve`: local daemon with HTTP API (`127.0.0.1:7340`) and the web app.
- `agatha mcp`: MCP server over stdio, launched by the agent tool; talks to the daemon.
- Git hooks and agent hooks: short-lived commands that post events to the daemon,
  or queue them in `.agatha/outbox/` when the daemon is down.

## Security notes

- The HTTP API binds to localhost only; a per-node token is required for writes.
- WebAuthn origin for the local web app is `http://localhost:7340` (secure context).
- Secrets redaction runs before any trace level 3 content is written.
- No component sends data anywhere except the team log remote and the configured
  integrations.
