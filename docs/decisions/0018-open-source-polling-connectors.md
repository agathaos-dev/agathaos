# 0018. Connectors are open source with polling; the hosted service adds webhooks

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Teams need tracker, forge and CI integrations in the open-source node, and the business should charge for operation rather than withhold functions.

## Decision

Open-source connectors poll the external APIs (with ETags where available). Webhooks, which need a public endpoint, belong to the hosted service.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- Webhooks in the open-source node: lower latency, but requires exposing every developer machine.
- Paid-only connectors: revenue, but the open-source product is incomplete.

## Consequences

Ingestion must be idempotent and cursor-based. Latency in self-hosted setups is the polling interval.
