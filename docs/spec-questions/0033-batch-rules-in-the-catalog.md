# 0033. Batch signatures: their rules in the catalog

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:e2c991591a2ad752a51c72f9f0bf47ff9b099104e1460d21a5664b0ecfb224f9`,
  alternative 1 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 6, batch signatures (decision 0106)
- Pinned by: `core/tests/test_validate.py::test_batch_never_signs_access_control`,
  `core/tests/test_validate.py::test_malformed_batch_is_an_invalid_envelope`,
  `spec/vectors/webauthn_batch.json`

SPEC section 3 ("Batch signatures") gives the bounds of `batch` (2 to 32 ids)
and the types a batch never signs (`team.created`, `person.added`, `key.*`,
`role.*`). The catalog lists only the scheme, in `actor_kinds.person.schemes`.
An implementation in another language reads the rest from the prose.

## Ambiguity and the reading implemented

The catalog is the machine-readable part of the format: allowed actor kinds,
roles and fields of every type. Whether a type may be batch-signed is a
property of the type, and the bounds are numbers a generated validator would
want.

- Implemented: the rule lives in SPEC prose and in code
  (`ids.BATCH_MIN`, `ids.BATCH_MAX`, `validate.batch_excluded`; the reference's
  `BATCH_MIN`, `BATCH_MAX`, `batch_excluded`). A new `key.*` or `role.*` type is
  excluded by its prefix; a new access-control type with another prefix would
  need a SPEC and code change.
- Options: (a) as implemented; (b) a catalog field per type, `"batch": false`
  on the excluded types (absent means allowed); (c) a top-level catalog object
  `"batch": {"min": 2, "max": 32, "excluded": ["team.created", "person.added",
  "key.*", "role.*"]}`.

## Proposed SPEC wording

- Option (b), section 3: "A batch never signs a type whose catalog entry has
  `batch` false." Section 6: "`batch` (optional, boolean): false when a batch
  signature never signs the type."

## Proposed vectors

None new: `webauthn_batch.json` already has one case per excluded type; the
catalog test would check the field on each of them.
