# 0016. English identifiers; UI in en, es and pt-BR

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Agatha aims at global open-source adoption while its pilots are in Latin America, where Brazil holds about half of the developers.

## Decision

Code, event types, fields, API and CLI are in English. UI strings go through i18n with `en`, `es` and `pt-BR` from the start.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Spanish identifiers to match the founding team: easier locally, a barrier for contributors.
- English-only UI: less work, excludes the pilot markets.

## Consequences

Every UI string needs an i18n key (phase 4 scaffolding). The phase 0 web placeholder shows only the product name for this reason.
