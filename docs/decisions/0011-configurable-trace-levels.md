# 0011. Trace levels 1–3 configurable per scope, default 2; level 3 redacted

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Some teams want every agent step recorded; others cannot store commands or paths that may contain secrets or personal data.

## Decision

Trace level (1 to 3, default 2) is set per scope with `trace_level.changed`. At level 3 the agent hooks also record steps (`step.recorded`) with commands and touched files, redacted before they are written. Free text goes to separable, suppressible content. What levels 1 and 2 record exactly is not specified yet (phase 3).

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Record everything always: maximum evidence, unacceptable for regulated teams.
- Record only outcomes: safe, but loses the discarded attempts that give agents context.

## Consequences

Redaction is tested with a corpus of fake secrets (phase 3). Suppression destroys a scope key without changing event ids.
