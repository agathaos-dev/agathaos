# 0087. Rules, gates and the CI node's key: person drafts, a key kept as a secret, read endpoints

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "Gates in the node: gate eval, reverify, rule
  define, gate configure"
  (`sha256:f672f0eb64914e79a3f870ece0d27fcb7973f5144783249bda47d56b7f9ad424`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

`rule.defined` and `gate.configured` are person events that need `admin`, and
`key.registered` is a person event. The node may only draft them, for a
passkey to sign (invariants 4 and 5). Before the phase 5 demonstration (task 7),
the maintainer registers the key of a CI node and configures the `merge` gate with it as
an evaluator. The CI node's private key lives in a repository secret. A node
key is registered "only by its own person, never by an admin" (SPEC section
9), so the CI node acts for the person who registers it. Task 6 (web) shows gates
and their results and needs to read them.

## Decision

- **`agatha rule define --rule JSON [--scope team|INITIATIVE]`.** The node
  drafts `rule.defined`. The rule must be a JSON object whose `kind` is one of
  `must_not_depend`, `only_via`, `layers`, `requires_evidence` or `threshold`.
  Each kind's other fields are checked where it is evaluated (`invalid_rule`,
  decision 0070). The person must be an admin of the scope.
- **`agatha gate configure --point P --rule VERSION... [--strict]
  [--evaluator KEY...]`.** The node drafts `gate.configured` and resolves
  each version by id or prefix. A version can be:
  - a `rule.defined`, or a decision with `rule`;
  - an unsigned `rule.defined` draft, or an unsigned decision draft with
    `rule`.

  Each evaluator must be a registered node key, or one in a waiting
  `key.registered` draft. A strict gate needs at least one evaluator. The
  person must be a team admin. Each `gate.configured` is a new gate, and the
  command says when gates of the same point already count (spec question
  0018, item 4).
- **`agatha key register --node --for-node NODE --public-key B64URL`.** The
  node drafts the `key.registered` of another node: `key` is `k_<name>`,
  `key_class` is `node`, `person` is this node's person and `node` is NODE. The
  public key must be 32 raw bytes. It cannot name this node itself. When the
  key is already registered, the node drafts nothing.
- **The CI node's key.** It is made once on a trusted machine with `agatha
  init --node n_ci --home DIR`. The command prints the public key for
  `--for-node n_ci --public-key`. Task 7 stores the single base64url line of
  `DIR/keys/n_ci.ed25519` as a repository secret. In CI, the node is
  recreated with `agatha init --node n_ci --key-file -`, reading the secret on
  stdin; the key file gets mode 0600. The private key never enters the log,
  an event or a draft. DIR can be deleted once the secret is stored.
- **Read endpoints for the web**, from core's State and the store only:
  - `GET /api/t/{team}/gates` returns `{at, gates}`. Each gate has `point`,
    `strict`, `evaluators`, `rules`, `results` and `disputes`:
    - `rules`: `[{version, rule, scope, origin, in_force}]` in the gate's
      order;
    - `results`: target key -> `{result, evaluation}`;
    - `disputes`: its `gate_disputed` conflicts, open or resolved.
  - `GET /api/t/{team}/gates/{gate}` adds `gate`, `evaluations` and `rejected`
    to the same document:
    - `evaluations`: the valid ones in canonical order, each `{id, actor, key,
      trusted, target, ms, data}`;
    - `rejected`: the evaluations invalid by authority, each `{id, key,
      reason, target}`.

    An unknown gate is 404.

## Alternatives considered

- **A dedicated `agatha keygen` that prints the private key.** A private key
  on stdout ends up in terminal scrollback and logs. `init` writes it to a
  0600 file, as every node key, and `--key-file -` reads it back.
- **Registering the CI key under a separate "CI" person.** The person would
  need a passkey of its own to register the key (SPEC section 9). A machine
  has no presence.
- **Accepting any `kind` in `rule define`.** A typo would make a rule whose
  every evaluation fails with `invalid_rule`. The catalog has no rule kinds
  yet (spec question 0018, item 5), so the node checks the kinds it knows.

## Consequences

- Before task 7, the maintainer signs three drafts made with these commands: the CI key, the
  rule, and the strict `merge` gate with `--evaluator k_ci`.
- The web (task 6) can list gates, rules, results, evaluations and disputes
  without computing state.
