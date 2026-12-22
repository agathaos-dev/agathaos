# 0153. Signing that explains itself (phase 15 task 3)

- Status: Accepted
- Date: 2026-10-29
- Source: Agatha task "Signing that explains itself" (`sha256:3bf09c54…`),
  session `sha256:a45f5f26…`.

## Context

While registering the Render server a person asked what they had to sign, could
not select more than one draft (the drafts were access events, which SPEC
section 3 keeps one gesture each, decision 740c4c76), and after one signature
did not know what was left. The Drafts to sign page showed event types, short
ids and data rows, not what a draft does.

## Decision

- `web/src/explain.ts` gives each draft one sentence built from its data and
  the titles the node adds (`context`): "Gives p_ana the dev role in the whole
  team tm_acme". Every type whose catalog `actors` holds `person` has one, in
  en, es and pt-BR; `explain.test.ts` reads `spec/schemas/catalog.json` and
  fails on a missing sentence or placeholder. A replica says it is a copy. The
  data rows and content move under "Event details" (`<details>`); warnings and
  the passkey fingerprint stay in sight.
- The page groups the drafts (`batch.ts`, `groups`): "One signature for
  several" by team, with "Sign these N together" when two or more can go in
  one batch now (it opens the same review and challenge check as before); "One
  passkey prompt each" for access events and log creations, with one reason
  and a link to SPEC section 3; "Signed at another address" for drafts this
  page's origin cannot sign, with a link to sign them there. The
  per-draft boxes and the short-id check stay.
- `GET /api/drafts` (and every draft the node describes) carries `origins`: the
  origins a page may sign it at (the hosted origin on a hosted node, the team's
  `webauthn_origins` on a local one, a pending creation's own). A draft whose
  `origins` lack the page's origin goes to "Signed at another address". The
  RP ID alone is not enough: core checks the assertion's full origin against
  the team's (SPEC section 3), so two localhost ports differ. Nothing in the
  log changes.
- A passkey registration's draft carries `context.passkey_name` when the node
  that ran the ceremony stored a name for its credential (decision 0152), so
  the sentence reads "Registers the passkey «MacBook Chrome» (k_…) of p_example
  for https://…". The name stays on the node, never in the log.
- After each signature the page keeps a list, for this visit, of each draft
  signed with its result (signed and recorded, pending, refused with the
  reason, not submitted) and its sentence, then "N drafts left to sign", or
  the empty state "Nothing pending. Agatha is still watching."
- The page moves from `App.tsx` to `SignPage.tsx`; `RegisterPage` imports the
  card and the signing helpers from there.

## Alternatives considered

- Sentences computed by the node (Python), shared with the CLI's `sign` list:
  one implementation for both, but the CLI prints English only and the web
  holds every translated string (invariant 7). Kept in the web.
- Hiding access drafts' boxes without a group: the question "why can I not
  select it" stays unanswered on each card.
- Linking the reason to a docs site: there is none yet; the link points to
  SPEC section 3 in the repository.

## Consequences

- A new person event type needs a sentence in the three locales, or
  `explain.test.ts` fails.
- The sentences say what the data says; they name an entity by its title only
  when the node adds it to the draft's context (a draft naming another draft,
  such as a task in an initiative not yet signed, shows its short id).
- Results last for the visit: a reload shows only what is left.
