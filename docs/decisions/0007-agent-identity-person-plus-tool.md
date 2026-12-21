# 0007. Agents identified as person plus tool; sessions distinguish instances

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Teams think of agents as tools used by a person, not as independent members. A developer may run several instances of the same tool at once.

## Decision

An agent is identified by `{person, tool}`; it signs with its person's node key. Two instances of the same tool for the same person are the same agent, and sessions tell them apart.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Register every agent instance as its own identity with its own key: precise, but heavy to manage.
- Attribute agent work to the person only: simple, but loses which tool did what.

## Consequences

Responsibility for an agent's work maps to its person. Reports can group work by tool. `tool` comes from a catalog list or `other:<name>`.
