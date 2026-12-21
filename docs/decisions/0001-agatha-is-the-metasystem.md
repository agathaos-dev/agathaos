# 0001. Agatha is the metasystem; code generation is delegated to any agent

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Teams already write code with several agent tools (Claude Code, Codex, Cursor, Copilot, Fulcro). What they lack is a shared record of who decided what, with which evidence, across all of them.

## Decision

Agatha records, coordinates and governs the work; it never generates code. Any agent tool writes the code, and Agatha observes it through hooks, the commit trailer, MCP and ingestion.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Build an agent that also writes code: competes with the vendors whose users Agatha needs.
- Integrate deeply with one agent tool: simpler, but locks teams to one vendor.

## Consequences

Agatha stays neutral and must support every tool through open interfaces (MCP, hooks, git). Its value depends on capturing work it does not perform, so ingestion and trailers are core features.
