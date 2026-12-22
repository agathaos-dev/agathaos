# 0100. What a gate evaluation records: base, evidence, rule versions, violations

- Status: Accepted
- Date: 2026-10-25
- Source: Agatha decision
  `sha256:51739b28c142df7262d0b5520b9ae59bfd8cc69fb0e7b552bdcba6fd23d3e7e5`,
  alternative 0, signed by the maintainer (spec question 0024, items 1, 2 and 5);
  the answers of 2026-10-24 to spec questions 0019 (items 4 and 5), 0022
  (items 1 and 3), 0024 (item 3) and 0026 (item 2); Agatha session on task
  "Spec answers 2: gate evaluations and disputes"
  (`sha256:af7f8f7c6f2072d16478731e2fcfa1d4d47c624b450776b28701037a6cf2f6ef`)

## Context

A `gate.evaluated` recorded `commit`, `scanner_version`, `index_hash` and
`rule_versions`, the dispute inputs. Two things it did not record changed its
result: the base a merge gate compared the head with, and the evidence its
evidence rules read. So two honest evaluations could be disputed (before and
after a CI run; before and after the PR's base moved), and a re-run could not
know what to compare with. `rule_versions` had no settled form (vectors used
`{}` and `[]`), and a violation did not have to name its rule.

## Decision

- **`base`** (optional): the commit the head was compared with. A `merge` gate
  evaluates the PR's head, and `base` is the merge base. `close` and `deploy`
  gates are evaluated without a base, so every violation at the commit counts;
  `agatha gate eval` refuses `--base` for them. A structural rule that the code
  already breaks therefore belongs only in merge gates until it is fixed.
- **`evidence`** (optional): the sorted ids of the evidence the evaluation's
  evidence rules read: for each rule, the latest evidence of its kind or
  source, when there is one. Each must be in the evaluation's causal history
  (`reference_unknown`). It is defined as "the ids the rules read", so that
  spec answers 3 can change which evidence a rule reads without changing the
  field. `agatha_core.rules.evaluate` returns it and the node writes it, empty
  when no rule read any.
- **A re-run** (`agatha gate reverify`) compares the head with the stored
  `base` and reads only the stored `evidence` (`evaluate(..., evidence=...)`).
- **`scanner_version` and `index_hash`** are `none` when no structural rule is
  in force and no scanner ran (decision 0085, now in SPEC).
- **`rule_versions`** is the sorted list of the versions enforced, event ids
  without repeats; anything else is invalid on receipt (`data_invalid`).
- **Violations**: each is an object whose `rule` names a version (an event id);
  appendix A lists the scanner's other fields.
- **Compatibility.** Both fields are optional. In the dispute inputs an absent
  `base` or `evidence` is a value of its own, equal only to another absent one:
  an evaluation recorded before this PR is compared only with evaluations that
  lack the field too, as before, and never with a new one that lists `[]`. A
  re-run of such an evaluation reads its causal history, uses the `--base` it is
  given, and records neither field, so its inputs are the stored ones.
  agathaOS's log (720 events; five evaluations of the merge gate, all by
  `k_ci`, two of them on PR #39) projects with no invalid event, no dispute and
  the same results.

## Alternatives considered

- **Core re-evaluates each evaluation on its causal history** (alternative 1
  of decision 51739b28). No format change, but one projection per evaluation.
- **An absent `evidence` equals `[]`.** An old evaluation of a gate with
  evidence rules read evidence it did not list; comparing it with a new one
  that read none would open false disputes.
- **`base_index_hash` besides `base`** (spec question 0022, item 1). The index
  hash is no longer a dispute input (decision 0101), so it would only describe.

## Consequences

- An evaluation before CI evidence and one after it are no longer disputed.
- A re-run reproduces an evaluation without being told its base.
- Old evaluations keep projecting as they did; the node writes the new form.
- Open, for spec answers 3: which evidence a rule reads (per workflow, per PR)
  and `line` on anchors.
