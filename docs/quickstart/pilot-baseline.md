# A pilot's baseline

A pilot starts with a repository that has history and no Agatha. The baseline
tells the team what is there: the PRs and CI runs since a date, the shape of
the code, the changes of the period, and the architecture rules the code
already follows. Rules are then proposed as Agatha decisions, and a person
signs the ones the team wants enforced (decision 0138).

It assumes a node in the pilot's team (`agatha init`, `agatha team join`), the
scanner and its indexers (`scanner/README.md`), and a GitHub token for the
repository (`GITHUB_TOKEN`, else `gh auth token`).

## 1. Run the baseline

In a checkout of the repository:

```bash
agatha baseline --repo . --since 2026-10-01 --out ~/pilot/baseline
```

It runs, in order:

1. **`agatha repo link`**, unless the repository is linked to this team
   already. A repository linked to another team is refused (exit 2).
2. **The history since the date**, as `agatha ingest git --since` and
   `agatha ingest ci --since` do for this repository (decision 0134).
   `--no-forge` reads local git only and imports no CI.
3. **The dependency summary of HEAD**, as `agatha baseline graph` does
   (decision 0136). It indexes a clean temporary checkout; pass `--setup` and
   `--bin-dir` when imports need installed dependencies, for example
   `--setup "uv sync --locked -q" --bin-dir .venv/bin`. The summary is also
   written to `.agatha/baseline/graph.json`, where agents read it. Modules
   are the directories at the depth that names a part of the code (decision
   0187): `src/<package>/<domain>` in a modular monolith under `src/`. To
   choose them yourself, commit `.agatha/baseline.toml` (below).
4. **The change report** of the PRs merged from the day of `--since` to
   `--to` (default today), days in UTC unless `--utc-offset` says otherwise.

It writes three files to `--out`:

- `baseline.md`: history imported, dependency summary, candidate rules, next
  step and change report;
- `baseline.pdf`: the same, to send;
- `baseline.json`: the same as data.

Running it again is safe: the link is kept and history already in the log is
not imported twice.

### Choosing the modules: `.agatha/baseline.toml`

The automatic rule takes the first directories below the directories every
file shares, and goes down through wrapper directories: `src/` holding only
`src/<package>/` (an `src/__init__.py` does not count), or a package whose
subpackages hold its code: only `__init__.py` beside them, or two or more
subpackages with at least 90 % of its files, as a Django project package
with `urls.py`, `asgi.py` and `wsgi.py` beside its apps. Those own files form
a module of their own. An app's own subpackages (`commerce/models/`) stay in
the app.
When that is not the depth your rules talk about, list the module
directories, committed in the repository:

```toml
# .agatha/baseline.toml
module_roots = ["src/*/*", "admin_front/src/features/*"]
```

Each entry is a directory glob relative to the repository root, read as rule
globs are (`*` and `?` within one segment, `**` for any number of segments).
Every matching directory is a module (the outermost, when two match); the
directories above one are split into their subdirectories and own files;
everything else follows the automatic rule. The file is read at the commit
summarized, so a change takes effect once committed.

## 2. Propose the rules

The candidate rules in `baseline.md` hold on the summarized commit: a
`layers` rule over the candidate layers, and `must_not_depend` the other way
of each of the heaviest module dependencies, at most `--top` (default 10) in
all. Modules in a cycle are left out of the layers rule. They are facts of
the graph, not intents: a `tests` module may sit at the top of the layers.

In an agent session in the repository, with the `agatha` MCP server
installed, use the prompt `propose_baseline_rules` (in Claude Code,
`/mcp__agatha__propose_baseline_rules`). The agent reads
`agatha_repo_summary` and its `candidate_rules`, keeps the rules that state
an intent, and proposes each with `agatha_propose_decision`, with the
alternatives "Enforce it" and "Do not enforce it", its reasons and the
modules as files. It lists what it dropped, and why.

## 3. Sign them

The proposals arrive in the Agatha inbox (`agatha inbox`). A person signs
the alternative they choose. Nothing is enforced until then, and a signed
rule binds a pull request only once a gate lists it (`agatha gate configure`,
[spec 05](../specs/05-scanner-rules-gates.md)).
