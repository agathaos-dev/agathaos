# 0010. A task is issue-sized and may span several PRs and repos; an initiative may span repos

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Trackers and teams split work into issues and epics, and one issue often needs changes in more than one repository.

## Decision

A task matches an issue and may be delivered by several PRs in several repos; it is done when all of them are merged and its close gate passes. An initiative groups tasks and may span repos.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- One task per PR: simple state, but does not match how teams plan.
- Free-form hierarchy: flexible, but makes computed state ambiguous.

## Consequences

Task state depends on deliveries in every involved repo (spec 01 computed states). Commits link to tasks through the `Agatha-Session` trailer.
