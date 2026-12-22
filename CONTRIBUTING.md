# Contributing

## Contributor License Agreement

Every commit author signs `CLA.md` once before a pull request can be merged. The
`cla` check on each pull request lists who still has to sign. To sign, post a
comment on the pull request whose entire text is:

```
I have read CLA.md and I agree to its terms.
```

Commits must be authored with an email linked to your GitHub account, so the
check can match them to your signature. Signatures are stored on the
`cla-signatures` branch.

## How work is done

- Work follows the phases in `docs/PHASES.md`; read the
  invariants in `docs/ARCHITECTURE.md` first: every change keeps them.
- `spec/` changes only with a maintainer's approval, together with its catalog
  and regenerated vectors.
- Open questions about the spec and architecture decisions are recorded, with
  their rationale, as decisions in agathaOS's own Agatha team, where the
  maintainers sign them; `docs/spec-questions/` is frozen. Without access to
  the team, open an issue and a maintainer proposes it there.
- One capability per pull request, with tests. Run the checks in the
  README's "Contributing" section (Python, web and scanner) before opening it.
- A change is done when its tests, lint and types pass, and the docs describe
  the new behavior.
- Implementation choices that ride with a pull request get a record in
  `docs/decisions/`: one new `NNNN-title.md` with the next free number.
  `docs/DECISIONS.md` indexes only 0001-0025, so do not add a row to it
  (parallel pull requests would conflict).
- Code, identifiers, commit messages and docs are in English.

## Licenses

Each directory's license is listed in `LICENSES.md`.
