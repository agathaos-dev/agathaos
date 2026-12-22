# 0021. Repository hosting and package names

- Status: Accepted
- Date: 2026-10-21
- Source: phase 0 plan, approved by the maintainer

## Context

Phase 0 needs a GitHub repository for CI and the CLA check. Spec 02 said `uv tool install agatha`, but the PyPI name `agatha` belongs to an unrelated project.

## Decision

The repository is `agathaos-dev/agathaos`, private until the open-source release (phase 7). Python distributions are `agathaos` (node; import `agatha_node`, command `agatha`) and `agathaos-core` (import `agatha_core`). The scanner crate is `agatha-scan`. Import names and the `agatha` command keep the product name.

## Alternatives considered

- Request the `agatha` name on PyPI under PEP 541: possible later, uncertain and slow.
- `agatha-node` / `agatha-core`: free too, but the owner chose the agathaOS name.

## Consequences

docs/specs/02-node.md now says `uv tool install agathaos`. On GitHub's Free plan a private repository has no branch protection, so CI and `cla` report but cannot be required until the repository is public or the plan changes.
