# 0010. Inbox actions from the web: what "handle", "ask" and the short-id check mean there

- Status: Open in Agatha. Proposed to the maintainer on 2026-10-27 (phase 6) as
  decision `sha256:5d7efb7fd84d34a49966283eb6352c46a7d48689f539678ec6afbc7e94748a8e`,
  alternative 0 recommended. The answer is recorded there; this file is
  frozen (see the README).
- Found in: phase 4 (web inbox view, decision 0054)
- Pinned by: `node/tests/test_inbox_drafts.py`, `web/src/InboxPage.test.tsx`,
  `node/tests/test_e2e_passkey.py`

`docs/specs/04-decisions-inbox.md` ("Inbox") gives each item an action. The
web inbox implements three of them as person drafts (decision 0054). Three
points are not settled by the spec or the catalog.

## Ambiguities and the reading implemented

1. **What a handled signal records.** `signal.handled.data` is
   `{signal, action}` with `action` free text (SPEC section 6; core's model
   only requires it non-empty). The spec does not say whether `action` is a
   word from a fixed set (for example `fixed`, `accepted_risk`, `dismissed`) or
   a description. Implemented: a description the person types ("What was
   done"), sent trimmed.
2. **"Ask (comment in content)" on a proposed decision.** The table offers
   signing, rejecting or asking. Asking needs a comment carried in separable
   content, and the catalog has no comment event to carry it. Implemented: sign
   one alternative or reject; no ask.
3. **The short-id check.** The person's check against a local impostor of the
   signing page (spec question 0006) compares the short id printed by the CLI
   with the one on the page. A draft made from the inbox has no terminal output
   to compare with. Implemented: the Sign page marks the draft that came from
   the inbox and asks the person to read what it decides before signing. The
   draft route takes only the four inbox action types, so a leaked web session
   cannot draft `role.*` or `key.*` events. Decision 0058 adds a fifth,
   `decision.superseded` on a decision in force, from the Decision view.

## Proposed SPEC wording

- Section 6, `signal.handled`: "`action` describes what was done about the
  signal, in the words of the person who handled it" (or a closed set, if the maintainer
  prefers one; the web would then offer a choice).
- `docs/specs/04-decisions-inbox.md`, "Inbox": the "ask" action waits for a
  comment type (`comment.added`, content only, any actor) or is removed from
  the table.
- Phase 7 threat model: list "drafts made from the web inbox" next to the CLI
  drafts of 0006, with the same options (security phrase, out-of-band
  confirmation for high-impact types).

## Proposed vectors

None: no event format changes. If `action` becomes a closed set, a structural
vector with an unknown action.
