# 0002. Append-only signed event log; state is a projection

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Customers and auditors ask for evidence of how changes were made and approved. Hand-edited state (boards, statuses) cannot be trusted as evidence.

## Decision

All facts are signed events in an append-only log. Project state is computed from the log by a deterministic projection and is never written by hand. Invalid events are stored and flagged, never deleted.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- A conventional database with mutable rows and an audit table: easier queries, weaker evidence.
- A tracker as the source of truth with Agatha as a reporting layer: inherits hand-written state.

## Consequences

Every view reads the projection; projection tables can be dropped and rebuilt (`agatha verify`). Corrections are new events. Storage grows monotonically; suppression of content is handled by separable encrypted content (0011, spec section 3).
