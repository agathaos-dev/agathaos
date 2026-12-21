// @vitest-environment happy-dom
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Markdown, safeHref } from "./markdown";

afterEach(cleanup);

function html(text: string): string {
  const { container } = render(<Markdown text={text} />);
  return container.querySelector(".markdown")?.innerHTML ?? "";
}

function rendered(text: string): HTMLElement {
  const { container } = render(<Markdown text={text} />);
  const found = container.querySelector<HTMLElement>(".markdown");
  if (found === null) {
    throw new Error("no markdown");
  }
  return found;
}

describe("Markdown blocks", () => {
  it("renders headings below the page's own, paragraphs and breaks", () => {
    expect(html("# Goal\n\nOne line\nsame paragraph.\n\n## Scope")).toBe(
      "<h3>Goal</h3><p>One line same paragraph.</p><h4>Scope</h4>",
    );
    expect(html("Title\n=====\n\nSub\n---")).toBe("<h3>Title</h3><h4>Sub</h4>");
    expect(html("a  \nb\\\nc")).toBe("<p>a<br>b<br>c</p>");
    expect(html("###### six")).toBe("<h6>six</h6>");
  });

  it("renders tight and loose lists, nested lists, ordered starts and task items", () => {
    expect(html("- one\n- two\n  - nested\n- three")).toBe(
      "<ul><li><span>one</span></li><li><span>two</span><ul><li><span>nested</span></li></ul></li><li><span>three</span></li></ul>",
    );
    expect(html("- one\n\n- two")).toBe("<ul><li><p>one</p></li><li><p>two</p></li></ul>");
    expect(html("3. three\n4. four")).toBe('<ol start="3"><li><span>three</span></li><li><span>four</span></li></ol>');
    expect(html("1. lazy\ncontinued")).toBe("<ol><li><span>lazy continued</span></li></ol>");
    const tasks = rendered("- [x] done\n- [ ] open");
    const boxes = [...tasks.querySelectorAll<HTMLInputElement>("input[type=checkbox]")];
    expect(boxes.map((b) => [b.checked, b.disabled])).toEqual([
      [true, true],
      [false, true],
    ]);
    expect(tasks.textContent).toBe("doneopen");
    // Each checkbox is named by its item (WCAG 4.1.2).
    const names = boxes.map((b) => tasks.querySelector(`[id="${b.getAttribute("aria-labelledby")}"]`)?.textContent);
    expect(names).toEqual(["done", "open"]);
  });

  it("renders the brief format: numbered steps with sub-bullets, then a paragraph", () => {
    const text = "1. The CLI creates a task;\n2. The view shows it:\n   - its brief;\n   - its decision.\n\nDone.";
    expect(html(text)).toBe(
      "<ol><li><span>The CLI creates a task;</span></li><li><span>The view shows it:</span><ul><li><span>its brief;</span></li><li><span>its decision.</span></li></ul></li></ol><p>Done.</p>",
    );
  });

  it("renders fenced code as text, quotes, rules and tables with alignment", () => {
    expect(html("```ts\nconst a = 1 < 2;\n<b>x</b>\n```")).toBe(
      '<pre><code data-lang="ts">const a = 1 &lt; 2;\n&lt;b&gt;x&lt;/b&gt;</code></pre>',
    );
    expect(html("> quoted\n> **bold**")).toBe("<blockquote><p>quoted <strong>bold</strong></p></blockquote>");
    expect(html("a\n\n***\n\nb")).toBe("<p>a</p><hr><p>b</p>");
    const table = rendered("| Wave | Tasks |\n| :--- | ---: |\n| 1 | T1 \\| T5a |\n| 2 |");
    expect([...table.querySelectorAll("th")].map((c) => [c.textContent, c.className])).toEqual([
      ["Wave", "align-left"],
      ["Tasks", "align-right"],
    ]);
    expect([...table.querySelectorAll("tbody tr")].map((r) => [...r.children].map((c) => c.textContent))).toEqual([
      ["1", "T1 | T5a"],
      ["2", ""],
    ]);
  });
});

describe("Markdown inline", () => {
  it("renders emphasis, strong, strikethrough, code and escapes", () => {
    expect(html("**bold** *em* _em_ ~~gone~~ `a < b` \\*not\\*")).toBe(
      "<p><strong>bold</strong> <em>em</em> <em>em</em> <del>gone</del> <code>a &lt; b</code> *not*</p>",
    );
    expect(html("snake_case_name and 2 * 3 * 4")).toBe("<p>snake_case_name and 2 * 3 * 4</p>");
    expect(html("**a *b* c**")).toBe("<p><strong>a <em>b</em> c</strong></p>");
  });

  it("keeps safe links and drops the target of unsafe ones", () => {
    const shown = rendered(
      "[docs](https://example.com/a) [board](/board) [mail](mailto:a@b.c) " +
        "[x](javascript:alert(1)) [y](data:text/html,hi) [z](//evil.example) " +
        "<https://example.com/auto> see https://example.com/bare.",
    );
    const links = [...shown.querySelectorAll("a")].map((a) => [a.textContent, a.getAttribute("href"), a.rel]);
    expect(links).toEqual([
      ["docs", "https://example.com/a", "noreferrer"],
      ["board", "/board", "noreferrer"],
      ["mail", "mailto:a@b.c", "noreferrer"],
      ["https://example.com/auto", "https://example.com/auto", "noreferrer"],
      ["https://example.com/bare", "https://example.com/bare", "noreferrer"],
    ]);
    expect(shown.textContent).toContain("x");
    expect(shown.innerHTML).not.toContain("javascript:");
    expect(shown.innerHTML).not.toContain("data:");
  });

  it("never renders HTML from the text, and shows images as links", () => {
    const shown = rendered('<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">\n\n![diagram](https://example.com/d.png)');
    expect(shown.querySelector("script")).toBeNull();
    expect(shown.querySelector("img")).toBeNull();
    expect(shown.textContent).toContain("<script>alert(1)</script>");
    const image = shown.querySelector("a[data-image]");
    expect(image?.getAttribute("href")).toBe("https://example.com/d.png");
    expect(image?.textContent).toBe("diagram");
  });

  it("allows only http(s), mailto and paths of this app", () => {
    expect(safeHref(" https://a.b ")).toBe("https://a.b");
    expect(safeHref("HTTP://A.B")).toBe("HTTP://A.B");
    expect(safeHref("#scope")).toBe("#scope");
    expect(safeHref("?x=1")).toBe("?x=1");
    const unsafe = ["javascript:alert(1)", "JaVaScRiPt:x", "data:x", "vbscript:x", "//evil", "relative/path", ""];
    // A backslash or a tab would make the browser read `//evil.example`.
    unsafe.push("/\\evil.example", "\\\\evil.example", "/\t/evil.example", "https://a.b/\nx");
    for (const target of unsafe) {
      expect(safeHref(target)).toBeNull();
    }
  });

  it("renders a long brief in linear time", () => {
    const text = "word *emphasis* `code` [link](https://example.com) ".repeat(2000);
    const started = performance.now();
    rendered(text);
    expect(performance.now() - started).toBeLessThan(2000);
  });
});
