# 0166. The inbox says what a filter hides, and that it was kept

- Status: Accepted
- Date: 2026-11-01
- Source: Agatha task "Fix: the Inbox shows no button to confirm a task
  proposal (regression after phase 15 task 17)" (`sha256:326b6115…`), session
  `sha256:15f18d49…`. Number 0166: 0164 went to phase 15 task 18.

## Context

On 2026-11-01 the maintainer opened the inbox on a local node to confirm task proposal
c2c6dc27, did not find it, and created the task with
`agatha task create --from-proposal`. The button was not broken: a filter that
the browser kept from an earlier visit (record 0165) hid the card. The page
only said so when the filter hid every item; with other items shown, nothing
said one was missing.

## Decision

- Whenever a filter hides items, a line under the filters counts them ("4 more
  items are hidden by these filters", or "Nothing matches these filters…" when
  it hides all), next to Clear filters, which becomes the primary button. The
  line is a live region (`role="status"`).
- The filter stays saved in the browser, as record 0165 decided. Until the
  person changes it on this visit, the line adds "These filters were kept
  from your last visit."
- Display only (spec 06): no API, spec or projection change. Strings are in
  `en`, `es` and `pt-BR`, singular and plural.

## Alternatives considered

- **Reset the filter on each visit.** Removes the surprise but also the
  choice that record 0165 kept for people who work one initiative at a time.
- **Keep it per tab (`sessionStorage`).** Still hides items within a tab and
  says nothing; the count is needed anyway.

## Consequences

- A filter can no longer hide an item without the page saying how many are
  hidden; the e2e test `node/tests/test_e2e_proposals.py` pins it.
- Someone who works one initiative at a time keeps their filter, and sees the
  count of what lies outside it on every visit.
