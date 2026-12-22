# 0077. agatha-scan graph: file and symbol edges from SCIP references, packages as `external:<name>`

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "agatha-scan graph and eval: dependency graph
  and structural rules"
  (`sha256:718bb2808265c830e7054a2b695dc056517e63887433215d80c041f1c1d2a6d3`).
  For review in the task 3 pull request.

## Context

Spec 05: `agatha-scan graph --index DIR` "builds the module/file dependency
graph from SCIP references", and rules name third-party packages as
`external:<package>` and symbols as `symbol:<SCIP symbol glob>`. The index is
the normalized one of decision 0076. Observed on 2026-10-24 with the pinned
indexers (decision 0075), on the fixtures and on agathaOS itself (162
documents):

- Both indexers write the definition of a file's module symbol at 0:0-0:0,
  and an `enclosing_range` on the definitions of functions, classes and
  methods (scip-typescript also on the module symbol). Neither writes one on
  parameters or locals.
- scip-python names a module of the repository `scip-python python . .
  `pkg.mod`/...`, a third-party one with its distribution and version
  (`mcp-types 2.3.0 mcp_types/__init__:`), and the standard library
  `python-stdlib 3.11`. It also names some symbols of imported packages in
  the repository's `. .` package (`. . `mcp_types._types`/InputRequiredResult#`,
  `. . builtins/IPPROTO_IPV6#`), with no definition in the index.
- scip-typescript names symbols `npm <package.json name> <version>
  <path>`; references to TypeScript's own library are package `typescript`,
  and an import of `../package.json` is a symbol of the repository's own
  package that no document defines.

## Decision

`graph::build` reads a normalized index; `graph --index DIR` checks that
`index.hash` is the hash of `index.scip` and prints canonical JSON (Agatha's
canonical form, `json.rs`).

- **References.** Every occurrence without the `Definition` role, of a global
  symbol (not `local N`), is a reference from its document.
- **Targets.** The files that define the symbol (several for a merged
  TypeScript declaration); else the file a fallback symbol names (decision
  0078); else a package. References inside one file are not dependencies.
- **Packages.** The node is `external:<package>`, the package as the indexer
  names it. A pattern `external:<name>` matches any of a package's names: the
  package; for Python its PEP 503 form and the top-level module of the
  symbol; for npm `@types/x` also `x` (`@types/scope__x` also `@scope/x`).
  So `external:json` matches the standard library's `json` module, whose
  package is `python-stdlib`.
- **Symbols without a package.** A Python symbol in `. .` that nothing
  defines, or a fallback import, takes the packages that the other symbols
  of the same index give its top-level module (`mcp_types` -> `mcp-types`,
  `builtins` -> `python-stdlib`), else the module itself. One that names a
  directory or file of the repository (a namespace package) is no
  dependency, nor is an undefined symbol of a package that defines symbols
  in the index (the repository's own npm package).
- **Enclosing symbol.** The innermost definition whose enclosing range holds
  the reference (latest start, then earliest end, then symbol); else the
  file's module symbol. Symbol edges exist where it is known: with both
  indexers, always.
- **Output.** `{index_hash, files: [{path, language}], edges: [{from, to,
  references}], symbols: [{file, from, to, target, references}]}`, every list
  sorted, `references` counting the occurrences an edge stands for.

## Alternatives considered

- **Module-level edges** (`shop.db` rather than `shop/db/connection.py`):
  rules are path globs, so files are the natural node; a module is a glob.
- **External node per top-level module** (`external:json`,
  `external:builtins`): matches how Python code imports, but splits one
  distribution into several nodes and leaves npm alone. The names cover both
  readings without changing the node.
- **Trust scip-python's `. .` package**: on agathaOS it gave `external:os`,
  `external:mcp_types` and `external:mcp-types` for the same packages, so
  `external:mcp-types` would have missed references.
- **Write the graph into the index**: the graph is a pure function of the
  index, cheap to rebuild, and the index stays plain SCIP.

## Consequences

- `graph` and `eval` need only the index directories, not a checkout.
- External names depend on what is installed where the index was built
  (spec question 0021): without a package installed, scip-python names its
  symbols differently or not at all.
- A package's node can depend on other files of the index (the module map),
  so removing the only direct reference to `python-stdlib`'s `os` turns
  another file's `. . os/...` reference from `external:python-stdlib` into
  `external:os`. Patterns match by name, so `external:os` matches both.
- Graph golden files (`tests/golden/graph-*.txt`) pin both fixtures.
