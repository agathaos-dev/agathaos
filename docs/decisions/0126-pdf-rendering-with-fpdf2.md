# 0126. PDF rendering with fpdf2

- Status: Accepted
- Date: 2026-10-27
- Source: Agatha session `sha256:c9e86ec0…` on task "T9 Change-management
  report" (`sha256:4eb4991a…`). The brief asks for a library without heavy
  system dependencies, chosen and recorded here.

## Context

`agatha report changes --format pdf` renders the change-management report
(decision 0125) for people who answer a questionnaire with a document. The node
is a Python package installed with `uv`. Each dependency must:

- install from wheels on macOS, Linux and Windows;
- need no system library;
- have a license compatible with AGPL-3.0;
- follow decision 0029: releases at least a week old when locked.

## Decision

- **fpdf2 2.8.9** (released 2026-09-29, LGPL-3.0-only), a dependency of the
  `agathaos` package, pinned `>=2.8.9,<2.9`.
  - It is pure Python.
  - Its dependencies, Pillow, fontTools and defusedxml, ship wheels and need
    no system library.
  - It has tables that wrap cell text, and outlines (bookmarks): the summary
    and each change are sections a reader can jump to.
  - It is imported only when a PDF is asked for.
- **Core fonts, Windows-1252.** The PDF uses Helvetica with
  `core_fonts_encoding = "windows-1252"`, so dashes, quotes and accented Latin
  letters print. Other characters print as `?`, in the PDF only; the JSON and
  Markdown keep them. Embedding a Unicode TTF would add about 700 KB to the
  package; it is left for when a team needs other scripts.
- **Same bytes.** The creation date is the window's last day, not the wall
  clock. The same document renders to the same bytes, and a test checks it.
- **Tests read the PDF with pypdf** 6.21.1 (BSD-3-Clause, released 2026-10-17,
  a dev dependency). They check:
  - the header and `%%EOF`;
  - the outline: "Summary", "Changes", then one entry per change;
  - the extracted text.

## Alternatives considered

- **ReportLab** (BSD): mature, with Platypus tables. Its latest release, 5.1.0
  of 2026-10-22, was too recent for decision 0029. It is larger (its own fonts
  and graphics), and fpdf2 already covers text, tables and outlines.
- **WeasyPrint**: renders the Markdown's HTML well, but needs Pango, HarfBuzz
  and fontconfig from the system. That is the heavy dependency the brief rules
  out.
- **PyMuPDF / markdown-pdf**: a large binary wheel, and AGPL or commercial
  licensing of MuPDF. Too much for a report.
- **A hand-written PDF writer**: no dependency at all. But text wrapping,
  tables, outlines and a valid cross-reference table are easy to get subtly
  wrong, and a reader that rejects the file defeats the purpose.

## Consequences

- The node gains fpdf2 and, through it, Pillow, fontTools and defusedxml: about
  32 MB installed on macOS arm64 (fontTools 17 MB, Pillow 12 MB, fpdf2 3 MB),
  all from wheels.
- Non-Latin scripts print as `?` in the PDF until a Unicode font is embedded;
  the Markdown and JSON are unaffected.
- A change's details are labelled paragraphs, not table rows, so a change with
  hundreds of files breaks across pages (a table row must fit on one page).

