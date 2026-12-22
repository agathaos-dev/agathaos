# 0165. The inbox triaged by the action it needs, with a preview before signing

- Status: Accepted
- Date: 2026-10-31
- Source: Agatha task "Inbox with less cognitive load: what needs you
  first, plain language, clear signing" (`sha256:609d5511…`), session
  `sha256:fb2be455…`. Number 0165, not 0163, because phase 15 task 13b and phase 15 task 16 ran in
  parallel and may take 0163 and 0164.

## Context

The maintainer reported four problems with the inbox of phase 15 task 4 (groups by kind and an
overview of every item): too many kinds mixed together, cards that show everything, technical
language, and no way to know what signing does before the passkey prompt. Three
readers use the same page: a pilot's admin who never saw Agatha, the maintainer signing
many decisions a day, and a developer who mostly proposes. Display only: which
items are open, their order and what the person may sign stay core's (spec 06,
decisions d6d1cea9 and 0116); no API or spec change.

## Decision

- **Three groups by what the viewer must do**, not by kind (`needOf`,
  `web/src/inboxGroups.ts`):
  - *Sign or choose*: a proposed decision, or any item with a draft made from
    the inbox that waits for the passkey.
  - *Answer or confirm*: a signal, a task proposal, a queue or dependency
    proposal on which core lists an action, a conflict whose resolution core
    lists among the person's actions.
  - *For your information*: everything else (rule violations, conflicts nobody
    or someone else resolves, proposals without actions, kinds this web does
    not know).
  Each group shows its count in its heading and in the summary that doubles as
  the filter. Items of every project are triaged together; a card names its
  project when there are several. A saved filter of the old kind groups reads
  as no group.
- **Focus and folding.** The first item that needs the viewer is in focus
  (outlined, `aria-current`). "For your information" starts folded while
  another group has items; every group folds and unfolds with a button.
- **Compact card.** One line saying what is asked ("Choose: …", "Handle: …",
  "Create the task “…”?"), who asked, the recommendation, the main action and
  a Details button. The kind, scope, opening time, severity, fields, all
  alternatives with their rules and Reject, the task title and the queue
  reorder, conflict events, violations, anchors, evidence, short ids and the
  links to the decision and tasks are in the details, rendered only when open,
  so the default view holds no event type, internal state or hash.
- **Preview before any draft.** Every action first shows, under the card, one
  sentence of what changes (`web/src/inboxPreview.ts`), how many events will
  be signed and with how many passkey prompts, and "Continue to sign", which
  takes the focus so Enter confirms; Escape or Cancel goes back. Only then the
  node makes the draft and the Sign page opens. The confirmation after signing
  is the Sign page's existing "What you signed" list, which says each change
  in the same plain sentences (explain.ts).
- **Fast path.** A proposed decision with a recommendation has an "Add to the
  batch" check; a bar collects them, previews the batch ("The recommended
  choice of N decisions comes into force", one prompt per project) and drafts
  each one before opening the Sign page, whose existing batch signs a team's
  drafts under one prompt (record 0113). Keys: j and k move between cards, o
  opens the details, x adds the card in focus to the batch; none while the
  person types in a field. Prepared drafts are counted with a link to the Sign
  page.

## Alternatives considered

- *Keep the groups by kind and only shorten the cards*: leaves the first
  problem; a reader still has to know what a "queue proposal" is to know it
  needs them.
- *A modal dialog for the preview*: hides the card it is about and needs a
  focus trap; an inline section next to the action is simpler and keeps the
  context.
- *Sign the recommended choice without a preview for heavy signers*: fast, but
  it is the case the task names (it is unclear what signing does); the preview
  costs one Enter.
- *Show the preview on the Sign page only*: the Sign page already explains
  each draft, but by then the draft exists; the task asks for the preview
  before the passkey, from the inbox, and for batches too.

## Consequences

- The batch preview counts the events the inbox drafts. If drafts of the same
  team already wait on the Sign page, its "Sign N together" may include them;
  the Sign page lists every draft before the prompt.
- Every inbox action now takes one more step (Continue to sign); tests and the
  keyboard check of `web/a11y` press it.
