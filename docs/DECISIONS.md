# Decisions already taken

This table indexes decisions 0001-0025, the ones taken before and during phase 0.
Each has a record in `docs/decisions/NNNN-title.md` with context, alternatives
and consequences. Change any of them only with a new decision that supersedes it.

Later decisions (0026 onward) are recorded only as `docs/decisions/NNNN-title.md`
files and are not listed here, so parallel pull requests never edit the same
file. Writing a decision means adding one file (copy `0000-template.md`); do not
add rows to this table. To list them:

```
ls docs/decisions/                                         # every record, in number order
for f in docs/decisions/0*.md; do head -n1 "$f"; done      # their titles
```

Since phase 6 (2026-10-27), open questions and architecture decisions are
proposed in agathaOS's own Agatha team with their rationale, and a person signs
them there. A record here is an implementation choice that rides with a pull
request.

| # | Decision | Reason |
| --- | --- | --- |
| 0001 | Agatha is the metasystem; code generation is delegated to any agent | Avoid competing with agent vendors; stay neutral |
| 0002 | Append-only signed event log; state is a projection | Auditability; no hand-written state |
| 0003 | Local-first nodes; team log synced through a git repository | No infrastructure to start; reuses forge permissions |
| 0004 | One projection implementation (Python `core`); other languages produce or consume events only | Prevent divergent state across nodes |
| 0005 | Canonical JSON (RFC 8785 subset), SHA-256 ids, ed25519 for nodes, WebAuthn ES256 for people | Interoperable, verifiable, presence-bound authority |
| 0006 | Node keys never sign person events | An agent on the same machine must not be able to decide |
| 0007 | Agents identified as person + tool; sessions distinguish instances | Simple identity that maps to how teams work |
| 0008 | Any decider in scope can supersede a decision; originals remain | Decisions evolve without losing history |
| 0009 | Coordination unit is the person, not the agent; ordered queues proposed by Agatha and confirmed by a person | No conflicts between people; agents' internal order is the tool's job |
| 0010 | Task = issue-sized unit, may span several PRs and repos; initiative may span repos | Matches how trackers and teams split work |
| 0011 | Trace levels 1–3 configurable per scope, default 2; level 3 redacted | Detail where needed, without leaking secrets |
| 0012 | Code index via SCIP with tree-sitter fallback, produced by a Rust scanner; never stored in the log | Precise references, standard format, reproducible |
| 0013 | Rules carried by signed decisions; enforced at gates; evaluations reproducible and optionally restricted to trusted CI | Decisions that are enforced, not just documented |
| 0014 | Code quality first ingested from existing tools via SARIF; own analysis later | Do not rebuild mature tools |
| 0015 | Python + FastAPI, React + Vite, SQLite/Postgres, Rust only for the scanner | Speed of development; single-binary scanner for CI |
| 0016 | English identifiers; UI in en, es, pt-BR | Global open-source adoption; Brazil is half of LATAM developers |
| 0017 | AGPL for core/node/web/server; MIT for spec, scanner, integrations; CLA; commercial license for on-premise | Open source with a protected hosted business |
| 0018 | Connectors open source with polling; hosted service adds webhooks | Charge for operation, not for functions |
| 0019 | First tracker connector: Shortcut (Epic = initiative, Story = task) | The pilot teams use Shortcut |
| 0020 | Signals (algedonic) bypass queues and go to deciders' inbox | Urgent risks cannot wait for the normal cycle |
| 0021 | Repository `agathaos-dev/agathaos`; distributions `agathaos` and `agathaos-core`, crate `agatha-scan` | The PyPI name `agatha` is taken |
| 0022 | Virtual uv workspace (core, node); spec stays a plain directory tested from the root; ruff excludes spec | spec changes only with a person's approval |
| 0023 | Toolchains and CI actions pinned (Rust 1.99.1, uv 0.13.4, pnpm 12, actions by SHA) | Reproducible results across machines and runs |
| 0024 | `AGPL-3.0-only` and `MIT` per directory; holder Luis Fuentes; root files MIT | Make decision 0017 precise and checkable |
| 0025 | Own CLA check workflow with signatures on a `cla-signatures` branch | CLA Assistant Lite is archived; no third-party custody |
