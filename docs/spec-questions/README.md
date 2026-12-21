# Spec questions (frozen)

Ambiguities found while implementing `spec/SPEC.md`, from phase 1 to phase 6
(0001 to 0046). Each file states the ambiguity, proposed SPEC wording and
proposed vectors. Until a person decides, code implements the most
conservative reading behind a test that pins it.

**Frozen since 2026-10-27 (phase 6 T10).** No new file is added here. A new
question goes to Agatha only: `agatha_propose_decision` with alternatives, a
recommendation, the question as `rationale`, and anchors to `spec/SPEC.md` and
the files it concerns. A person answers it by signing one alternative in the
inbox.

Every question that was still open here is an Agatha decision, named in the
file's Status line and anchored to the file, so
`agatha_decisions_for docs/spec-questions/<file>` finds it. A question file
changes only when the PR that applies a signed decision sets its Status to
Resolved, with the decision and the alternative signed. That PR changes the
spec, with vectors, as before.
