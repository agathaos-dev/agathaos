# 0105. Raw SARIF that does not fit, plaintext kinds, and the commits of a PR

- Status: Accepted
- Date: 2026-10-25
- Source: the maintainer's answers of 2026-10-24 to spec question 0023 (items 1,
  2, 3, 5 and 6); Agatha session on task "Spec answers 3: evidence rules and
  SARIF"
  (`sha256:f72fdfc12c964f421fa40176b1b678f9b33c0a1cf90dd82a9ea681924811d746`)

## Context

`agatha ingest sarif` seals the raw SARIF, gzipped, in separable content
(decision 0083), whose plaintext is capped at 32 KiB (SPEC section 3). A
registry ruleset makes Semgrep write hundreds of rules with their help texts,
so real logs often do not fit, and then no content was recorded. SPEC named
neither the plaintext kind `analysis.sarif` nor the `ref` of analysis evidence,
and said `new` was relative to "the analyzer's baseline", which Semgrep does
not write. Without `--task`, the raw SARIF went to the team scope, because the
State did not link a commit to its PRs' tasks.

## Decision

- **A trimmed SARIF when the raw one does not fit** (option (c), a node
  convention). `ingest.trim_sarif` keeps, per run, the results as they are, the
  rules they use without help texts (`help`, `fullDescription`), renumbered in
  `ruleIndex` and `rule.index`, the outcome of each invocation
  (`executionSuccessful`), `originalUriBaseIds` and the locations of
  `artifacts`: what `agatha-scan sarif` reads, so the trimmed log gives the same
  payload (tested with the real scanner in CI). The note says "trimmed SARIF
  (the raw one does not fit) recorded". When even the trimmed log does not fit,
  no content is recorded, as before. The evidence's `ref` still names the raw
  file's hash, so a reader tells a trimmed log by its hash.
- **Plaintext kinds** (SPEC section 3): `session.summary` with `text`;
  `analysis.sarif` with `media_type` `application/sarif+json`, `encoding`
  `gzip+base64url` and `data`.
- **The `ref` of analysis evidence** (appendix A): `<commit>/sha256:<hex>`, the
  analyzed commit and the SHA-256 of the analyzed file as read.
- **`new`** (SPEC section 6) is relative to a baseline: the analyzer's own
  (`baselineState`), or a log of the same analyzer on the baseline commit.
- **`prs.<key>.commits`**: the PR's commits, its `commit` anchors and merge
  commit, as `{repo, sha}` sorted, the same pairs the projection matches
  evidence and tasks with. Without `--task`, `agatha ingest sarif` seals the
  raw SARIF in the initiative of the tasks of the PRs that count and contain
  the analyzed commit, when they share one; otherwise in the team scope.

## Alternatives considered

- **(a) A larger limit for some kinds, (b) content in parts.** Both change SPEC
  section 3 and the content vectors, for a log nobody reads in full.
- **A `trimmed` field in the plaintext.** A SPEC change for what the `ref`
  already tells.
- **`commits` as a list of SHAs of the PR's repository.** Shorter, but the
  projection also honors commit anchors of another repository in a PR's
  deliveries; the list would not say what the projection matches.

## Consequences

- Most Semgrep logs of a registry ruleset now keep their results in separable
  content, without the rules' documentation.
- `prs.<key>` documents grow by one entry per commit (agathaOS: 42 PRs).
- CI's scanner job runs `node/tests/test_sarif.py` with the real binary, so the
  golden payload and the trimmed log's payload are checked there.
