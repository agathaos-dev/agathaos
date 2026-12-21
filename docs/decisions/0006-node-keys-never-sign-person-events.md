# 0006. Node keys never sign person events

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Agents run on the same machine as the developer and can read any key on disk. If a disk key could sign as a person, an agent could approve its own proposals.

## Decision

Events with `actor.kind = person` are valid only with a presence key (`webauthn-es256`), which requires user presence and verification on every signature. No flag, shortcut or test helper bypasses this outside `tests/`.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Allow node keys for people with a confirmation prompt: convenient, but an agent can answer prompts.
- Use OS keychain keys for people: better than files, but still reachable without presence.

## Consequences

Every human decision needs a passkey interaction in the web app. A compromised machine can forge agent and system events but never decisions (ARCHITECTURE.md, trust model).
