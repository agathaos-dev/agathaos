# 0076. agatha-scan index: the checkout in place, and a normalized index with its hash

- Status: Proposed
- Date: 2026-10-24
- Source: Agatha session on task "agatha-scan index: pinned SCIP indexers,
  normalized index and hash"
  (`sha256:9fd23153f8308d3c5d748a0b3f9eb7c80f71054e52e456e93476f36eecb85117`).
  What is indexed is Agatha decision
  `sha256:476817b593921435016980824de04809d911bbf3d050fd34f91db68091642322`,
  recommended alternative 0, waiting for a person's signature; the
  normalization is for review in the PR.

## Context

`agatha-scan index --repo DIR --commit SHA --out DIR` writes `index.scip` and
`index.hash`, and "same inputs give byte-identical output" (spec 05, phase 5
acceptance criterion 2). Observed on 2026-10-24 with the pinned indexers
(decision 0075), on the fixture repositories, reading the output with the
`scip` CLI v0.10.0 (`scip print --json`) and the `scip` crate 0.10.0:

- Two runs on copies of the same files in different directories differ only
  in `Metadata.project_root` (the absolute `file://` URI of the checkout).
- Neither indexer writes `tool_info.arguments`; the crate exposes them, and
  other SCIP indexers put paths there.
- Documents: scip-python lists them in path order; scip-typescript in the
  order of its program. Occurrences are not sorted by position
  (scip-python writes `[6, 26, 29]` before `[6, 9, 14]`).
- scip-python writes one `Index` message per document, concatenated; protobuf
  merges them when parsing.
- Both write the deprecated `range`; SCIP 0.9 added the `typed_range` oneof
  (`single_line_range`/`multi_line_range`), and the crate reads both.
- scip-python leaves `Document.language` empty; scip-typescript writes
  `TypeScript`.
- scip-python with a relative `--cwd` (`.`) writes an index without documents
  and no error. Its `--project-version` defaults to the git revision, which
  would put the commit into every symbol, so base and head symbols would never
  match.
- scip-typescript with project arguments writes paths relative to `--cwd`
  (`web/src/...`).

## Decision

**What is indexed** (the recommended alternative of the proposal):

- `--repo` is the root of a git checkout whose HEAD is `--commit` (7 to 64
  hexadecimal digits, resolved to the full id), whose tracked files are
  unmodified and which has no untracked files (`git status
  --untracked-files=all` is empty; ignored files are allowed). Anything else
  is an error naming each path and whether it is modified or untracked.
- Untracked files are refused, not only left out: the indexers resolve the
  imports of tracked files against every file on disk, so an untracked
  `helper.py` imported by a tracked file changes that file's symbols and the
  hash (found in review). Ignored files (`node_modules`, `.venv`, generated
  code) are part of the environment, like installed packages (spec question
  0021).
- The indexers run on that checkout, so third-party packages resolve from the
  installed environment (`node_modules`, the Python on PATH).
- Only documents of files tracked at the commit (`git ls-tree -r`) are kept;
  documents of ignored files are dropped.
- git runs without the `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` and
  similar variables, which a git hook would otherwise pass to the scanner.

**Languages.** Python if a tracked file ends in `.py` or `.pyi`. TypeScript
projects are the directories with a tracked `tsconfig.json` (outside
`node_modules`), passed to scip-typescript as `./dir`. TypeScript files with no
`tsconfig.json` are reported in a note and not indexed (the tree-sitter
fallback is task 3). scip-python runs with an absolute `--cwd`,
`--project-name . --project-version .` (SCIP's empty package placeholders, the
same in every commit) and `--environment` (decision 0075).

**Normalization** (`scanner/src/normalize.rs`):

- `metadata.project_root` = `file:///repo`; `tool_info` = name `agatha-scan`,
  version `scanner_version`, arguments the indexers that ran
  (`scip-python 0.6.8`, `scip-typescript 0.5.2`), sorted; protocol version
  unspecified; text encoding kept when all indexers agree.
- Documents of all indexers in one index, sorted by path then language;
  documents with the same path and language are merged. Empty Python
  languages become `Python`.
- Ranges are read from the typed fields or the deprecated `range`, and written
  typed only (the deprecated fields are cleared). `normalize::range` is the
  reader for task 3.
- Occurrences sorted by range, then symbol, then their encoded bytes;
  document symbols and external symbols by symbol then bytes; relationships
  and diagnostics likewise. Exact duplicates are removed.
- `index.hash` = `sha256:<hex of index.scip>` and a newline, the format of
  `gate.evaluated.index_hash`. stdout prints the same line. Both files are
  written as `.partial` and then renamed, so a failed write never pairs a new
  index with an old hash.

## Alternatives considered

- **Export the commit to a temporary directory** (the other alternative of the
  proposal): content only from the commit and any `--repo` state accepted, but
  third-party imports do not resolve without installing dependencies into the
  export, so `external:<pkg>` rules would not work.
- **Keep the indexers' range encoding**: two encodings of the same range
  would give different bytes for the same code once an indexer moves to typed
  ranges.
- **Keep one index per language**: two files and two hashes per commit, and
  task 3 would merge them anyway.
- **Golden files with `scip print --json`**: needs the Go CLI in CI. The tests
  print their own summary (positions, roles, symbols) from the crate.

## Consequences

- Determinism is tested end to end: the same commit checked out in two
  directories gives byte-identical `index.scip` and `index.hash`
  (`two_runs_in_different_directories_are_byte_identical`). Goldens of both
  fixtures pin the content; the Python golden was the same with Python 3.12
  and 3.14, but the fixtures import no standard library module (see spec
  question 0021).
- The caller checks out each commit (task 5, task 7): base and head need two
  checkouts, each clean. `--out` inside a checkout must be ignored, or the
  next run there is refused.
- Not detected: files marked skip-worktree or assume-unchanged (sparse
  checkouts) pass the clean check even when they differ on disk.
- The index still depends on the installed packages and interpreter versions
  (spec question 0021).
- A newer indexer that writes typed ranges gives the same bytes as long as
  the occurrences are the same.
