# 0014. Code quality first ingested from existing tools via SARIF; own analysis later

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Teams already run SonarQube, CodeQL, Semgrep and linters. Rebuilding them would delay the product and lose to mature tools.

## Decision

Any SARIF 2.1.0 file becomes `evidence.recorded(kind=analysis)` with summary metrics; `threshold` rules evaluate it. Raw SARIF goes to separable content.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Build Agatha's own analyzers now: control over results, but years of work.
- Integrate each tool's API separately: richer data, many connectors.

## Consequences

Agatha depends on the quality of external tools' results. Own analysis can come later without changing the evidence model.
