# 0027. Core runtime dependencies: cryptography and pydantic

- Status: Accepted
- Date: 2026-10-21
- Source: phase 1 worker session (MVP run authorized by Luis Fuentes); listed in the phase 1 report for review

## Context

Core verifies ed25519 and WebAuthn ES256 signatures and, per `docs/specs/01-core.md`, models every event with pydantic. Versions checked on PyPI on 2026-10-21: cryptography 50.0.2 (2026-09-30), pydantic 2.14.1 (2026-10-11), hypothesis 6.169.0 (2026-10-11); newer hypothesis releases were less than a week old.

## Decision

`agathaos-core` depends on `cryptography>=50.0.2,<51` and `pydantic>=2.14.1,<3`; `uv.lock` pins the exact versions. WebAuthn assertion verification is written in core on top of `cryptography`, following W3C WebAuthn Level 3 (Recommendation of 2026-08-25) section 7.2, because core only needs assertion checks and must report its own reason codes. Deterministic ECDSA (RFC 6979, `deterministic_signing=True` in cryptography) is used by the vector generator so WebAuthn vectors are byte-reproducible. hypothesis 6.169.0 is added to the dev group for property tests.

## Alternatives considered

- py_webauthn (`webauthn` 3.0.1) for verification: handles registration and assertion, but brings cbor2, pyOpenSSL and asn1crypto into core for a few checks, and its errors are not stable reason codes.
- dataclasses instead of pydantic: no dependency, but the spec for core names pydantic and payload validation would be hand-written.
- Random permutations with a fixed seed instead of hypothesis: no dependency, but no shrinking of failing cases.

## Consequences

Core has two runtime dependencies with native wheels. Upgrading either is an explicit lock change.
