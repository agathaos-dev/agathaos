# 0030. Node config in TOML, written by a small writer

- Status: Accepted
- Date: 2026-10-22
- Source: phase 2 worker session (MVP run authorized by Luis Fuentes); listed in the phase 2 report for review

## Context

`~/.agatha/config.toml` and `<repo>/.agatha/repo.toml` (`docs/specs/02-node.md`)
are TOML. Python 3.12 reads TOML (`tomllib`) but cannot write it. The files hold
strings, integers, booleans, string arrays and one level of tables.

## Decision

Read with `tomllib`; write with `agatha_node.tomlw`, a writer limited to those
value types, which raises on anything else. A test round-trips every written
file through `tomllib`. Files are written atomically (temp file + rename); the
config is 0600 because it holds the API token.

## Alternatives considered

- tomli-w 1.2.0 (2025-01-15): complete and small, but one more dependency for
  about forty lines of code.
- JSON config: no writer needed, but the spec names TOML and people edit it.

## Consequences

Comments in a hand-edited config are lost when the node rewrites it.
