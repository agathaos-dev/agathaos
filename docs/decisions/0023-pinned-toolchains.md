# 0023. Pinned toolchains and CI actions

- Status: Accepted
- Date: 2026-10-21
- Source: phase 0 plan, approved by the maintainer

## Context

Phase 5 requires byte-identical scanner output, and CI must give the same result as a developer machine. Tool versions move fast (checked 2026-10-21).

## Decision

Python 3.12; uv 0.13.4 in CI and `required-version >= 0.13.4`; ruff 0.17.1 and mypy 2.4.0 exact; Node 24 LTS in CI (`engines >= 22.12`); pnpm 12.14.0 in `packageManager`; exact npm versions (React 19.3.1, TypeScript 7.0.2, Vite 8.3.4, vitest 5.0.5); Rust 1.99.1 in `rust-toolchain.toml`. GitHub Actions are pinned by commit SHA with the version in a comment. Packages published less than pnpm's minimum release age are not used (Vite 8.3.5 was one day old, so 8.3.4).

## Alternatives considered

- Float on latest/stable: no update work, but results drift between machines and runs.
- Pin actions by major tag: readable, but a moved tag changes CI silently.

## Consequences

Upgrades are explicit PRs. Local machines need uv >= 0.13.4 and pnpm 12; corepack cannot run pnpm 12 (native binary), so web/README.md documents installing it directly.
