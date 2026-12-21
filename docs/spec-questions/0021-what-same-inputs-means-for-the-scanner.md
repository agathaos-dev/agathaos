# 0021. What "same inputs" means for a scanner result

- Status: Resolved
- Found in: phase 5 T2, `agatha-scan index` (decisions 0075 and 0076)
- Pinned by:
  - `scanner/tests/index.rs::two_runs_in_different_directories_are_byte_identical`;
  - `scanner/tests/index.rs::python_fixture_is_indexed` and
    `typescript_fixture_is_indexed` (golden files);
  - `scanner/tests/cli.rs::scanner_version_is_the_crate_version_plus_the_lock_hash`.

SPEC section 8: a `gate.evaluated` includes `commit`, `scanner_version`,
`index_hash` and `rule_versions`, and "any node can re-run it and MUST get the
same result, otherwise the evaluation is disputed". Spec 05: "Same inputs give
byte-identical output."

The scanner pins what it controls: the commit, the indexers and their whole
dependency tree (`scanner_version` = crate version + lock hash). Three inputs
that also change the index are outside it:

1. **Installed third-party packages.** scip-python names an imported package
   with the version installed in the Python environment
   (`scip-python python anyio 4.15.1 ...`); scip-typescript resolves imports
   from `node_modules`. A node with another version, or without the package,
   gets other symbols, so another `index_hash`.
2. **Interpreter versions.** Node runs both indexers; the Python version
   decides which typeshed stubs apply. The fixtures gave the same bytes with
   Python 3.12 and 3.14, but they import no standard library module. A module
   with `import json` and `from typing import List` added to the Python
   fixture gives different hashes under Python 3.12.13 and 3.14.6 (checked
   2026-10-24; the review saw the same with 3.15, in the documentation text of
   `typing` symbols).
3. **Ignored files.** The scanner refuses untracked files (decision 0076) but
   allows ignored ones (`node_modules`, `.venv`, generated code), and imports
   resolve against them.
4. **The repository's own configuration** (`pyproject.toml`, `tsconfig.json`)
   is part of the commit, so it is covered.

So two honest nodes can compute different `index_hash` values for the same
commit, scanner version and rules. If the rule results are the same, is the
evaluation disputed?

## Reading implemented

- `index_hash` covers the normalized bytes only. Neither the environment nor
  the interpreter versions are recorded.
- CI pins Node 24.22.0 and Python 3.12; the fixtures import no third-party
  package and no standard library module.

## Questions

1. **What makes two evaluations "the same result"?**
   - a. The same `result` and `violations` (anchors included), whatever the
     `index_hash`. A different hash with the same result is not a dispute.
   - b. The same `index_hash` as well. Then every node that re-evaluates must
     reproduce the CI environment exactly.
2. **Should the evaluation record the environment?**
   - a. No: the scanner documents the environment it expects (the Action's
     versions), and differences show up as disputes.
   - b. Yes, as an `environment` digest next to `index_hash`: Node and Python
     versions and the hash of the Python package list. A dispute could then
     say "different environment" instead of "different result". This changes
     the `gate.evaluated` data (SPEC and catalog).
   - c. Yes, inside the index: add them to `tool_info.arguments`, so
     `index_hash` covers them, with no SPEC change. Any version difference then
     changes the hash.
3. **Should the Action install the repository's dependencies before
   indexing** (`uv sync --locked`, `pnpm install --frozen-lockfile`), so that
   third-party symbols come from the lockfiles in the commit? It makes the
   environment a function of the commit, and costs time on every PR.

Proposed: 1a, 2a for now, 3 yes for the repositories whose rules use
`external:<pkg>`. With 1a, a re-evaluation from a developer node is disputed
only when the rule result differs, and a different environment is a reason to
look, not a verdict.

## Resolution

Resolved by Luis Fuentes on 2026-10-24, in PR #42, "Spec answers 2: gate
evaluations and disputes" (decisions 0101 and 0102):

1. **a.** Two evaluations are the same result when `result` and `violations`
   are equal, whatever `index_hash`: the index hash is no longer a dispute
   input.
2. **a.** The environment is not recorded; the Action's environment is the
   reference, documented in spec 05.
3. **Yes.** The Action installs the locked dependencies before indexing
   (`setup`), the default for repositories whose rules name `external:`.
