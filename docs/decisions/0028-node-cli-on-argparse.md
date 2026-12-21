# 0028. Node CLI on stdlib argparse

- Status: Accepted
- Date: 2026-10-22
- Source: phase 2 worker session (MVP run authorized by Luis Fuentes); listed in the phase 2 report for review

## Context

The `agatha` command (`docs/specs/02-node.md`) has about fifteen subcommands with a
few flags each. Phase 0 already wired `agatha_node.cli:main` on `argparse`. The
CLI is also driven in-process by tests (`main(argv)` returning an exit code).

## Decision

Keep the standard library `argparse` with subcommands. `main(argv) -> int` is the
only entry point; commands write to stdout/stderr and return an exit code
(0 ok, 1 check failed, 2 usage or configuration error, 3 needs the web flow).

## Alternatives considered

- typer 0.2x (on click): nicer help and type-driven options, but two runtime
  dependencies for a CLI that argparse covers.
- click 8.5: one dependency (already pulled by uvicorn), decorators instead of a
  parser tree; no capability we need that argparse lacks.

## Consequences

No CLI dependency. Help text is plainer. Switching later is local to `cli.py`.
