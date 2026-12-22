# 0022. Python workspace layout and test configuration

- Status: Accepted
- Date: 2026-10-21
- Source: phase 0 plan, approved by the maintainer

## Context

Phase 0 asked for a uv workspace with spec, core and node. Making spec a package requires a `pyproject.toml` inside `spec/`, and spec changes only with a person's approval; ruff also reports style findings in the reference code.

## Decision

The root is a virtual uv workspace (`package = false`) with members `core` and `node`; spec stays a plain directory and its tests run from the root pytest configuration, with the dependencies in the root dev group. pytest uses `--import-mode=importlib`. ruff excludes `spec/`. mypy runs strict on core, node, tests and the CLA check. Packages build with `uv_build`. Approved in the phase 0 plan: only `spec/LICENSE` is added to spec.

## Alternatives considered

- spec as a workspace member (`agatha-spec`): would let core depend on it for `catalog.json`, but changes spec/ now.
- Reformat the reference code to pass ruff: consistent style, but edits the normative reference.

## Consequences

How core loads `spec/schemas/catalog.json` once installed is open for phase 1.
