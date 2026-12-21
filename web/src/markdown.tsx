// Markdown of briefs and rationale, rendered safely (decision 0122). A brief or a
// rationale may be written by an agent or a system, so its text is untrusted. It
// is parsed here into React elements and never into HTML: raw HTML stays text,
// React escapes every string, and a link or image keeps its target only when it
// is http(s), mailto or a path of this app (an image is shown as a link, so the
// page loads nothing a brief names). The subset is CommonMark's blocks
// (headings, paragraphs, fenced code, quotes, nested lists, breaks) with GitHub's
// tables, task items and strikethrough; anything else is shown as text.

import { type ReactNode, useId } from "react";

type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "paragraph"; text: string }
  | { kind: "code"; text: string; info: string }
  | { kind: "quote"; blocks: Block[] }
  | { kind: "list"; ordered: boolean; start: number; loose: boolean; items: Item[] }
  | { kind: "table"; align: Align[]; head: string[]; rows: string[][] }
  | { kind: "rule" };

interface Item {
  blocks: Block[];
  task: boolean | null; // a task item's checkbox: checked or not; null otherwise
}

type Align = "left" | "center" | "right" | null;

const HEADING = /^ {0,3}(#{1,6})(?:[ \t]+(.*?))?(?:[ \t]+#+)?[ \t]*$/;
const FENCE = /^( {0,3})(`{3,}|~{3,})(.*)$/;
const QUOTE = /^ {0,3}> ?(.*)$/;
const RULE = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
const SETEXT = /^ {0,3}(=+|-+)[ \t]*$/;
const ITEM = /^( {0,3})([-*+]|\d{1,9}[.)])(?:([ \t]+)(.*))?$/;
const DELIMITER = /^ {0,3}\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$/;
const TASK = /^\[([ xX])\][ \t]+/;

function blank(line: string): boolean {
  return line.trim() === "";
}

// How far a line is indented, a tab counting as four columns.
function indent(line: string): number {
  let width = 0;
  for (const c of line) {
    if (c === " ") {
      width += 1;
    } else if (c === "\t") {
      width += 4 - (width % 4);
    } else {
      break;
    }
  }
  return width;
}

// The line without its first `width` columns of indentation.
function dedent(line: string, width: number): string {
  let removed = 0;
  let i = 0;
  while (i < line.length && removed < width) {
    const c = line[i];
    if (c === " ") {
      removed += 1;
    } else if (c === "\t") {
      removed += 4 - (removed % 4);
    } else {
      break;
    }
    i += 1;
  }
  return line.slice(i);
}

// The cells of a table row: split on pipes not escaped, without the outer ones.
function cells(line: string): string[] {
  let row = line.trim();
  if (row.startsWith("|")) {
    row = row.slice(1);
  }
  if (row.endsWith("|") && !row.endsWith("\\|")) {
    row = row.slice(0, -1);
  }
  const found: string[] = [];
  let current = "";
  for (let i = 0; i < row.length; i += 1) {
    if (row[i] === "\\" && row[i + 1] === "|") {
      current += "|";
      i += 1;
    } else if (row[i] === "|") {
      found.push(current.trim());
      current = "";
    } else {
      current += row[i];
    }
  }
  found.push(current.trim());
  return found;
}

function tableStart(lines: string[], i: number): boolean {
  const head = lines[i];
  const delimiter = lines[i + 1];
  if (head === undefined || delimiter === undefined || !head.includes("|") || !DELIMITER.test(delimiter)) {
    return false;
  }
  return cells(head).length === cells(delimiter).length;
}

function alignOf(cell: string): Align {
  const left = cell.startsWith(":");
  const right = cell.endsWith(":");
  if (left && right) {
    return "center";
  }
  return left ? "left" : right ? "right" : null;
}

// Whether a line starts a block that ends a paragraph before it.
function interrupts(lines: string[], i: number): boolean {
  const line = lines[i] ?? "";
  if (HEADING.test(line) || FENCE.test(line) || QUOTE.test(line) || RULE.test(line) || tableStart(lines, i)) {
    return true;
  }
  const item = ITEM.exec(line);
  // A list interrupts a paragraph only with content, and an ordered one only from 1.
  return item !== null && !blank(item[4] ?? "") && /^(?:[-*+]|1[.)])$/.test(item[2] ?? "");
}

interface ListMarker {
  ordered: boolean;
  delimiter: string; // `-`, `*`, `+`, `.` or `)`: items of one list share it
  start: number;
  content: number; // the column where the item's content starts
  first: string; // the item's first line, without its marker
}

function marker(line: string): ListMarker | null {
  if (RULE.test(line)) {
    return null;
  }
  const found = ITEM.exec(line);
  if (found === null) {
    return null;
  }
  const lead = (found[1] ?? "").length;
  const mark = found[2] ?? "";
  const space = found[3] ?? "";
  const rest = found[4] ?? "";
  const ordered = /\d/.test(mark);
  // Content starts after one space when the marker is followed by none, by a blank
  // line, or by five columns or more (indented code, shown here as text).
  const width = blank(rest) || space.length > 4 ? 1 : space.length;
  return {
    ordered,
    delimiter: ordered ? mark.slice(-1) : mark,
    start: ordered ? Number.parseInt(mark, 10) : 1,
    content: lead + mark.length + width,
    first: blank(rest) ? "" : width === space.length ? rest : `${space.slice(1)}${rest}`,
  };
}

function parseList(lines: string[], from: number): { block: Block; next: number } {
  const first = marker(lines[from] ?? "");
  if (first === null) {
    throw new Error("not a list");
  }
  const items: Item[] = [];
  let loose = false;
  let i = from;
  let current: ListMarker | null = first;
  while (current !== null) {
    const body = [current.first];
    let lastBlank = false;
    i += 1;
    while (i < lines.length) {
      const line = lines[i] ?? "";
      if (blank(line)) {
        body.push("");
        lastBlank = true;
        i += 1;
        continue;
      }
      if (indent(line) >= current.content) {
        body.push(dedent(line, current.content));
        lastBlank = false;
        i += 1;
        continue;
      }
      // A lazy continuation of the item's last paragraph.
      if (!lastBlank && !interrupts(lines, i) && marker(line) === null && !blank(body[body.length - 1] ?? "")) {
        body.push(line);
        i += 1;
        continue;
      }
      break;
    }
    while (body.length > 0 && blank(body[body.length - 1] ?? "")) {
      body.pop();
    }
    const task = TASK.exec(body[0] ?? "");
    if (task !== null) {
      body[0] = (body[0] ?? "").slice(task[0].length);
    }
    const blocks = parseBlocks(body);
    // Loose: a blank line between two blocks of an item, or between two items.
    if (blocks.length > 1 && body.some((l, n) => n > 0 && blank(l))) {
      loose = true;
    }
    items.push({ blocks, task: task === null ? null : task[1] !== " " });
    const next = i < lines.length ? marker(lines[i] ?? "") : null;
    const same =
      next !== null &&
      next.ordered === first.ordered &&
      next.delimiter === first.delimiter &&
      indent(lines[i] ?? "") < first.content;
    if (same && i > 0 && blank(lines[i - 1] ?? "")) {
      loose = true;
    }
    current = same ? next : null;
  }
  return { block: { kind: "list", ordered: first.ordered, start: first.start, loose, items }, next: i };
}

export function parseBlocks(lines: string[]): Block[] {
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    if (blank(line)) {
      i += 1;
      continue;
    }
    const fence = FENCE.exec(line);
    if (fence !== null && !((fence[2] ?? "").startsWith("`") && (fence[3] ?? "").includes("`"))) {
      const open = fence[2] ?? "";
      const closing = new RegExp(`^ {0,3}${open[0] === "`" ? "`" : "~"}{${open.length},}[ \\t]*$`);
      const width = (fence[1] ?? "").length;
      const text: string[] = [];
      i += 1;
      while (i < lines.length && !closing.test(lines[i] ?? "")) {
        text.push(dedent(lines[i] ?? "", width));
        i += 1;
      }
      i += 1; // the closing fence, or past the end
      blocks.push({ kind: "code", text: text.join("\n"), info: (fence[3] ?? "").trim() });
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading !== null) {
      blocks.push({ kind: "heading", level: (heading[1] ?? "#").length, text: heading[2] ?? "" });
      i += 1;
      continue;
    }
    if (RULE.test(line)) {
      blocks.push({ kind: "rule" });
      i += 1;
      continue;
    }
    if (QUOTE.test(line)) {
      const inner: string[] = [];
      while (i < lines.length && !blank(lines[i] ?? "")) {
        const quoted = QUOTE.exec(lines[i] ?? "");
        if (quoted === null && interrupts(lines, i)) {
          break;
        }
        inner.push(quoted === null ? (lines[i] ?? "") : (quoted[1] ?? ""));
        i += 1;
      }
      blocks.push({ kind: "quote", blocks: parseBlocks(inner) });
      continue;
    }
    if (marker(line) !== null) {
      const { block, next } = parseList(lines, i);
      blocks.push(block);
      i = next;
      continue;
    }
    if (tableStart(lines, i)) {
      const head = cells(line);
      const align = cells(lines[i + 1] ?? "").map(alignOf);
      const rows: string[][] = [];
      i += 2;
      while (i < lines.length && !blank(lines[i] ?? "") && !interrupts(lines, i)) {
        const row = cells(lines[i] ?? "");
        rows.push(head.map((_, n) => row[n] ?? ""));
        i += 1;
      }
      blocks.push({ kind: "table", align, head, rows });
      continue;
    }
    const text = [line];
    i += 1;
    let setext: number | null = null;
    while (i < lines.length && !blank(lines[i] ?? "")) {
      const underline = SETEXT.exec(lines[i] ?? "");
      if (underline !== null) {
        setext = (underline[1] ?? "=").startsWith("=") ? 1 : 2;
        i += 1;
        break;
      }
      if (interrupts(lines, i)) {
        break;
      }
      text.push(lines[i] ?? "");
      i += 1;
    }
    const joined = text.map((l) => l.replace(/^[ \t]+/, "")).join("\n");
    blocks.push(setext === null ? { kind: "paragraph", text: joined } : { kind: "heading", level: setext, text: joined });
  }
  return blocks;
}

// -- inline ---------------------------------------------------------------------

const SCHEMES = /^(?:https?:|mailto:)/i;

// The target a link may keep: http(s), mailto, or a path or fragment of this app.
export function safeHref(target: string): string | null {
  const href = target.trim();
  // Browsers drop tabs and newlines from a URL and read `\` as `/`, so `/\evil`
  // and `/\t/evil` would leave this app: refuse them.
  if (/[\s\\\u0000-\u001f\u007f]/.test(href)) {
    return null;
  }
  if (SCHEMES.test(href)) {
    return href;
  }
  // No scheme at all (`/board`, `#scope`, `?x`): `javascript:` and `data:` have one.
  if (/^[/#?]/.test(href) && !href.startsWith("//")) {
    return href;
  }
  return null;
}

// Sticky patterns, tried at one position of the text (`at`).
const ESCAPABLE = /\\([!-/:-@[-`{-~])/y;
const CODE = /(`+)([\s\S]*?[^`])\1(?!`)/y;
const AUTOLINK = /<((?:https?:\/\/|mailto:)[^\s<>]+)>/iy;
const LINK = /(!?)\[((?:[^[\]\\]|\\.|\[[^\]]*\])*)\]\(\s*<?([^\s)>]*)>?(?:\s+(?:"[^"]*"|'[^']*'))?\s*\)/y;
const BARE = /https?:\/\/[^\s<]*[^\s<.,;:!?'")\]*_~]/iy;
const STRONG = /(\*\*|__)(?=\S)([\s\S]*?\S)\1(?!\1)/y;
const STRIKE = /~~(?=\S)([\s\S]*?\S)~~/y;
const EMPHASIS = /([*_])(?=\S)([\s\S]*?\S)\1/y;
const BREAK = /(?: {2,}|\\)\n/y;

function at(pattern: RegExp, text: string, i: number): RegExpExecArray | null {
  pattern.lastIndex = i;
  return pattern.exec(text);
}

function wordChar(c: string | undefined): boolean {
  return c !== undefined && /[\p{L}\p{N}]/u.test(c);
}

export function inline(text: string, key = "i"): ReactNode[] {
  const out: ReactNode[] = [];
  let plain = "";
  let i = 0;
  const push = (node: ReactNode) => {
    if (plain !== "") {
      out.push(plain);
      plain = "";
    }
    out.push(node);
  };
  while (i < text.length) {
    const k = `${key}.${out.length}`;
    const c = text[i] ?? "";
    let found: RegExpExecArray | null = null;
    if ((c === " " || c === "\\") && (found = at(BREAK, text, i)) !== null) {
      push(<br key={k} />);
    } else if (c === "\n") {
      plain += " ";
      i += 1;
      continue;
    } else if (c === "\\" && (found = at(ESCAPABLE, text, i)) !== null) {
      plain += found[1];
    } else if (c === "`" && (found = at(CODE, text, i)) !== null) {
      const code = (found[2] ?? "").replace(/\n/g, " ");
      push(<code key={k}>{/^ .* $/.test(code) ? code.slice(1, -1) : code}</code>);
    } else if (c === "<" && (found = at(AUTOLINK, text, i)) !== null) {
      const href = found[1] ?? "";
      push(
        <a key={k} href={href} rel="noreferrer">
          {href}
        </a>,
      );
    } else if ((c === "[" || (c === "!" && text[i + 1] === "[")) && (found = at(LINK, text, i)) !== null) {
      const href = safeHref(found[3] ?? "");
      const label = inline(found[2] ?? "", k);
      // An image is shown as a link to it: a brief makes the page load nothing.
      push(
        href === null ? (
          <span key={k}>{label}</span>
        ) : (
          <a key={k} href={href} rel="noreferrer" data-image={found[1] === "!" ? "" : undefined}>
            {label}
          </a>
        ),
      );
    } else if (c === "h" && !wordChar(text[i - 1]) && (found = at(BARE, text, i)) !== null) {
      push(
        <a key={k} href={found[0]} rel="noreferrer">
          {found[0]}
        </a>,
      );
    } else if (c === "~" && (found = at(STRIKE, text, i)) !== null) {
      push(<del key={k}>{inline(found[1] ?? "", k)}</del>);
    } else if ((c === "*" || c === "_") && (found = emphasis(STRONG, text, i, c)) !== null) {
      push(<strong key={k}>{inline(found[2] ?? "", k)}</strong>);
    } else if ((c === "*" || c === "_") && (found = emphasis(EMPHASIS, text, i, c)) !== null) {
      push(<em key={k}>{inline(found[2] ?? "", k)}</em>);
    }
    if (found === null) {
      plain += c;
      i += 1;
    } else {
      i += found[0].length;
    }
  }
  if (plain !== "") {
    out.push(plain);
  }
  return out;
}

// Emphasis at `i`; underscores inside a word (`snake_case_name`) are not emphasis.
function emphasis(pattern: RegExp, text: string, i: number, c: string): RegExpExecArray | null {
  const found = at(pattern, text, i);
  if (found === null || c !== "_") {
    return found;
  }
  return wordChar(text[i - 1]) || wordChar(text[i + found[0].length]) ? null : found;
}

// -- rendering ------------------------------------------------------------------

// Headings sit below the page's own: `#` is an h3 in a section under an h2.
const HEADINGS = ["h3", "h4", "h5", "h6", "h6", "h6"] as const;

function renderBlock(block: Block, key: string, tight = false): ReactNode {
  switch (block.kind) {
    case "heading": {
      const Tag = HEADINGS[block.level - 1] ?? "h6";
      return <Tag key={key}>{inline(block.text, key)}</Tag>;
    }
    case "paragraph":
      return tight ? <span key={key}>{inline(block.text, key)}</span> : <p key={key}>{inline(block.text, key)}</p>;
    case "code":
      return (
        <pre key={key}>
          <code data-lang={block.info === "" ? undefined : block.info.split(/\s/)[0]}>{block.text}</code>
        </pre>
      );
    case "quote":
      return <blockquote key={key}>{block.blocks.map((b, n) => renderBlock(b, `${key}.${n}`))}</blockquote>;
    case "rule":
      return <hr key={key} />;
    case "list": {
      const items = block.items.map((item, n) => (
        // A task item's checkbox is named by its item's text (WCAG 4.1.2); keys
        // start with the Markdown's own id, so they make ids unique in the page.
        <li
          key={`${key}.${n}`}
          id={item.task === null ? undefined : `${key}.${n}`}
          className={item.task === null ? undefined : "task-item"}
        >
          {item.task !== null && (
            <input type="checkbox" checked={item.task} disabled readOnly aria-labelledby={`${key}.${n}`} />
          )}
          {item.blocks.map((b, m) => renderBlock(b, `${key}.${n}.${m}`, !block.loose))}
        </li>
      ));
      return block.ordered ? (
        <ol key={key} start={block.start === 1 ? undefined : block.start}>
          {items}
        </ol>
      ) : (
        <ul key={key}>{items}</ul>
      );
    }
    case "table":
      return (
        <div key={key} className="table">
          <table>
            <thead>
              <tr>
                {block.head.map((cell, n) => (
                  <th key={n} className={block.align[n] ? `align-${block.align[n]}` : undefined}>
                    {inline(cell, `${key}.h${n}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, r) => (
                <tr key={r}>
                  {row.map((cell, n) => (
                    <td key={n} className={block.align[n] ? `align-${block.align[n]}` : undefined}>
                      {inline(cell, `${key}.${r}.${n}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

export function Markdown(props: { text: string; testId?: string }) {
  const id = useId();
  const blocks = parseBlocks(props.text.replace(/\r\n?/g, "\n").split("\n"));
  return (
    <div className="markdown" data-testid={props.testId}>
      {blocks.map((block, n) => renderBlock(block, `${id}b${n}`))}
    </div>
  );
}
