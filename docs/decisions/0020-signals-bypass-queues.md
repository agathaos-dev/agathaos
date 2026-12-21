# 0020. Signals (algedonic) bypass queues and go to deciders' inbox

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Some risks (a failing production deploy, a leaked secret, a disputed gate) cannot wait for the normal proposal and confirmation cycle.

## Decision

`signal.raised` can be emitted by agents, systems or people and goes straight to the inbox of the deciders of its scope, outside queues. A person closes it with `signal.handled`.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Treat urgent items as high-priority tasks: one mechanism, but they wait in queues.
- Notify everyone: fast, but noisy and without a clear owner.

## Consequences

The inbox orders by severity first. Disputed gate evaluations raise signals automatically (0013).
