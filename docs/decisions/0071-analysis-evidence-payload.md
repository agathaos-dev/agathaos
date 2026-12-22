# 0071. Analysis evidence carries source, counts by SARIF level and new issues

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Rules and gates in core: decision rules, rule
  versions, evidence rules, disputes (spec)"
  (`sha256:ff33fdc0f3977543635811ce67d16f77a86c547b881da681d2625bae9e267950`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

Spec 05: a SARIF file becomes one `evidence.recorded` of kind `analysis` with
"summary metrics in data (counts by level, new issues)". `threshold` needs those
metrics in a fixed shape, and SARIF ingestion (task 4) needs to know what to
write. The maintainer approved in the phase 5 plan: `source`, counts by SARIF level and
`new`.

## Decision

- `evidence.recorded` MAY carry `source` (non-empty text, the analyzer),
  `counts` (an object with exactly the fields `error`, `warning`, `note`,
  `none`, each an integer ≥ 0) and `new` (integer ≥ 0, results whose
  `baselineState` is `new`). Typed when present on any evidence (SPEC section
  6, "Analysis evidence"; section 8, step 3); a new catalog enum
  `analysis.level` lists the levels, and `models.AnalysisCounts` matches it.
- Optional, so evidence an agent records by hand (`agatha_record_evidence`
  with kind `analysis`) stays valid; `threshold` then reports `missing`.
- The projection shows them on analysis evidence documents.
- The log of `tm_example` has no analysis evidence, gate or rule
  events, so no stored event changes validity.

## Alternatives considered

- **Flat fields** (`error`, `warning`, ... next to `kind`): collide with
  other evidence fields and are harder to type as a group.
- **Required for kind `analysis`.** The catalog cannot make fields required for
  one kind, and agents' manual analysis evidence would become invalid.
- **New issues by level.** Not asked for yet; `new` is one count (spec question 0019).

## Consequences

- Task 4's `agatha ingest sarif` writes these fields; `threshold` evaluates them.
- Coverage (spec 05's old `new_coverage` example) has no field: SonarQube
  metrics outside SARIF would need another evidence shape (spec question 0019).
