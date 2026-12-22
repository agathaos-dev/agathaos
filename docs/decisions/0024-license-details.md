# 0024. License identifiers, holder and layout

- Status: Accepted
- Date: 2026-10-21
- Source: phase 0 plan, approved by the maintainer

## Context

Decision 0017 fixed the licenses per directory but not the SPDX variants, the copyright holder or how files outside those directories are licensed.

## Decision

SPDX `AGPL-3.0-only` (not `-or-later`) for core, node, web and server, and `MIT` for spec, scanner and integrations. The copyright holder is Luis Fuentes. Each directory carries the full text in `LICENSE` (AGPL text unmodified from gnu.org); there are no per-file headers. Files outside those directories (root, docs, tests, .github) are MIT. `LICENSES.md` holds the map and `tests/test_licenses.py` checks it against the files and manifests.

## Alternatives considered

- `AGPL-3.0-or-later`: follows FSF updates automatically, but lets future license versions change the terms.
- A company as holder: possible later by assignment; the CLA names successors and assignees.
- SPDX headers in every file: per-file clarity, noise in every diff.

## Consequences

No root LICENSE file, so GitHub shows no single license for the repository; LICENSES.md is the reference.
