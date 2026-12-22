# 0078. Tree-sitter fallback: `index` reads the imports of files no SCIP indexer covers

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "agatha-scan graph and eval: dependency graph
  and structural rules"
  (`sha256:718bb2808265c830e7054a2b695dc056517e63887433215d80c041f1c1d2a6d3`).
  Decision 0012 settles the fallback; this records how. For review in the task 3
  pull request.

## Context

Decision 0012 and spec 05: the scanner "falls back to tree-sitter for files
without" a SCIP indexer. After task 2, such files had no document: TypeScript
without a `tsconfig.json` (a note said so), files outside a project's
`include` (`web/scripts/seed.ts` next to `"include": ["src"]`), and Python in
hidden directories, which scip-python skips (`.github/scripts/*.py`). On
agathaOS at the task 3 branch, 4 of 162 tracked Python and TypeScript files.

Checked 2026-10-24 on crates.io and by loading each grammar:

- tree-sitter 0.27.1 (2026-10-08) reads grammar ABI 13 to 15.
- tree-sitter-python 0.25.0 (2025-09-11, ABI 15) and tree-sitter-typescript
  0.23.2 (2024-11-11, ABI 14, `typescript` and `tsx`) depend on
  `tree-sitter-language` ^0.1, not on tree-sitter, so they load into 0.27.1:
  no older tree-sitter, no fork, nothing forced.
- tree-sitter 0.27.1 pulls regex, streaming-iterator, tree-sitter-language
  0.1.9 and, to build, cc. cc 1.10.0 (2026-10-23) and find-msvc-tools 0.1.15
  (2026-10-19) were less than a week old; the lock pins cc 1.8.0
  (2026-10-11) and find-msvc-tools 0.1.14 (2026-09-25).

## Decision

The fallback runs inside `index`, after the indexers, on the tracked files
with a Python (`.py`, `.pyi`) or TypeScript (`.ts`, `.mts`, `.cts`, `.tsx`)
extension that no indexer document covers (`scanner/src/fallback.rs`).

- **Output: SCIP, imports only.** Each file gets a document (language
  `Python`, `TypeScript` or `TypeScriptReact`, UTF-8 byte columns) that
  defines its module symbol at 0:0-0:0 and has one `Import` occurrence per
  import, at the module name or string literal. `normalize` treats the
  fallback's part like an indexer's, so the index hash covers it.
- **Symbols, scheme `agatha-scan`.** A tracked file is `agatha-scan file . .
  <path>`, one namespace descriptor per path segment (`` web/`vite.config.ts`/ ``);
  `graph` reads the path back (`symbols::file_of`), whichever indexer covers
  the target. A third-party package is `agatha-scan <npm|python> <package> .
  <module>/`.
- **Python resolution.** `import a.b` and `from a.b import c` (the submodule
  `a/b/c.py` when tracked), relative imports from the file's package. Absolute
  modules are looked up under the root, `src/`, and each directory holding a
  tracked `pyproject.toml` or `setup.py` and its `src/`; otherwise the package
  is the top-level module (decision 0077 maps it to the indexer's package
  when the index knows one).
- **TypeScript resolution.** `import`/`export ... from`, `import x =
  require()`, `import()` and `require()` with a string literal. Relative
  specifiers try the path, then `.ts`, `.tsx`, `.d.ts`, `.mts`, `.cts`, `.js`,
  `.jsx`, `.mjs`, `.cjs`, `.json`, then `/index` with each, and `.js` written
  for `.ts`; bare specifiers name `@scope/name` or `name`, and `node:*` is
  `node`. No path mapping (`paths` in a tsconfig).
- Imports that resolve to nothing (a relative path to an untracked file, an
  absolute path) are left out.
- Only regular files are read: a tracked symlink could point outside the
  checkout, or at a device that never ends (`a.py -> /dev/zero` hung the
  first version of the test), so it gets no document.
- `tool_info.arguments` lists the grammars used (`tree-sitter-python 0.25.0`,
  `tree-sitter-typescript 0.23.2`; a test checks them against Cargo.lock),
  and `index` notes how many files the fallback read. TypeScript without a
  `tsconfig.json` needs neither Node nor the indexers.

## Alternatives considered

- **Fallback in `graph`/`eval`, reading the checkout**: `eval` would need
  both checkouts besides the indexes, the Action could not cache an index
  alone, and `index_hash` would not cover what the fallback saw.
- **Point fallback imports at the indexers' symbols** (`scip-python python .
  . `shop.db`/__init__:`): needs each indexer's naming rules in the fallback;
  a path symbol resolves the same whatever covers the target.
- **Every symbol, not only imports**: tree-sitter has no name resolution, so
  calls could not be tied to their definitions; imports carry the file
  dependency the rules need.
- **JavaScript files too**: not a detected language in spec 05; the TSX
  grammar could parse them later.

## Consequences

- Only file-level dependencies come from the fallback: its references
  enclose in the module symbol, so `symbol:` patterns on the referencing side
  see the file's module, and on the referenced side the target file's path
  symbol.
- Python resolution is a heuristic: it does not know the standard library, so
  `import os` is `os` unless the index's other symbols name its package, and
  it can resolve to a tracked file where Python would pick an installed
  package of the same name.
- The SCIP indexers are not guarded the same way: whether scip-python or
  scip-typescript follow a tracked symlink to a device was not checked. On
  untrusted pull requests (task 7), `index` could refuse tracked symlinks that
  leave the checkout.
- Adding the crates grows the build (C grammars compiled by cc), on every
  machine that builds the scanner.
