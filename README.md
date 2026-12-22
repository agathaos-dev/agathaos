# Agatha OS

Agatha OS is a shared, signed, append-only event log that people and AI coding
agents read and write while they build software. Agents propose and execute;
people decide. Project state is computed from the log and never written by
hand. Agatha does not generate code: it governs the code any agent writes.

Website: [agathaos.com](https://agathaos.com)

## The problem

Agents write a growing share of the code in many projects. The decisions behind
that code are spread across chat sessions, pull request comments and trackers.
Months later, nobody can show who decided what, which agent did which work
under which instruction, or whether an agreed architecture rule was followed.
Tracker state is kept by hand, and it drifts from what happened in the
repository.

Agatha keeps one record for all of it. Every proposal, decision, session,
commit, pull request, CI run and gate result is an event in the log. Each
event is signed. The state shown to people and agents is computed from those
events.

## How it works

```mermaid
flowchart LR
    agent["Agent tool<br/>(MCP, hooks, commit trailer)"] --> node
    person["Person<br/>(web app, passkey)"] --> node
    git["Git, GitHub, CI"] --> node
    node["Node<br/>(local log, projection)"] <--> log[("Log repository<br/>(git)")]
    server["Server<br/>(one organization)"] <--> log
```

- **Events and the log.** Every fact is an event with a fixed envelope, a
  canonical form, a content-derived id and a signature. The format, `agatha/v0`,
  is specified in [spec/SPEC.md](spec/SPEC.md), with a machine-readable catalog
  and conformance vectors. Events are never modified or deleted. An invalid
  event is stored and flagged, not dropped.
- **People sign with a passkey.** A decision, a role, a key registration or a
  queue confirmation is a person event, signed in the browser with a passkey
  (WebAuthn). Agents and nodes sign with node keys on disk, and a node key
  never signs for a person. A compromised developer machine can forge that
  node's agent and system events, but not a person's decision.
- **State is computed.** The node rebuilds state from the log: tasks, their
  status, decisions in force, queues, roles. Every view reads that projection.
  `agatha verify` rebuilds it from scratch and compares.
- **Signed rules are enforced by gates.** A decision can carry a rule, for
  example "`src/payments/**` must not depend on `src/inventory/**`". Once a
  person signs it, gates evaluate the rule on every change. The scanner indexes
  the code (SCIP), evaluates structural rules and ingests SARIF results; the
  GitHub Action reports gate results on pull requests.
- **Agents connect through MCP and hooks.** `agatha mcp` runs an MCP server
  over stdio. It lets an agent read a task's context and the decisions that
  apply to a file, start and end sessions, and propose tasks, decisions and
  evidence. It has no tool that signs a decision. Agent hooks give a new session its task's context
  and record when the session ends. A git hook adds an `Agatha-Session`
  trailer to each commit, which links the commit to the session.
- **The log lives in git.** Each project's log is a git repository of event
  files. Every node and server pushes and pulls it, and all of them converge to
  the same state. Encrypted free text (briefs, rationale, session summaries)
  is kept apart from the events, so it can be suppressed without rewriting
  the log.
- **Organizations and projects.** An organization has its own log for people,
  keys and roles, and a log for each project. Projects are isolated from each
  other. One node can work on projects of several organizations, and uses
  separate keys for each organization.

## Design principles

1. **One implementation of the projection.** Canonical form, ids, signature
   checks, ordering and state projection exist only in `core/`. Other
   components produce or consume events; they do not recompute state.
2. **Append-only.** No code path changes or deletes an event.
3. **Deterministic.** The projection depends only on the log: no clock, no
   randomness, no network and no environment.
4. **Human authority needs presence.** Person events are valid only when signed
   with a passkey.
5. **Agents never decide.** No agent-facing API emits decisions, confirmations,
   roles or keys.
6. **The spec leads the code.** A change to the event format changes the spec,
   the catalog and the vectors together.

## Components

| Directory | Contents | License |
| --- | --- | --- |
| [`spec/`](spec/) | Event format, catalog, reference implementation, conformance vectors | MIT |
| [`core/`](core/) | Events, canonical form, signatures, validation, projection (Python) | AGPL-3.0-only |
| [`node/`](node/) | CLI, local daemon, HTTP API, MCP server, git sync, ingestion (Python) | AGPL-3.0-only |
| [`web/`](web/) | Web app: inbox, board, task view, passkey signing (React, TypeScript) | AGPL-3.0-only |
| [`scanner/`](scanner/) | `agatha-scan`: code index, rule evaluation, SARIF ingestion (Rust) | MIT |
| [`integrations/`](integrations/) | GitHub Action for gates, Shortcut connector | MIT |
| [`server/`](server/) | Server for one organization: passkey login, git and GitHub ingestion, relay (Python, Docker) | AGPL-3.0-only |

[LICENSES.md](LICENSES.md) has the details. A managed service is planned.

## Supported agent tools

- **Claude Code:** hooks and the MCP server, installed in a repository with
  `agatha hooks install --tool claude-code`.
- **Other tools with MCP support:** the MCP server, started by the tool with
  `agatha mcp --tool <tool>` (`codex`, `cursor`, `copilot`, or
  `other:<name>`), and the git commit trailer
  (`agatha hooks install --tool git`).

## Install

[docs/install.md](docs/install.md) installs Agatha on your machine: a clone
of this repository pinned to a commit of `main`, the Python workspace, the
web app and an `agatha` command in your shell. There are no packaged
releases yet.

## Getting started from source

To work on Agatha itself. Prerequisites:

- macOS or Linux, with `git`.
- Python 3.12 and [uv](https://docs.astral.sh/uv/) 0.13.4 or later.
- Node 24 and pnpm 12, to build the web app.
- The Rust toolchain, only to build the scanner. `scanner/rust-toolchain.toml`
  pins the version.
- A passkey-capable authenticator: Touch ID, Windows Hello or a FIDO2 key.

Clone this repository (not your runtime clone, see
[docs/install.md](docs/install.md)), then from its root:

```bash
uv sync
```

```bash
uv run pytest
```

```bash
cd web && pnpm install && pnpm build
```

```bash
uv run agatha --version
```

`agatha serve` runs the local daemon and serves the web app at
`http://localhost:7340`. The quickstarts set up a node step by step:

- [Start a new organization](docs/quickstart/new-organization.md): the
  organization, a first project, a linked repository, hooks, a first task and
  a first signed decision.
- [Join a project as a developer](docs/quickstart/second-developer.md), with
  the admin's side in
  [admin-add-a-developer.md](docs/quickstart/admin-add-a-developer.md).
- [Continue a task](docs/quickstart/continue-a-task.md) from what the log
  records, in a new agent session.
- [Record a pilot's baseline](docs/quickstart/pilot-baseline.md) of an
  existing repository.

### Self-hosting a server

The server hosts one organization and its projects. It is one more node of
each project: the log repositories stay the source of truth.

- **Docker Compose:** [server/compose.yaml](server/compose.yaml) runs the
  server with Postgres and Caddy for TLS. See [server/README.md](server/README.md).
- **Render:** an organization keeps its deployment in a repository of its
  own, with a Blueprint copied from
  [deploy/render/render.yaml](deploy/render/render.yaml). It runs the server
  image published at `ghcr.io/agathaos-dev/agatha-server`, with a persistent disk
  and Render Postgres. The guide is
  [docs/self-hosting/render.md](docs/self-hosting/render.md).
  The image is still private, so this is not available yet: use Docker
  Compose until it is public.

## Status

Agatha is early. It is used to build itself, and with pilot teams. The event
format is a draft (`agatha/v0`) and may change.

Not done yet:

- Packaging: there are no releases on PyPI or Homebrew. Install from a
  clone ([docs/install.md](docs/install.md)).
- Hooks for Codex.
- The managed service.

[docs/PHASES.md](docs/PHASES.md) lists the phases and their acceptance
criteria.

## Documentation

| Document | Contents |
| --- | --- |
| [spec/SPEC.md](spec/SPEC.md) | The event format (normative) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data flow, trust model, storage |
| [docs/specs/](docs/specs/) | One specification per component |
| [docs/install.md](docs/install.md) | Install Agatha and keep it up to date |
| [docs/quickstart/](docs/quickstart/) | Setup guides for admins and developers |
| [docs/PHASES.md](docs/PHASES.md) | Build phases and acceptance criteria |
| [docs/decisions/](docs/decisions/) | Implementation choices, one record each |
| [docs/self-hosting/render.md](docs/self-hosting/render.md) | Running an organization's server on Render from the published image |
| [docs/brand/README.md](docs/brand/README.md) | Name, colors, type and voice of the web app |

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) first. Every commit author signs the
Contributor License Agreement in [CLA.md](CLA.md) once, by commenting on the
pull request. One capability per pull request, with tests.

Before opening a pull request, run the checks of the parts you changed:

```bash
uv run pytest
```

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

```bash
cd web && pnpm install && pnpm typecheck && pnpm test && pnpm build
```

```bash
cd scanner && cargo test
```

This repository is tracked by its own Agatha project. Open questions and
architecture choices are proposed there as decisions, with alternatives and
their rationale, and the maintainers sign them. Without access to the
project, open an issue and a maintainer proposes the decision for you.
Implementation choices that ride with a pull request get a record in
`docs/decisions/`.

## Security

Report vulnerabilities privately, as [SECURITY.md](SECURITY.md) says.

## License

`spec/`, `scanner/`, `integrations/` and files outside the component
directories are under the MIT license. `core/`, `node/`, `web/` and `server/`
are under AGPL-3.0-only. Each directory carries its license in a `LICENSE`
file; [LICENSES.md](LICENSES.md) lists them.

Named after Agatha, our beloved pet, in her memory.
