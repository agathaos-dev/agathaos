# 0009. The person, not the agent, is the coordination unit; queues are proposed and confirmed

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Conflicts in shared code come from people working on overlapping tasks; ordering an agent's internal steps is the agent tool's job.

## Decision

Agatha coordinates work per person: it proposes an ordered queue (`queue.proposed`, deterministic, with its basis) and a person confirms it (`queue.confirmed`). Agatha never reassigns work.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Schedule individual agents: finer control, but duplicates what agent tools already do.
- Let people order their own work with no proposal: no explanation of priorities or overlaps.

## Consequences

The queue algorithm must be deterministic and explainable (spec 06). Code overlap produces dependency proposals, not reassignments.
