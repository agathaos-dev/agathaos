# 0138. A pilot's baseline in one command

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha task "agatha baseline: one command for a pilot's baseline,
  rules proposed as decisions" (`sha256:fcc13c69…`), session `sha256:e84c3aea…`.

## Context

- **A pilot starts from a repository with history and no Agatha.** One command
  (decision 0134) imports its PRs and CI from a date, another (decision 0136)
  summarizes its dependencies, and `report changes` (decision 0125) reports a
  period. Each was a separate command.
- **Rules come next.** A pilot's architecture rules (`layers`,
  `must_not_depend`) must be decisions a person signs. The summary shows
  facts, not intents: an agent reads it, keeps what states an intent, and
  proposes. Agents never decide (docs/ARCHITECTURE.md, invariant 5).

## Decision

- **`agatha baseline --repo PATH --since DATE --out DIR`** runs, in order:
  1. `repo link`, kept when the repository is already linked to the team;
  2. `ingest git --since` and `ingest ci --since` for that repository only
     (`--no-forge`: local git only, no CI);
  3. `baseline graph` (written to `.agatha/baseline/` as before, so
     `agatha_repo_summary` reads it);
  4. `report changes` from the day of `--since` to `--to` (default today),
     for that repository.

  It writes `baseline.md`, `baseline.pdf` and `baseline.json` to `DIR` and
  prints the next step. `agatha baseline graph` stays as it was.
- **Days are UTC by default** (`--utc-offset`), like `--since`.
- **A repository linked to another team is refused** (exit 2): the link is
  not overwritten.
- **Candidate rules** come from the summary alone (`baseline.candidate_rules`):
  - one `layers` rule over the candidate layers, top first, when there are two
    or more layers and no module cycle. The modules of one layer never
    reference each other, so each is its own entry of `order`, by name;
  - one `must_not_depend` rule the other way of each of the heaviest module
    dependencies, unless a reference goes back.

  A module's glob is `m/**`, or `m/*` (`*` at the root) for the files directly
  in a shared directory. Each candidate has a subject, the rule, the facts
  behind it and its modules as `files`.
- **The agent step is an MCP prompt**, `propose_baseline_rules` (in Claude
  Code, `/mcp__agatha__propose_baseline_rules`). It asks the agent to read
  `agatha_repo_summary`, which now also returns `candidate_rules`. The agent
  keeps the rules that state an intent and proposes each with
  `agatha_propose_decision`: alternatives "Enforce it" (with the rule) and
  "Do not enforce it", a rationale and the files. A person signs in the
  inbox; nothing is enforced until a gate lists a signed rule.

## Alternatives considered

- **`agatha baseline --propose`, emitting the candidates itself.** The node
  would emit `decision.proposed` as a system with no judgement. The brief asks
  for an agent step, and an agent can drop accidents (a `tests` module in the
  layers) and explain the intent.
- **A new MCP tool that proposes all candidates.** Same problem, and one more
  write tool mapped to `decision.proposed`.
- **A layer of several modules as one glob.** Path globs have no alternation
  (`{a,b}`), so a layer of two modules cannot be one entry of `order`.
- **Rendering the PDF from the Markdown.** The change report's PDF already
  lays out long fields across pages. `report.Pdf` now holds those helpers, and
  the baseline uses them.

## Consequences

- **A pilot's baseline is one command,** then one prompt in an agent session.
  Recorded on agathaOS and on the Python fixture in
  an internal document.
- **Candidates are facts, not advice.** On agathaOS the first one puts `tests`
  above `node`. The prompt asks the agent to drop such accidents.
- **The baseline does not configure a gate.** A signed rule is enforced once a
  person lists it in a gate (`agatha gate configure`).
