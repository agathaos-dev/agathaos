# 0012. Code index via SCIP with tree-sitter fallback, produced by a Rust scanner; never in the log

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Rules about dependencies need precise cross-file references, and the same index must be produced on developer machines and CI.

## Decision

A single Rust binary (`agatha-scan`) runs pinned SCIP indexers (scip-python, scip-typescript first) and falls back to tree-sitter. The index is derived, cached per commit and never stored in the log.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Regex or import-line parsing: quick, but misses references and produces false positives.
- Language servers at evaluation time: precise, but slow and hard to reproduce in CI.
- Store the index in the log: easy reuse, but large and redundant with the code.

## Consequences

Evaluations are reproducible from commit plus pinned indexer versions. The scanner is the only Rust component (0015).
