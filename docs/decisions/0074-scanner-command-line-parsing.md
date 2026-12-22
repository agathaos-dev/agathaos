# 0074. agatha-scan parses its command line with clap (derive, no color)

- Status: Proposed
- Date: 2026-10-24
- Source: Agatha session on task "agatha-scan index: pinned SCIP indexers,
  normalized index and hash"
  (`sha256:9fd23153f8308d3c5d748a0b3f9eb7c80f71054e52e456e93476f36eecb85117`);
  Agatha decision
  `sha256:420b8ac48988a440640a3bbcf52799f536e0b989acadbf32266b4d26d42a948f`,
  recommended alternative 0, waiting for a person's signature

## Context

The phase 5 plan leaves the scanner's CLI crate to a decision. Until task 2 the
binary only answered `--version`, parsed by hand in `main.rs`. Phase 5 adds
`index` and `indexers install` now, then `graph`, `eval` (task 3) and `sarif` (task 4):
nested subcommands with two to five `--flag value` options each.

The binary is MIT, built on every PR, and its output must be byte-identical
across machines. Parsing does not touch the output, but every dependency is
pinned and reviewed.

Checked 2026-10-24 on crates.io: clap 4.6.7 (2026-09-14), lexopt 0.3.2
(2026-02-28).

## Decision

clap 4.6.7 with `derive`, default features off except `std`, `derive`,
`help`, `usage` and `error-context` (no `color`, so no terminal detection).
`main.rs` declares the commands as types; usage errors exit with 2, runtime
errors print `agatha-scan: error: ...` and exit with 1.

It adds 7 crates to the lock: clap, clap_builder, clap_derive, clap_lex,
anstyle, heck and syn 3 (the scip crate already pulls syn 2 through
thiserror).

This is implemented provisionally in the task 2 pull request, which stays open
until the decision is signed. Another alternative changes only `main.rs` and
`Cargo.toml`: the commands live in the library (`index::run`,
`install::install`).

## Alternatives considered

- lexopt 0.3.2: no dependencies, but help text, subcommand dispatch and usage
  errors are written by hand, and grow with task 3 and task 4.
- Parsing `std::env::args` by hand: the same work as lexopt without its
  handling of `--flag=value` and of non-UTF-8 arguments.

## Consequences

- New commands are one enum variant each, with generated `--help`.
- `--version` prints `scanner_version` (decision 0075), not clap's default.
- A command-line test (`tests/cli.rs`) checks exit codes, so a change of
  parser cannot change them silently.
