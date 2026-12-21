# 0004. One projection implementation in Python core

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

If two implementations compute state, nodes can disagree about whether a task is done or a decision is in force, which destroys the value of a shared log.

## Decision

Canonical form, ids, signature checks, ordering and the projection live only in `core/` (Python). Other languages (web, scanner, integrations) only produce or consume events and read the projection through the API.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Reimplement the projection in TypeScript for the browser: offline views, but two sources of truth.
- Compile one implementation to WebAssembly for every runtime: one source, but heavy tooling early.

## Consequences

The browser shows only what the API returns. The spec vectors keep any future producer honest; only `core` is tested for projection results.
