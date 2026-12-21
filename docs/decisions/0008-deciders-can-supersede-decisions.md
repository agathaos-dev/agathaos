# 0008. Any decider in scope can supersede a decision; originals remain

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Architecture decisions change as a project learns. Editing or deleting them would break the record and the rules derived from them.

## Decision

A person holding `decider` in the decision's scope can emit `decision.superseded` referencing the original. The original stays in the log; the projection resolves which decision is in force.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Only the original signer can supersede: clear ownership, but blocks teams when people leave.
- Allow editing decisions in place: simpler UI, but no history.

## Consequences

Supersession chains must resolve deterministically (phase 4 test with three supersessions). Concurrent supersessions produce a conflict for a person to resolve.
