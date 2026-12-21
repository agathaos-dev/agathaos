# 0003. Local-first nodes; team log synced through a git repository

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Pilot teams must start without running infrastructure, and access to the log should follow the permissions they already manage in their forge.

## Decision

Each developer machine and CI runs a node with a local SQLite store. The team log is a dedicated git repository with one immutable file per event (`events/<aa>/<hash>.json`), so merges never conflict.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- A hosted service from day one: faster sync, but infrastructure and trust before validation.
- A peer-to-peer or CRDT sync protocol: no central remote, but new infrastructure and failure modes.

## Consequences

Sync latency is the polling interval (60 s by default). Forge permissions become log permissions. A relay over WebSocket is left to the hosted service (spec 07).
