# 0102. Evaluations on the node, the Action and the web; scanner environment

- Status: Accepted
- Date: 2026-10-25
- Source: the maintainer's answers of 2026-10-24 to spec questions 0021 (items
  2a and 3), 0022 (items 2, 3, 6 and 7), 0025 (item 4) and 0026 (item 2);
  decisions 0100 and 0101; Agatha session on task "Spec answers 2: gate
  evaluations and disputes"
  (`sha256:af7f8f7c6f2072d16478731e2fcfa1d4d47c624b450776b28701037a6cf2f6ef`)

## Context

Decisions 0100 and 0101 change what an evaluation records and how disputes
compare. The node writes evaluations (`agatha gate eval`, `agatha gate
reverify`), the Action runs `gate eval` on each pull request, and the web shows
a decision's evaluations. Some answers only ask for documentation.

## Decision

- **`gate eval`** records `base` when given and the `evidence` core's rules
  read. It refuses `--base` for a `close` or `deploy` gate. Before emitting, it
  warns when the evaluation does not agree with a valid one of the same inputs.
- **`gate reverify`** compares the head with the stored `base` (a different
  `--base` is refused) and reads only the stored `evidence`. A re-run that does
  not agree with the stored evaluation, on the same inputs, is a dispute and is
  emitted; one with other inputs (`base`, `rule_versions`, `evidence`) is not.
  An evaluation recorded before `base` and `evidence` existed is re-run as
  before, and its re-run records neither field.
- **The Action** already passes the merge base to `gate eval --base`, so its
  evaluations record it. It installs the locked dependencies before indexing
  with `setup` (`uv sync --locked ...` on agathaOS): that is the default to use
  for a repository whose rules name `external:<package>` (0021.3, 0022.6).
- **The scanner's environment** is not recorded (0021.2a). The Action's is
  the reference: Node 24.22.0 (its `node-version` input), and on agathaOS
  Python 3.12 (`.python-version`, through `uv sync`) with the locked
  dependencies installed. A node in another environment may compute another
  index hash, which no longer disputes anything (decision 0101).
- **Decision view** (0025.4): a gate's latest evaluations are those whose
  `rule_versions` include the decision's version, the ones that enforced its
  rule; it shows an evaluation's base.
- **Documentation only:** overlapping patterns (0022.2) stay as decision 0080
  says; `symbol:` on files read by the fallback (0022.7) as decision 0078 says;
  both are now cited in spec 05.

## Alternatives considered

- **Record the environment in the evaluation** (0021, items 2b and 2c). It
  would explain a different index hash, which is no longer a dispute input.
- **Accept `--base` on close gates and record it.** Their commit has no
  natural base, and a base would hide violations the shipped code holds.

## Consequences

- A re-run needs fewer flags and cannot be made against another base by
  mistake.
- Recent evaluations on a decision page no longer mix in evaluations made
  before its rule was signed.
