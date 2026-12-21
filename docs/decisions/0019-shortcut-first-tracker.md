# 0019. First tracker connector: Shortcut (Epic = initiative, Story = task)

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

The pilot teams track work in Shortcut.

## Decision

The first connector maps Shortcut epics to initiatives and stories to tasks, imports by polling and writes computed state back as a label or custom field. Shortcut workflow states stay owned by the team.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Jira first: larger market, but no pilot to validate against.
- GitHub Issues first: simplest API, but not what the pilots use.

## Consequences

Connector fixtures are recorded from current Shortcut docs (phase 6). Other trackers follow the same mapping pattern.
