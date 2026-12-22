# 0075. Pinned SCIP indexers: a full npm lock in the binary, an explicit install, and scanner_version

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "agatha-scan index: pinned SCIP indexers,
  normalized index and hash"
  (`sha256:9fd23153f8308d3c5d748a0b3f9eb7c80f71054e52e456e93476f36eecb85117`);
  for review in its PR. Implements "indexer versions are pinned in
  `scanner/indexers.lock`; `scanner_version` includes the lock hash"
  (`docs/specs/05-scanner-rules-gates.md`).

## Context

Facts checked on 2026-10-24:

- `@sourcegraph/scip-python` 0.6.8 and `@sourcegraph/scip-typescript` 0.5.2
  are the current npm releases. scip-typescript declares `engines.node`
  `>=22.13.0`; scip-python needs Python >= 3.10 (its README) and declares no
  engine.
- Both declare caret dependencies: scip-typescript `typescript ^6.0.3`,
  scip-python `ts-node ^10.5.0`, `vscode-languageserver ^7.0.0` and others.
  Pinning only the two top-level versions would let a new TypeScript release
  change the index.
- The npm lock of both has 66 packages besides the root, each with a
  `resolved` URL on registry.npmjs.org and a sha512 `integrity`; 20 of them
  are TypeScript 7's optional per-platform binaries, so npm installs 47 on
  macOS arm64.
  scip-typescript gets its own TypeScript 6.0.3 (nested); TypeScript 7.0.2 is
  hoisted as ts-node's peer.
- scip-python (bundled source, 0.6.8) runs `pip3 list` (else `pip list`) and
  then a script under `python3` (else `python`) to learn the installed
  packages, unless it gets `--environment FILE`. `pip3` and `python3` can
  belong to different environments; a uv virtualenv has no pip at all. Pyright,
  inside scip-python, resolves imports with `python3` (else `python`).
- With `--environment` listing the distributions of that `python3`,
  third-party imports get symbols with package and version
  (`scip-python python anyio 4.15.1 anyio/__init__:`). With an empty list they
  become `local` symbols.

## Decision

- **The lock.** `scanner/indexers.lock` is the npm lockfile (v3) of a private
  package that depends on exactly the two indexers. Every package, transitive
  ones included, is pinned by version and sha512 integrity. It is generated
  with npm, never edited by hand (see `scanner/README.md`). Tests check that
  the root dependencies are exact versions and every entry has sha512
  integrity from the npm registry.
- **In the binary.** The lock is compiled in (`include_bytes!`). A build of
  agatha-scan always installs and runs the indexers it was built with.
- **scanner_version** = crate version + lock hash, as SemVer build metadata:
  `0.1.0+lock.<sha256 hex of the lock bytes>`. `agatha-scan --version` prints
  it; it is `gate.evaluated.scanner_version` and `tool_info.version` of every
  index. `.gitattributes` keeps git from converting the lock's line endings.
- **Install is explicit.** `agatha-scan indexers install [--cache DIR]` writes
  the lock and a matching `package.json` into a staging directory, runs
  `npm ci --ignore-scripts --no-audit --no-fund --no-update-notifier`, checks
  both packages, and renames the staging directory to
  `<cache>/indexers/<lock hash>`. A cache directory is complete or absent;
  installing again is a no-op. It is the only command that reaches the
  network. `npm ci` verifies every tarball against the lock's integrity, also
  behind a registry mirror.
- **Index never installs.** `agatha-scan index` uses the cache or stops with
  "`<indexer> <version>` is not installed in <dir>: run
  `agatha-scan indexers install`".
- **Cache directory**: `--cache`, else `$AGATHA_SCAN_CACHE`, else
  `$XDG_CACHE_HOME/agatha-scan`, else `~/.cache/agatha-scan`.
- **Tools.** Before any indexer runs, `index` checks Node.js on PATH
  (>= 22.13.0, equal to scip-typescript's engine; a test ties the two) and, if
  there are Python files, `python3` (else `python`) >= 3.10. Both are asked
  from the checkout root, where the indexers run, so a version manager's shim
  (pyenv, asdf, mise, volta) picks the same interpreter for the check and for
  the indexer. Programs and the cache are resolved to absolute paths. Each
  failure is one message naming the program, the version found and the
  version needed, with exit code 1.
- **Python environment.** The scanner runs that `python3 -c` from the
  checkout root, as the Pyright inside scip-python does, so PYTHONPATH and
  user site-packages count the same. Like Pyright's own probe, the script
  first drops `""` and the working directory from `sys.path`, so no file of
  the repository is imported. It reports the version before importing
  anything Python 2.7 lacks, so an old Python gets the "too old" message, not
  a traceback (checked with macOS's Python 3.9.6). Then it lists every
  distribution with its `.py`/`.pyi` files, sorted, as scip-python's own
  script does, and the scanner passes the list with `--environment`. pip is
  not needed, and the list is the one of the interpreter that resolves
  imports.
- **CI.** The scanner job sets up Node 24.22.0 and Python 3.12, restores
  `$AGATHA_SCAN_CACHE/indexers` with `actions/cache` v6.1.0 keyed by OS,
  architecture and `hashFiles('scanner/indexers.lock')`, runs
  `cargo run -- indexers install` as a setup step, and runs
  `cargo test -- --include-ignored`. Tests that need the real indexers are
  `#[ignore]` so that `cargo test` without them stays offline and green.

## Alternatives considered

- **Top-level versions and integrity only** (`npm install pkg@x.y.z`): the
  transitive caret ranges float, so the same lock could produce different
  indexes on different days.
- **A lock read from disk at run time**: a binary copied elsewhere would have
  no lock, or another one, and `scanner_version` would not identify it.
- **Installing on demand inside `index`**: a hidden network call in the
  command that gates PRs, and in tests. The explicit step is cacheable by the
  GitHub Action (task 7) with the same key.
- **Letting scip-python run pip**: depends on which `pip3` is on PATH, which
  may not be the `python3` that resolves imports, and fails in uv virtualenvs.
- **Isolated mode (`python3 -I`) from a temporary directory**: safe, but it
  leaves PYTHONPATH and user site-packages out of the list while Pyright
  resolves imports from them, and a shim may choose another interpreter
  outside the checkout. Found in review.
- **An empty `--environment`**: deterministic, but third-party imports lose
  their package, which `external:<pkg>` rules need (task 3).

## Consequences

- Updating an indexer is: regenerate the lock (`scanner/README.md`), update
  `tools::MIN_NODE` if the engine changed (a test fails otherwise), review the
  golden files the tests print, and accept a new `scanner_version`.
- The install depends on the platform only through npm's optional packages
  (TypeScript 7's native binaries, used by nobody at run time); the CI cache
  key includes OS and architecture.
- The Node and Python versions, and the installed Python packages, still
  influence the index and are not part of `scanner_version`. Spec question
  0021 asks what "same inputs" covers.
