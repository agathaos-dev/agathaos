# SARIF fixtures

Recorded analyzer output for `agatha-scan sarif` (scanner tests) and
`agatha ingest sarif` (node tests). No test runs an analyzer.

## `semgrep/`: Semgrep 1.182.1

A tiny Python repository in two commits and three local rules, one per SARIF
level. `make.sh` commits `base/` and then `head/` over it in a temporary git
repository, with fixed author and dates, so the commits are the same on every
machine:

| Commit | Id | Results |
| --- | --- | --- |
| base | `b572c448204da6472e9fab047291401de4944ea5` | `fixture.shell-true` line 8, `fixture.md5` line 12 |
| head | `cc288e909ef19673e9945a2b56233a4ff353cd42` | the same two, `fixture.eval` line 16, `fixture.md5` line 20 |

| File | Command (in the temporary checkout) |
| --- | --- |
| `base.sarif` | `semgrep scan --config ../rules.yml --metrics=off --disable-version-check --sarif-output=base.sarif .` at base |
| `head.sarif` | the same at head |
| `head-baseline-commit.sarif` | the same at head, plus `--baseline-commit main~1` |

Produced on 2026-10-24 with Semgrep 1.182.1 from PyPI (wheel
`semgrep-1.182.1-...-macosx_11_0_arm64.whl`, uploaded 2026-10-22), Python
3.12, macOS 26. Two runs of `make.sh` gave identical bytes. The files are
Semgrep's output, unedited. To regenerate:

```bash
uv venv semgrep-venv && uv pip install --python semgrep-venv/bin/python semgrep==1.182.1
SEMGREP=$PWD/semgrep-venv/bin/semgrep scanner/tests/fixtures/sarif/semgrep/make.sh
```

What the recording shows about Semgrep 1.182.1's SARIF (and the tests pin):

- `tool.driver.name` is `Semgrep OSS`, `semanticVersion` the version.
- Results have no `level`: it is the rule's `defaultConfiguration.level`
  (`ERROR` is `error`, `WARNING` is `warning`, `INFO` is `note`).
- No `baselineState`, even with `--baseline-commit`: Semgrep then leaves the
  base commit's results out instead of marking the new ones.
- `fingerprints` are `{"matchBasedId/v1": "requires login"}` for every result
  without a Semgrep login, so they tell no results apart.
- Rule ids carry the directories of the `--config` path as a dotted prefix:
  `--config /abs/dir/rules.yml` gives `abs.dir.fixture.eval`. `make.sh` passes
  `../rules.yml` so the ids are `fixture.*`.
- Results carry a `snippet` of the matched source: raw SARIF holds code.

`../../golden/sarif-semgrep.json` is `agatha-scan sarif --in head.sarif
--baseline base.sarif --repo github.com/acme/api --commit cc288e9...`; a
scanner test checks that the binary still writes exactly these bytes, and the
node tests use it as the scanner's output.
