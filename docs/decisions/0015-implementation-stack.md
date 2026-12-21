# 0015. Python and FastAPI, React and Vite, SQLite and Postgres, Rust only for the scanner

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

The product must be built quickly by a small team using agents, and the scanner must run as a single binary in CI.

## Decision

Python 3.12 with FastAPI for core, node and server; SQLite on nodes and Postgres when hosted; React, TypeScript and Vite for the web app (no Next.js); Rust only for the scanner; the official Python MCP SDK for the MCP server.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- TypeScript end to end: one language, but weaker fit for the analysis and packaging work in core.
- Go or Rust for the node: single binaries, slower iteration on the projection.

## Consequences

Packaging uses PyPI for core and node and native binaries for the scanner. Phase 0 pins the toolchain versions (0023).
