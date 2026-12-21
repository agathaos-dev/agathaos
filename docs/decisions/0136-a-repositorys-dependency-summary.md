# 0136. A repository's dependency summary

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha task "R2 A repository's dependency summary (agatha baseline
  graph, agatha_repo_summary)" (`sha256:6fa9f25e…`), session `sha256:46a40216…`.

## Context

- **A pilot's baseline needs the shape of its code.** Before anyone proposes
  rules for a repository, a person and its agents need to know its modules,
  how they depend on each other, and what they import from outside.
- **The scanner already has the facts.** `agatha-scan index` and
  `agatha-scan graph` (decisions 0076 and 0077) give every file edge and
  `external:<package>` node. But the graph of agathaOS is 6.8 MB of JSON, too
  much to read.

## Decision

- **`agatha baseline graph [--repo PATH] [--commit REV] [--out FILE]`** indexes
  the commit in a clean temporary worktree, as `gate eval` does (`--setup`,
  `--bin-dir`), and summarizes the graph. It needs no team and emits no event.
- **Modules** are the first directories below the directories every indexed
  file shares (`shop/api` when every file is under `shop/`). Files directly in
  those directories form a module named after them (`.` at the root).
- **Candidate layers** are listed top first. A module's layer is the longest
  chain of module dependencies below it, so no edge goes up. The modules of one
  cycle share a layer. Modules with no dependency to or from another module are
  listed apart, as `independent`, rather than in the bottom layer.
- **The summary also lists** the heaviest module and file edges by references
  (`--top`, default 10), module and file cycles (strongly connected
  components of size > 1), and external packages with references, files and
  modules.
- **It depends only on the graph.** Everything is sorted, so the same graph
  gives the same bytes. JSON (`format: 1`) and Markdown are written next to
  each other. By default they go to `.agatha/baseline/graph.json` and
  `graph.md` in the repository, behind their own `.gitignore`.
- **`agatha_repo_summary`** is a read-only MCP tool. It returns that file of
  the agent's linked repository, plus `head` and `stale`. It does not run the
  scanner: indexing takes minutes and needs Node.js and the indexers.

## Alternatives considered

- **Modules as top-level directories always.** A repository whose code is all
  under `src/` or one package would then have one module.
- **A fixed depth option.** Left out until a pilot needs it. The shared-prefix
  rule covers agathaOS and both fixtures.
- **Layers bottom-up with isolated modules in the bottom layer.** `web` would
  then sit beside `core`, which reads as a claim about the code that the
  graph does not make.
- **Run the scanner from the MCP tool.** Too slow for a tool call, and it
  writes worktrees in the agent's repository.
- **Put the summary in the log as an event.** That would be a format change
  (spec, catalog, vectors). R3 turns the summary into proposed rules, which
  are decisions already.

## Consequences

- **On agathaOS** the summary shows `node` → `core` (1682 references) and
  `node` → `integrations`. It does not show `web` → `node`: the web reaches
  the node over HTTP, not through code references, so `web` is independent.
  The signed layers rule `[web/**, node/**, core/**]` has no back edge.
  Recorded in `docs/dogfood/baseline-graph.md`.
- **Two file cycles in agathaOS** show up: one in core, one of eight node modules.
- **Rust is not indexed** (decision 0076), so `scanner/` shows only its
  fixture repositories.
