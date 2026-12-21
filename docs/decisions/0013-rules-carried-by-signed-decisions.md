# 0013. Rules carried by signed decisions, enforced at gates, evaluations reproducible

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Architecture decisions written in documents are ignored by agents and people alike. Enforcement must not depend on trusting whoever ran the check.

## Decision

A signed decision may carry a rule (`must_not_depend`, `only_via`, `layers`, `requires_evidence`, `threshold`). Gates bind rules to merge, close or deploy. `gate.evaluated` records commit, scanner version, index hash and rule versions so any node can re-run it; a mismatch is disputed and raises a signal. Strict gates accept only trusted CI evaluator keys.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Rules as separate config files in each repo: familiar, but not tied to who decided them.
- Trust CI results without reproducibility: simpler, but a developer node could forge a pass.

## Consequences

Scanner output must be byte-identical across runs (phase 5). Waivers are new decisions that supersede the original.
