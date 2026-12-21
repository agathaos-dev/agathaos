# 0017. AGPL for core, node, web and server; MIT for spec, scanner and integrations; CLA; commercial license for on-premise

- Status: Accepted
- Date: 2026-10-21
- Source: docs/DECISIONS.md (v0)

## Context

Agatha must be open source to earn trust and adoption, while protecting a hosted business from being resold by others.

## Decision

AGPL for core, node, web and server; MIT for spec, scanner and integrations so anyone can produce events and embed the scanner. Contributors sign a CLA so the holder can offer a commercial license for on-premise use.

## Alternatives considered

_Reconstructed in phase 0 from the v0 documents (DECISIONS.md, ARCHITECTURE.md, the specs); the original discussion was not recorded. To be reviewed by a person._

- MIT or Apache for everything: maximum adoption, no protection for the hosted service.
- Source-available license (BSL, SSPL): protection, but not open source.
- DCO instead of a CLA: lighter for contributors, but does not allow relicensing.

## Consequences

Every directory carries its license (LICENSES.md); pull requests need a signed CLA (0025). Details of SPDX ids and holder are in 0024.
