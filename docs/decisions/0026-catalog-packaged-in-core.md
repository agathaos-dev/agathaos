# 0026. The catalog is packaged in core as a checked copy

- Status: Accepted
- Date: 2026-10-21
- Source: phase 1 worker session (MVP run authorized by Luis Fuentes); listed in the phase 1 report for review

## Context

`agatha_core` validates events against `spec/schemas/catalog.json`. Once installed from a wheel, `spec/` is not on disk. Decision 0022 kept `spec/` a plain directory, not a package, and left open how core reads the catalog. `uv_build` 0.13 only packages files under the module directory.

## Decision

`core/src/agatha_core/catalog.json` is a byte-identical copy of `spec/schemas/catalog.json`, loaded with `importlib.resources`. A test in `core/tests/` fails when the two files differ, so a spec change cannot ship without updating the copy in the same PR.

## Alternatives considered

- Make `spec/` a package that core depends on: changes `spec/` and adds a third published distribution.
- Symlink the file into the package: symlinks are lost or rejected by some build backends and on Windows checkouts.
- Generate the copy at build time with a custom build hook: needs a different build backend for one file.
- Embed the catalog as a Python literal: harder to compare with the spec and easy to edit by hand.

## Consequences

Two copies exist in the repository; the equality test keeps them identical. Updating the catalog means editing the spec file and copying it.
