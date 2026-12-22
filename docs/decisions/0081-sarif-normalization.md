# 0081. `agatha-scan sarif`: which results count and what the payload holds

- Status: Accepted
- Date: 2026-10-24
- Source: Agatha session on task "SARIF: normalize and ingest analysis evidence;
  threshold" (`sha256:c0ffd78d4891152ce21610c70aa4a51758a456ee1c5a9036617cc2e8624a4859`),
  phase 5 plan approved by the maintainer on 2026-10-24; for review in its PR

## Context

Spec 05 says that `agatha-scan sarif --in FILE --repo R --commit SHA`
"normalizes SARIF into evidence payloads". Decision 0071 fixed what the evidence
carries: `source`, `counts` by SARIF level and `new`. The normalizer still had to
decide which results count, how a level is found, what `source` is, and what
else goes into the payload.

Facts checked on 2026-10-24:

- **SARIF 2.1.0** (OASIS errata 01 schema and prose):
  - `version` is `"2.1.0"`;
  - `result.level` is one of `none`, `note`, `warning`, `error`;
  - when a result has no `level`, a `kind` other than `fail` makes it `none`;
    otherwise the rule's `defaultConfiguration.level` applies, and else
    `warning` (section 3.27.10);
  - `results` null or absent means the tool did not run (3.14.23);
  - a suppression with status `accepted`, or without a status, suppresses its
    result (3.27.23, 3.35.3);
  - `baselineState: absent` marks a result found only in the baseline run
    (3.27.24).
- **Semgrep 1.182.1** (recorded in `scanner/tests/fixtures/sarif`):
  - the driver is `Semgrep OSS`;
  - results have no `level`: it comes from the rule's `defaultConfiguration`;
  - rule ids carry the `--config` path as a prefix;
  - results carry code snippets.
- **CodeQL** keeps its rules in `tool.extensions` and points at them with
  `rule.toolComponent`.

## Decision

- **Input.**
  - A JSON object (a UTF-8 BOM is accepted), `version` `"2.1.0"` and at least
    one run, each with a non-empty `tool.driver.name`.
  - The fields the normalizer reads are type-checked, and the enums (`level`,
    `kind`, `baselineState`, suppression `status`) are checked against SARIF's
    values. An error names the JSON path; nothing is written to stdout.
  - Runs of one driver are added up. Runs of different drivers are an error
    ("one analyzer per file").
  - `--repo` has the form of SPEC section 7, and `--commit` is a full commit id
    (40 or 64 hex digits, lowercased).
- **`source`.**
  - The first word of `tool.driver.name`, lowercased: `Semgrep OSS` gives
    `semgrep`, `CodeQL` gives `codeql`.
  - `--source NAME` replaces it.
  - `analyzer` records `{name, version}` as written by the tool
    (`semanticVersion`, else `version`).
- **Counted results.** A result counts unless it is suppressed or marked
  `baselineState: absent`.
- **Level of a result.**
  - The result's own `level`, else `none` when its `kind` is not `fail`.
  - Else the `defaultConfiguration.level` of its rule. The rule is found
    through `rule.toolComponent` (an extension, by index or name), then
    `rule.index` or `ruleIndex`, then `rule.id` or `ruleId`.
  - Else `warning`.
  - `ruleConfigurationOverrides` are not applied.
- **A run that did not complete.**
  - This covers `results` null or absent, and any invocation with
    `executionSuccessful: false`.
  - The payload then has `result: "failed"` and no `counts`, `new`, `top_rules`
    or file anchors, so a `threshold` on it reports `missing` and the gate
    fails.
  - Otherwise `result` is `completed`.
- **`top_rules`.** Up to 10 `{id, results}` entries, sorted by number of
  results (most first), then by id.
- **Anchors.**
  - Each counted result with a location in the repository gives a `file`
    anchor (`repo`, `path`, `commit`) at its first location. The anchor adds
    `line` (`region.startLine`) when there is one; SPEC section 7 lists the
    required fields only, and models accept extra ones.
  - Duplicates by `(path, line)` are dropped.
  - Order: new results first, then by level (error first), path and line.
  - At most 20 anchors; the scanner notes how many locations it left out.
  - `refs` is the commit anchor followed by these file anchors, so the
    projection lists them all as the evidence's `anchors`.
- **Paths.**
  - A relative URI is relative to the repository root, after the relative
    `originalUriBaseIds` it names.
  - An absolute `file:` URI must be under an absolute base URI of the run.
  - A path is kept after percent-decoding and removing a leading `./`, unless
    it is empty, has an empty, `.` or `..` segment, or contains a backslash.
- **Output.** Compact JSON with sorted keys and a final newline, written by our
  own serializer (independent of serde_json's map order). Same inputs give the
  same bytes. Notes go to stderr.

## Alternatives considered

- **`source` as the driver name verbatim** (`Semgrep OSS`), or as a slug of
  the whole name (`semgrep-oss`). Rules would break silently when an analyzer
  renames its engine, and spec 05's examples already say `semgrep`. The cost
  of the first-word rule: `Snyk Code` and `Snyk Open Source` are both `snyk`.
  `--source` covers that case.
- **Counting suppressed and `absent` results.** That would count results that
  are not in the code, or that the team has accepted.
- **A failed run as `completed` with zero counts.** It would pass
  `error <= 0` on an analysis that never ran.
- **One evidence per run** in multi-tool files. This was left out until an
  analyzer needs it; spec 05 says one SARIF file is one evidence.
- **`rule` and `level` on anchors.** They are informative, but they break the
  anchor's meaning (a location) and its deduplication. `top_rules` carries the
  rule ids instead.
- **Normalizing in Python, in the node.** That would give two normalizers. The
  node runs the binary instead (decision 0083).

## Consequences

- Rules name analyzers by this `source`: `{"kind": "threshold", "source":
  "semgrep", ...}` matches Semgrep's SARIF as it is written today.
- Semgrep rule ids depend on the `--config` path, so `top_rules` differs
  between machines unless CI passes the same relative path (the fixture's
  `make.sh` does).
- A SARIF file that breaks a type or an enum the normalizer reads is refused as
  a whole. The person sees the JSON path of the first problem.
- The golden payload `scanner/tests/golden/sarif-semgrep.json` ties the node's
  tests to the binary's exact output.
