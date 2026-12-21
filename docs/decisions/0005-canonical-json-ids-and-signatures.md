# 0005. Canonical JSON, SHA-256 ids, ed25519 for nodes, WebAuthn ES256 for people

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Events are hashed and signed by different languages and devices; every implementation must produce the same bytes, and human signatures must prove presence.

## Decision

Canonical body = RFC 8785 restricted to integers, NFC text and no null. Id = SHA-256 of that body. Nodes sign with ed25519; people sign with WebAuthn ES256 (passkeys or security keys), challenge = SHA-256 of `agatha/v0:<id>`.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- CBOR or protobuf: compact, but harder to read and debug in a git log.
- Full RFC 8785 with floats: more expressive, but float formatting is the main source of divergence.
- Hardware-bound keys for nodes as well: stronger, but impractical on every CI runner.

## Consequences

Conformance vectors in `spec/vectors` define the format. Clients need WebAuthn support for human authority; any number that is not an integer must be encoded as text.
