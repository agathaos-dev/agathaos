# Spec 05 — scanner, rules, gates, SARIF

## Scanner binary (`agatha-scan`, Rust)

| Command | Does |
| --- | --- |
| `agatha-scan index --repo . --commit SHA --out DIR` | Runs the pinned SCIP indexer for each detected language (scip-python, scip-typescript first); falls back to tree-sitter for files without one; writes `index.scip` and `index.hash` |
| `agatha-scan graph --index DIR` | Builds the file dependency graph from SCIP references, with packages and symbol edges; canonical JSON output |
| `agatha-scan eval --index DIR --rules rules.json --base SHA --head SHA --repo R` | Evaluates the structural rules on the head graph, reports violations introduced relative to base |
| `agatha-scan sarif --in results.sarif --repo R --commit SHA [--baseline base.sarif] [--source NAME]` | Normalizes a SARIF 2.1.0 log into the data of an `analysis` evidence |

Reproducibility: indexer versions are pinned in `scanner/indexers.lock`;
`scanner_version` includes the lock hash. Same inputs give byte-identical output.

Index details (decisions 0075 and 0076):
- `agatha-scan indexers install [--cache DIR]` installs the lock with `npm ci`
  into `<cache>/indexers/<lock hash>`; it is the only command that reaches the
  network, and `index` never installs.
- `scanner_version` is `<crate version>+lock.<sha256 of indexers.lock>`.
- `index` indexes the checkout in place: HEAD must be `--commit`, tracked
  files unmodified and no untracked files; only files tracked at the commit
  are kept.
- The index is normalized: fixed `project_root` (`file:///repo`), `tool_info`
  naming agatha-scan and the indexers that ran, typed ranges, documents and
  occurrences sorted. `index.hash` is `sha256:<hex>` of `index.scip`.
- The environment (installed packages, interpreter versions, ignored files) is
  not recorded, and can change the index hash. The reference environment is
  the Action's: Node 24.22.0 and, on agathaOS, Python 3.12 with the locked
  dependencies installed by `--setup` before indexing, the default for a
  repository whose rules name `external:<package>`. Another index hash is not a
  dispute (decisions 0101 and 0102).
- Python and TypeScript files no indexer covers (TypeScript without a
  `tsconfig.json`, files outside a project's `include`, hidden directories)
  get a document with their imports, read with tree-sitter; their symbols use
  the scheme `agatha-scan` (decision 0078).
- Paths and symbols must be in Unicode NFC, as the canonical form requires
  (SPEC section 3): `index` refuses a document path or symbol that is not,
  naming the file, and `graph` and `eval` refuse such an index when they load
  it. Nothing is normalized (decision 0104).

Graph details (decision 0077):
- Every non-definition occurrence of a global symbol is a reference to the
  files defining the symbol, else to a package, `external:<package>`;
  references inside one file are not dependencies. Its enclosing symbol is
  the innermost definition whose enclosing range holds it, else the file's
  module symbol.
- `external:<name>` matches a package's names: the package, and for Python
  its PEP 503 form and top-level module (`external:json` matches the
  standard library's `json`), for npm `@types/x` also `x`.
- Output: canonical JSON `{index_hash, files, edges, symbols}`.

Eval details (decisions 0079 and 0080):
- `--index DIR` holds one index directory per commit, named by its full id
  (`index --out DIR/<commit>`); `--base` is optional (without it every
  violation at head counts); `--repo` names the anchors' repository; the
  rules file is an object from rule version to rule, as
  `agatha_core.rules.rules_in_force` returns it.
- Rules of other kinds are listed in `ignored`, for core. A structural rule
  without the fields of its kind gives an `invalid_rule` violation.
- A violation is one dependency between the nodes the patterns name (file,
  `external:<name>`, `symbol:<symbol>`), with all its references; it is
  introduced when the base has none of the same rule, `from`, `to` (and
  layers). A referencing end that `to` matches is inside the target and
  never breaks `must_not_depend` or `only_via` (overlapping patterns, decision
  0080). A `symbol:` pattern on the referencing side never matches inside a
  file the fallback read, and on the referenced side matches its path symbol
  only (decision 0078).
- Output: canonical JSON with `head`, `base`, their index hashes,
  `index_hash` (covering both, for `gate.evaluated`), `scanner_version`,
  `rule_versions`, `ignored`, `result` and `violations`. Exit 0 whether the
  rules pass or fail. The violation fields are listed in SPEC appendix A
  ("Rules"); a `file` or `symbol` anchor's `line` is 1-based (SPEC section 7).

## Rules (JSON, carried by decisions or `rule.defined`)

```json
{"kind": "must_not_depend", "from": "src/payments/**", "to": "src/inventory/**"}
{"kind": "only_via", "from": "src/**", "to": "external:httpx", "via": "src/http_client/**"}
{"kind": "layers", "order": ["src/api/**", "src/services/**", "src/domain/**"]}
{"kind": "requires_evidence", "evidence_kind": "ci", "result": "success"}
{"kind": "requires_evidence", "evidence_kind": "ci", "result": "success", "workflow": "CI"}
{"kind": "threshold", "source": "semgrep", "metric": "error", "op": "<=", "value": 0}
{"kind": "threshold", "source": "semgrep", "metric": "new.error", "op": "==", "value": 0}
```

Patterns are path globs; `external:<package>` denotes a third-party package;
`symbol:<SCIP symbol glob>` is accepted for finer rules. Every rule gets a version:
the id of the event that carries it, the `rule.defined` or the `decision.proposed`
(SPEC section 8, "Rules"; decision 0069).

A decision carries `rule`, in force whatever the alternative signed, or rules on
its alternatives: `{"id": "strict", "title": "...", "rule": {...}}`, where the
signed alternative's rule is in force and an alternative without one declines
it; never both (decision 0097). The fields of the known kinds (catalog `rules`)
are checked on receipt, on `decision.proposed` and `rule.defined`: a known kind
without its fields, or with one of another type, makes the event invalid. A rule
of an unknown kind is valid, and the gates that enforce it fail with
`unknown_kind` (decision 0099). Pattern syntax is the scanner's to check.

Semantics:
- `must_not_depend`: no reference from a symbol under `from` to a symbol under `to`.
- `only_via`: references from `from` to `to` only occur in files under `via`.
- `layers`: a file in layer i references only layers ≥ i.
- `requires_evidence`: on each PR of the target, for each `(repo, workflow)`,
  the latest evidence of `evidence_kind` (a catalog `evidence.kind`) whose
  result is not `cancelled` has `result`. A group whose evidence is all
  `cancelled` is no group (spec question 0032; decision 0120). Evidence without
  a workflow is a group of its own. With the optional `workflow`, only that
  workflow's evidence is read. agathaOS's rule without `workflow` means "every
  check green": CI, CLA and Agatha gate.
- `threshold`: on each PR of the target, the latest `analysis` evidence of
  `source` has `metric` (`new`, a SARIF level of `counts`: `error`, `warning`,
  `note`, `none`, or `new.<level>`, that level of `new_counts`), and `metric op
  value` holds, with `op` one of `<`, `<=`, `==`, `!=`, `>=`, `>` and `value` an
  integer.

The PRs of a target are the PR target, or a task's PRs that count (open or
merged). On a PR, a rule reads the evidence anchored to the PR's commits
(`prs.<pr:repo#number>.evidence`; the commits are in `.commits`): all its
`commit` anchors and its merge commit, so a run on an earlier commit and CI on
the base branch after the merge count. Evidence recorded on the task alone (an
agent's `agatha_record_evidence`) is not read, and a task without a PR that
counts fails with `missing` (decision 0103; spec question 0031, decision 0120).
CI evidence records the run's `workflow`; `agatha ingest ci` emits the runs it
finds oldest first, so the latest evidence is the latest run.

Evidence rules belong in `close` gates. In a `merge` gate the Action evaluates
them while the pull request's CI is still running: they fail with `missing`
(fail closed, a PR without evidence) and dispute their own later evaluation
(decision 0093).

Violations report anchors (file, symbol, line) at head. Every violation names
its rule version in `rule` and its `kind`. The scanner's are `{rule, kind,
reason: "reference", from, to, references, anchors}` (plus `from_layer` and
`to_layer` for `layers`): a `file` anchor with the 1-based `line` of the first
reference, then a `symbol` anchor per referenced symbol (decision 0080). Evidence rules, evaluated by core
(`agatha_core.rules`, decisions 0070 and 0103), give `{rule, kind, reason,
anchors}` with `reason` `missing`, `result`, `threshold` or `invalid_rule`, plus
the `evidence` at fault and what it `found`; their anchors are that evidence's
anchors, or the PR's for a PR without such evidence.

## Rules in force and evaluation

A defined rule is in force from its definition until a `rule.retired` names it;
a decision's rule while the decision is `signed` (not before, and not once a new
decision has superseded it), or `conflicted` between signatures only that
choose the same rule. The State lists every version in `rules` with `in_force`
(and `retired_by`). A gate that lists a decision follows its supersession
chain and enforces the rule of the decision in force at its end, under that
decision's version; the State shows what each gate enforces now in
`gates.<id>.enforces`, and `agatha_core.rules.rules_in_force(doc, gate)` gives
those versions with their rules (decision 0098).

To evaluate a gate on a target, the node:

1. takes `rules_in_force` from the projection;
2. runs `agatha-scan eval` with the structural rules (`must_not_depend`,
   `only_via`, `layers`) and their versions;
3. calls `agatha_core.rules.evaluate(doc, gate, target, scanned)`, which
   evaluates the evidence rules and adds the scanner's violations;
4. emits `gate.evaluated` with the result, the violations, `rule_versions`
   (the sorted versions in force it returns), `evidence` (the evidence the
   evidence rules read) and, for a `merge` gate, `base` (the merge base the head
   was compared with). `close` and `deploy` gates evaluate without a base, so
   every violation at the commit counts: a structural rule the code already
   breaks belongs only in merge gates until it is fixed (decision 0100).

A rule of an unknown kind fails the gate (`unknown_kind`), and one without the
fields of its kind, stored before they were checked on receipt, too
(`invalid_rule`): a rule nobody can evaluate blocks instead of passing
silently.

On the node (decisions 0084 to 0086, and 0091):

- `agatha gate eval --gate G (--pr N | --task T) [--repo R] [--path DIR]
  [--head REV] [--base REV] [--scanner BIN] [--setup CMD] [--bin-dir DIR]
  [--indexes DIR] [--dry-run] [--json]` does the four steps. It runs the
  scanner only when a structural rule is in force. Base and head are checked
  out in temporary detached worktrees of the checkout at `--path` (`git
  worktree add --detach`), and `--setup` runs in each before indexing, for
  example to install the locked dependencies. `--bin-dir` (relative to each
  checkout, e.g. `.venv/bin`) goes first on PATH while that checkout is
  indexed, so Python imports resolve with the checkout's own environment; a
  workspace's editable members resolve to the checkout's files only that way.
  The indexes go to a temporary `<dir>/<commit>`, or with `--indexes` to
  `DIR/<commit>`, where an index already there is used as is. Worktrees and
  temporary indexes are removed afterwards. Without a structural rule,
  `scanner_version` and `index_hash` are `none`. `--base` is refused for a
  `close` or `deploy` gate. The node emits as its `system` actor with
  `source: gate`, except on a strict gate whose `evaluators` do not include its
  key. Exit 0 when the gate passes, 1 when it fails.
- `agatha gate reverify (--evaluation E | --gate G (--pr N | --task T))
  [--base REV] ...` re-runs a stored evaluation: the scanner at its commit
  against its stored `base` (another `--base` is refused), the evidence rules
  on the State of its causal history, reading only its stored `evidence`. When
  it agrees (same result and violations), nothing is emitted. When the dispute
  inputs (`base`, `rule_versions`, `evidence`) differ, nothing is emitted and
  the command says which ones. Same inputs without agreement is a dispute: the
  re-evaluation is emitted. An evaluation recorded before `base` and `evidence`
  existed is re-run with `--base` and on its causal history, and its re-run
  records neither, so its inputs stay comparable (decision 0102).
- After emitting, both raise the dispute signals below.

### Close gates evaluated by the node (decision 0119)

A task is `done` only when every close gate not replaced has a `passed` result
for it, so close gates are evaluated without anyone asking (spec question 0026,
item 4). After every sync, `agatha serve` runs `serve.close_all`. For every team,
`gates.evaluate_close_gates` emits the evaluations core says are due
(`agatha_core.rules.close_evaluations_due`) and then raises the signals of open
disputes:

- **Gates.** Close gates not replaced whose results this node's key sets: no
  `evaluators` and not `strict`, or this key among the `evaluators`. A node that
  could only dispute them, or whose evaluations a strict gate refuses, evaluates
  nothing. Only gates whose rules in force are all evidence rules; a
  close gate with a structural rule is evaluated with `agatha gate eval --task`.
- **Tasks.** Every task not cancelled whose PRs that count are all merged,
  `done` and `deployed` included, so a gate configured later is evaluated for
  the tasks already done and those that pass stay done.
- **CI ingested.** A task waits while one of its PRs' commits (merge commit
  included) has a run that this node's last `ingest ci` saw still open (node
  table `node_ci_open`). After a merge, the next ingest cycle that finds the
  runs on the merge commit completed evaluates the gate.
- **Commit.** The merge commit of the task's PR whose `pr_merged` comes last in
  canonical order (`rules.close_commit`). There is no base and no scanner, so
  `scanner_version` and `index_hash` are `none`.
- **Only when inputs change.** An evaluation is not due when the target's latest
  result for the gate comes from an evaluation with the same dispute inputs and
  the same result and violations. New evidence, a new merge or another rule
  version in force makes it due again.

A re-run of a workflow keeps its run's `created_at`, so listing runs by creation
from the cursor does not find the re-run of an older run (decision 0120, spec
question 0042 item 5 b).

- **By commit.** Each `ingest ci` also lists, by `head_sha`, the runs of the
  commits core's `rules.close_rerun_commits` names: the commits of the `ci`
  evidence at fault in this node's failed close-gate results, on tasks not
  cancelled. A task that passed is never listed.
- **Rate limit.** The requests are conditional, and an unchanged listing is
  answered `304`, which does not count against an authorized client's primary
  rate limit. At most 50 commits per repository and cycle are listed, in turn
  when there are more.
- **Order.** Completed attempts found this way are emitted after the usual
  batch, ordered by `run_started_at`. Open ones join `node_ci_open`.
- **By hand.** `agatha ingest ci --since DATE` lists the runs created since
  `DATE`, ignoring the cursor.

Readings: spec question 0042, resolved.

## Gates

`gate.configured` binds rules to a point: `merge` (PR), `close` (task),
`deploy`. `rules` lists rule versions in the gate's causal history
(`reference_unknown` otherwise). `strict: true` only accepts evaluations from
trusted evaluator nodes (`evaluators`, key ids of node keys registered for a
node in the gate's causal history, `reference_unknown` otherwise). With
`replaces`, a gate in its causal history, the new gate replaces that one, which
counts at no point from then on: not for a task's `done`, not in the inbox, not
evaluated by `agatha gate eval` or the Action (decision 0098).

Which rule versions a gate may list: SPEC accepts any version in the gate's
causal history. The node drafts a gate (`agatha gate configure`, the web's
Settings) only with versions in force, or that may come into force: a proposed
decision, or an unsigned `rule.defined` or proposal with a rule of this node.
It refuses a version out of force for good: a retired rule, a rejected or
superseded decision, or a decision signed with an alternative without rule
(a new decision that supersedes it is another version). The Settings form
offers the rules in force only.

### Disputes (decisions 0072 and 0101)

Two evaluations of the same gate, target, commit, `base`, `rule_versions` and
`evidence`, whatever their scanner version and index hash, that do not agree
(another result, or other violations) are a `gate_disputed` conflict, and the
target's result for the gate is `disputed` while it is open. On a gate with
`evaluators`, only their evaluations set its results; on a strict gate only
they are accepted, and on a gate without `strict` a developer node's forged
evaluation is disputed once a trusted node re-evaluates the same inputs.

- **Resolution.** The first evaluation of the same gate and target signed by
  one of the gate's `evaluators` that has in its causal history two disputed
  evaluations that disagree, and with which every disputed evaluation not in
  its history agrees. The re-evaluation that finds the dispute does not
  resolve it; the next trusted evaluation, of the same inputs or of a new
  commit, does; only an evaluation that disagrees with it reopens it. A gate
  without `evaluators` keeps its disputes open.
- **Scope.** A dispute takes the scope the gate's rule versions share, else
  `team`.
- **Signal.** The node or CI that finds an open dispute that no signal names
  (`agatha_core.rules.unsignaled_disputes`) raises a `signal.raised` built by
  `agatha_core.rules.dispute_signal` (SPEC appendix A, "Conflicts"): severity
  2, the dispute's scope, `evaluations` = the dispute's `events`, anchors `pr`
  and `commit` for a PR target or `task` for a task target, and a reason. The
  conflict lists the signals that name one of its evaluations in `signals`;
  once all the disputes a signal names are resolved, it leaves the inbox.

### Configuring rules and gates

Person drafts, signed with a passkey (decisions 0087 and 0098):
`agatha rule define --rule JSON [--scope S]`, `agatha rule retire VERSION`,
`agatha gate configure --point P [--rule VERSION...] [--strict] [--evaluator KEY...]
[--replaces GATE]` (`--rule` may be left out only with `--replaces`, to retire a
gate),
and `agatha key register --node --for-node NODE --public-key B64URL` for an
evaluator node's key (the CI's). The CI's key is made with `agatha init
--node n_ci`, kept as a secret, and loaded with `agatha init --key-file -`.

## GitHub Action (`integrations/github-action`)

On pull_request: checkout base and head, run `agatha-scan index` for both (with
cache), fetch rules from the team log, run `eval`, sign `gate.evaluated` with the
CI node key (from a repository secret), push to the log, and set the check status.
A failed gate fails the check.

A composite action (decision 0092; `integrations/github-action/README.md`):

- **Without secrets.** Without the CI node key or the log's deploy key (a
  fork's pull request gets none), it prints a notice and passes.
- **Node.** It makes a temporary node home with the key (`agatha init --key-file
  -`) and joins the log over SSH with the deploy key.
- **Evaluation.** It evaluates every `merge` gate, or those given, with `agatha
  gate eval --json`. The commit is the pull request's head, and the base is
  its merge base with the base branch. It skips a strict gate that does not
  list its key, and a replaced gate.
- **Push.** It pushes the evaluations with `agatha sync`.
- **Report.** The job fails when a gate fails, cannot be evaluated or cannot be
  pushed. Each violation becomes an error annotation on its file and line, and
  the job summary lists them all.
- **Caches.** `agatha-scan` and the indexers are cached by their sources and
  lock, and the indexes by commit and environment (`--indexes`).
- **Secrets.** No process it starts gets them in its environment. The deploy
  key is on disk only while the log is pulled or pushed.

agathaOS runs it from the base commit's checkout, with `--setup "uv sync
--locked --no-dev --all-packages"` and `--bin-dir .venv/bin`
(`.github/workflows/agatha-gate.yml`, `docs/dogfood/gates.md`). A merge gate
evaluates the pull request's head, and its evaluations record the merge base
in `base` (decision 0100).

## SARIF ingestion

Any SARIF 2.1.0 file (SonarQube has no SARIF export; CodeQL, Semgrep, linters do)
becomes one `evidence.recorded` with `kind: analysis`, `refs` to the CI run, and
summary metrics in `data` (SPEC section 6, "Analysis evidence"; decision 0071):

```json
{"kind": "analysis", "result": "completed", "source": "semgrep",
 "analyzer": {"name": "Semgrep OSS", "version": "1.182.1"},
 "counts": {"error": 1, "warning": 1, "note": 2, "none": 0}, "new": 2,
 "new_counts": {"error": 1, "warning": 0, "note": 1, "none": 0},
 "top_rules": [{"id": "fixture.md5", "results": 2}, {"id": "fixture.eval", "results": 1}],
 "repo": "github.com/org/api", "ref": "<sha>/sha256:<hex of the raw SARIF file>",
 "refs": [{"kind": "ci", "provider": "github-actions", "run": 9100},
          {"kind": "commit", "repo": "github.com/org/api", "sha": "<sha>"},
          {"kind": "file", "repo": "github.com/org/api", "path": "app/handlers.py",
           "commit": "<sha>", "line": 16}]}
```

`agatha-scan sarif` writes everything but `ref`, the `ci` anchor and `task`, as
compact JSON with sorted keys (decision 0081):

- `source`: the first word of `tool.driver.name`, lowercased (`Semgrep OSS` is
  `semgrep`), or `--source`. One analyzer per file; its runs are added up.
- `counts` has exactly the four SARIF levels, over the results that are neither
  suppressed nor `baselineState: absent`. A result's level is its `level`, else
  `none` for a `kind` other than `fail`, else its rule's
  `defaultConfiguration.level`, else `warning` (Semgrep sets only the rule's).
- `new` (decision 0082): 0 without results; else the results whose
  `baselineState` is `new`; else, with `--baseline` (the same analyzer on the
  base commit), the results with no match there by rule, path, fingerprints and
  snippet; else absent, and a `threshold` on `new` reports `missing`.
  `new_counts` has the new results by level, with `new` (decision 0104).
- `top_rules`: up to 10 rule ids by number of results; `refs`: the commit anchor
  and up to 20 `file` anchors with `line`, new results first, then by level.
- A run without `results`, or whose invocation failed, gives `result: failed`
  and no metrics.

`agatha ingest sarif --file F --repo R --commit SHA [--run ID] [--task T]
[--baseline FILE] [--source NAME]` runs the scanner and emits the evidence as
this node's `system` actor (`source: sarif`), with `ref`, the `ci` anchor of
`--run` and `task`. The same file for the same commit is never emitted twice.
Raw SARIF goes to separable content (`kind: analysis.sarif`, the file's bytes
gzipped, SPEC section 3), never into the event. It is encrypted with a key of
the task's initiative; without `--task`, of the initiative of the tasks of the
PRs that count and contain the commit (`prs.<key>.commits`), when they share
one, else of the team. When the gzipped file does not fit in the 32 KiB
plaintext, the node stores a trimmed SARIF: per run, the results, the rules
they use without help texts (`help`, `fullDescription`), the outcome of the
invocations, the base URIs and the artifacts' locations, which give the
scanner the same payload; the `ref` still names the raw file (decision 0105).
When it cannot be recorded (no encryption key, over the limit even trimmed)
the evidence is still emitted and the command says why (decision 0083). The
projection shows `repo`, `source`, `counts`, `new` and `new_counts` on the
evidence document with its `anchors`.

## Tests

- Fixture repos (Python and TypeScript) with known violations and known clean states.
- Determinism test: two runs, identical output bytes.
- Re-evaluation from another node reproduces the CI result.
