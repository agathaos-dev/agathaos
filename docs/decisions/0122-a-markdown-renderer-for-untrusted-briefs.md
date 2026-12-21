# 0122. A Markdown renderer of our own for untrusted briefs and rationale

- Status: Accepted
- Date: 2026-10-26
- Source: Agatha session `sha256:631072ad…` on task "T5b Web: brief, rationale
  and implementation in the Task and Decision views"
  (`sha256:6da08b6d8c5d05afab5bdf340d6258e0bcdfa5f726070baac4404714d4fb393b`);
  for review in its PR. It adds no dependency to `web/`.

## Context

Briefs and rationale are Markdown (decision 0107), and their brief asks for
them to be "rendered safely". Their text may come from an agent or a system: a
connector's story description, an agent's rationale. The pages that show them
also sign person events with a passkey, under a Content Security Policy of
`default-src 'self'` (decision 0036). `web/` depends only on React.

## Decision

`web/src/markdown.tsx` parses a subset of Markdown into React elements and never
into an HTML string:

- **Blocks:** ATX and setext headings (shifted down two levels, so `#` is an
  `h3` under a section's `h2`), paragraphs with soft and hard breaks, fenced
  code, block quotes, nested ordered and unordered lists (tight and loose,
  start numbers, lazy continuation), GitHub task items (disabled checkboxes),
  GitHub tables with alignment (as classes, not inline styles), thematic breaks.
- **Inline:** code spans, backslash escapes, strong, emphasis (not inside
  words for `_`), strikethrough, links, autolinks `<…>` and bare
  `http(s)://` URLs.
- **Safety by construction.** No `dangerouslySetInnerHTML`: raw HTML is text,
  and React escapes every string. A link keeps its target only for `http:`,
  `https:`, `mailto:` or a path, fragment or query of this app (`/…`, `#…`,
  `?…`, not `//…`); any other target (`javascript:`, `data:`), and any target
  with a backslash, whitespace or a control character (browsers read `/\evil`
  and `/<tab>/evil` as `//evil`), leaves its label as plain text. An image is shown as a link to it, so a brief makes the page
  load nothing. Links carry `rel="noreferrer"`.
- **Linear time.** The inline scanner tries sticky patterns at one position,
  so a 16,000-character brief renders without quadratic slicing (pinned by a
  vitest).

## Alternatives considered

- **`marked` or `markdown-it` with DOMPurify.** Full CommonMark, but an HTML
  string set with `dangerouslySetInnerHTML`, so safety rests on the sanitizer's
  configuration and version; two dependencies on pages that sign events.
- **`react-markdown`.** Renders to elements, but brings the unified/remark
  tree (tens of packages) for a page that shows a few kilobytes of text.
- **Plain text with `white-space: pre-wrap`.** Safe, and what the Sign page
  keeps doing for the bytes being signed, but headings, lists and tables of a
  brief are what a reader of the Task view needs.

## Consequences

- Constructs outside the subset (HTML blocks, reference links, footnotes,
  indented code) are shown as text, never interpreted.
- Pinned by `web/src/markdown.test.tsx` and the Task, Decision and initiative
  view tests.
