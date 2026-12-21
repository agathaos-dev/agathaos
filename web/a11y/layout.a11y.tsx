// P15.9: one grid, nothing overlapping. Every view at 1280, 1024, 768 and 375 px:
// no two pieces of content cover each other, no text spills out of its box, the
// page never scrolls sideways (only the Board's columns do), and the views share
// the sidebar (P15.17), below its bar on a phone, or, before signing in, sit in one
// panel in the middle of the page. The Board scrolls sideways by trackpad,
// Shift+wheel and keyboard, and Appearance's choices work by keyboard.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { page, userEvent } from "vitest/browser";

import { type Locale, LOCALES, loadLocale, translator } from "../src/i18n";
import { THEMES, close, open } from "./harness";
import { type View, VIEWS } from "./views";

const WIDTHS = [1280, 1024, 768, 375];

afterEach(async () => {
  close();
  await page.viewport(1280, 900);
});

beforeEach(() => window.localStorage.clear());

// The pieces of content that must not cover each other: text, controls, badges.
const PIECES = [
  "h1",
  "h2",
  "h3",
  "h4",
  "p",
  "li > a",
  "a",
  "button",
  "input",
  "select",
  "textarea",
  "summary",
  "code",
  "dt",
  "dd",
  ".badge",
  ".state",
  ".tag",
  ".severity",
  ".short",
  ".count",
  ".brand",
].join(", ");

// The boxes that hold text and must not let it spill out.
const BOXES = ["button", ".button", ".badge", ".state", ".tag", ".severity", ".short", ".panel", ".draft", ".card", ".column"].join(", ");

function visible(el: Element): boolean {
  const rect = el.getBoundingClientRect();
  return rect.width > 1 && rect.height > 1 && el.checkVisibility({ visibilityProperty: true, opacityProperty: true });
}

// Where an element can be seen: its line boxes, clipped by the scrolling boxes around it.
function boxes(el: Element): DOMRect[] {
  let clip = new DOMRect(-1e6, -1e6, 2e6, 2e6);
  for (let up = el.parentElement; up !== null; up = up.parentElement) {
    const style = getComputedStyle(up);
    if (style.overflowX !== "visible" || style.overflowY !== "visible") {
      const r = up.getBoundingClientRect();
      const left = Math.max(clip.left, r.left);
      const top = Math.max(clip.top, r.top);
      clip = new DOMRect(left, top, Math.min(clip.right, r.right) - left, Math.min(clip.bottom, r.bottom) - top);
    }
  }
  return [...el.getClientRects()]
    .map((r) => {
      const left = Math.max(r.left, clip.left);
      const top = Math.max(r.top, clip.top);
      return new DOMRect(left, top, Math.min(r.right, clip.right) - left, Math.min(r.bottom, clip.bottom) - top);
    })
    .filter((r) => r.width > 1 && r.height > 1);
}

function describe1(el: Element): string {
  const text = (el.getAttribute("aria-label") ?? el.textContent ?? "").trim().replace(/\s+/g, " ").slice(0, 40);
  return `${el.tagName.toLowerCase()}${el.className ? `.${String(el.className).split(" ").join(".")}` : ""} "${text}"`;
}

// Pairs of pieces, neither inside the other, whose boxes cover each other by more than a pixel.
export function overlaps(): string[] {
  const pieces = [...document.querySelectorAll(PIECES)].filter(visible);
  const found: string[] = [];
  const rects = pieces.map(boxes);
  for (let i = 0; i < pieces.length; i += 1) {
    for (let j = i + 1; j < pieces.length; j += 1) {
      const a = pieces[i]!;
      const b = pieces[j]!;
      if (a.contains(b) || b.contains(a)) {
        continue;
      }
      const hit = rects[i]!.some((ra) =>
        rects[j]!.some((rb) => Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left) > 1 && Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top) > 1),
      );
      if (hit) {
        found.push(`${describe1(a)} over ${describe1(b)}`);
      }
    }
  }
  return found;
}

// Boxes whose text runs past their edge.
function spills(): string[] {
  return [...document.querySelectorAll<HTMLElement>(BOXES)]
    .filter(visible)
    .filter((el) => getComputedStyle(el).overflowX === "visible" && el.scrollWidth > el.clientWidth + 1)
    .map(describe1);
}

describe.each(WIDTHS)("layout at %i px", (width) => {
  it.each(VIEWS.map((view) => [view.name, view] as const))("%s: nothing overlaps, spills or scrolls the page sideways", async (_, view) => {
    await page.viewport(width, 900);
    await open(view, "ours-light");
    expect(overlaps()).toEqual([]);
    expect(spills()).toEqual([]);
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(document.documentElement.clientWidth);
    const main = document.querySelector("main")!.getBoundingClientRect();
    const panel = document.querySelector(".gate-panel");
    const sidebar = document.querySelector(".sidebar");
    if (panel !== null) {
      // Before signing in: one panel, centered, inside the gutter, and no top bar.
      const box = panel.getBoundingClientRect();
      expect(document.querySelector(".top-inner, [data-testid=theme]")).toBeNull();
      expect(Math.abs(box.left - (width - box.right))).toBeLessThanOrEqual(1);
      expect(box.left).toBeGreaterThanOrEqual(16);
    } else if (width > 768) {
      // The page beside the sidebar, never under it.
      expect(main.left).toBeGreaterThanOrEqual(sidebar!.getBoundingClientRect().right);
    } else {
      // On a phone the sidebar is a bar above the page, its menu folded.
      expect(main.top).toBeGreaterThanOrEqual(sidebar!.getBoundingClientRect().bottom - 1);
      expect(getComputedStyle(document.querySelector(".sidebar-nav")!).display).toBe("none");
    }
  });
});

// The Decisions list (record 0201): no column narrower than the words in it, so
// nothing breaks letter by letter, and beside the panel, from 72rem, a table no
// wider than its box, in every language.
describe("the decisions list", () => {
  const list = VIEWS.find((v) => v.name === "decisions, list, long titles")!;
  const listOpen = VIEWS.find((v) => v.name === "decisions, list, long titles, one open")!;
  const pen = document.createElement("canvas").getContext("2d")!;

  // The widest piece of a cell's shown text that cannot break: a word, or its
  // part up to a hyphen, dash or slash.
  function widest(cell: HTMLElement): number {
    let most = 0;
    const walk = document.createTreeWalker(cell, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode(); node !== null; node = walk.nextNode()) {
      const parent = node.parentElement!;
      if (parent.closest(".visually-hidden") !== null || !visible(parent)) {
        continue;
      }
      pen.font = getComputedStyle(parent).font;
      for (const piece of (node.textContent ?? "").split(/\s+|(?<=[-–—/])/)) {
        most = Math.max(most, pen.measureText(piece).width);
      }
    }
    return most;
  }

  // The cells, headers included, with less room than their widest word.
  function narrow(table: HTMLElement): string[] {
    return [...table.querySelectorAll<HTMLElement>("th, td")].filter(visible).flatMap((cell) => {
      const style = getComputedStyle(cell);
      const room = cell.clientWidth - Number.parseFloat(style.paddingLeft) - Number.parseFloat(style.paddingRight);
      const need = widest(cell);
      return room + 0.5 < need ? [`${describe1(cell)}: ${Math.round(room)} px for ${Math.round(need)}`] : [];
    });
  }

  function headers(table: HTMLElement): string[] {
    return [...table.querySelectorAll<HTMLElement>("thead th")].filter(visible).map((th) => th.textContent ?? "");
  }

  async function shown(view: View, width: number, locale: Locale = "en") {
    await page.viewport(width, 900);
    if (locale !== "en") {
      await loadLocale(locale);
    }
    window.localStorage.setItem("agatha.locale", locale);
    const t = translator(locale);
    await open({ ...view, ready: t("decisions.listCaption") }, "ours-light");
    const table = document.querySelector<HTMLElement>("[data-testid=dmap-list]")!;
    const all = ["subject", "state", "initiative", "proposed", "decided", "chosen", "point"].map((key) => t(`decisions.${key}` as Parameters<typeof t>[0]));
    return { table, box: table.parentElement!, all };
  }

  it.each(LOCALES.flatMap((locale) => [1440, 1280].map((width) => [width, locale] as const)))(
    "beside the panel at %i px, in %s: no column narrower than its words, and no scroll",
    async (width, locale) => {
      const { table, box, all } = await shown(listOpen, width, locale);
      await expect.poll(() => document.querySelector("[data-testid=dmap-panel]")).not.toBeNull();
      const panel = document.querySelector<HTMLElement>("[data-testid=dmap-panel]")!;
      expect(panel.getBoundingClientRect().left).toBeGreaterThanOrEqual(box.getBoundingClientRect().right);
      // The panel gives the proposed date, the chosen alternative and the point in full.
      expect(headers(table)).toEqual(all.filter((_, n) => ![3, 5, 6].includes(n)));
      expect(narrow(table)).toEqual([]);
      expect(table.getBoundingClientRect().width).toBeLessThanOrEqual(box.clientWidth + 0.5);
      expect(box.scrollWidth).toBeLessThanOrEqual(box.clientWidth);
    },
  );

  it.each([1440, 1280])("with no decision open at %i px: every column, the whole width, no scroll", async (width) => {
    const { table, box, all } = await shown(list, width);
    expect(document.querySelector("[data-testid=dmap-panel], [data-testid=dmap-panel-empty]")).toBeNull();
    expect(headers(table)).toEqual(all);
    expect(narrow(table)).toEqual([]);
    expect(box.scrollWidth).toBeLessThanOrEqual(box.clientWidth);
  });

  it.each([1024, 375])("under 72rem at %i px, the panel below: every column, none narrower than its words", async (width) => {
    const { table, all } = await shown(listOpen, width);
    expect(headers(table)).toEqual(all);
    expect(narrow(table)).toEqual([]);
    // The table may scroll inside its box; the page never does.
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(document.documentElement.clientWidth);
  });

  // As on the map: the open decision's row has a bar on its left and its own
  // background, where the theme gives chips one; framed above and below in every
  // theme, so it does not stand out by a color alone (axe checks its contrast).
  it.each(THEMES)("marks the open decision's row in %s: a frame, a bar and a background of its own", async (theme) => {
    await page.viewport(1440, 900);
    await open(listOpen, theme);
    const rows = [...document.querySelectorAll<HTMLElement>("[data-testid=dmap-row]")];
    const open_ = rows.filter((row) => row.hasAttribute("data-selected"));
    expect(open_).toHaveLength(1);
    const row = open_[0]!;
    const other = rows.find((each) => !each.hasAttribute("data-selected"))!;
    const cells = (each: HTMLElement) => [...each.children].filter(visible).map((cell) => getComputedStyle(cell));
    // Framed: every cell's shadow draws a line above and below; the first, the bar.
    expect(cells(row).every((style) => (style.boxShadow.match(/inset/g) ?? []).length >= 2)).toBe(true);
    expect(cells(row)[0]!.boxShadow.match(/inset/g)).toHaveLength(3);
    expect(cells(other).every((style) => style.boxShadow === "none")).toBe(true);
    const root = getComputedStyle(document.documentElement);
    if (root.getPropertyValue("--chip-bg").trim() !== root.getPropertyValue("--bg").trim()) {
      const tint = cells(row)[0]!.backgroundColor;
      expect(cells(row).every((style) => style.backgroundColor === tint)).toBe(true);
      expect([getComputedStyle(document.body).backgroundColor, ...cells(other).map((style) => style.backgroundColor)]).not.toContain(tint);
    }
  });
});

describe("the overlap check", () => {
  it("finds a badge drawn over a title", async () => {
    await open(VIEWS[0]!, "ours-light");
    const title = document.querySelector("h1")!;
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = "7";
    badge.style.position = "absolute";
    const r = title.getBoundingClientRect();
    badge.style.left = `${r.left + window.scrollX}px`;
    badge.style.top = `${r.top + window.scrollY}px`;
    document.body.append(badge);
    try {
      expect(overlaps().some((line) => line.includes('"7"'))).toBe(true);
    } finally {
      badge.remove();
    }
  });
});

describe("board", () => {
  const board = VIEWS.find((v) => v.name === "board")!;

  async function row(width: number): Promise<HTMLElement> {
    await page.viewport(width, 900);
    await open(board, "ours-light");
    return document.querySelector<HTMLElement>("[data-testid=board]")!;
  }

  it("reaches past the page grid to the window's right edge, from the grid's left edge", async () => {
    const el = await row(1600);
    const main = document.querySelector("main")!;
    const box = main.getBoundingClientRect();
    const gutter = parseFloat(getComputedStyle(main).paddingLeft);
    const rect = el.getBoundingClientRect();
    expect(rect.left).toBe(box.left + gutter);
    expect(rect.width).toBeGreaterThan(box.width);
    expect(Math.round(document.documentElement.clientWidth - rect.right)).toBe(Math.round(gutter));
  });

  it("keeps its columns at their minimum width and scrolls sideways when they do not fit", async () => {
    const el = await row(768);
    const columns = [...el.querySelectorAll<HTMLElement>(".column")];
    expect(columns.length).toBeGreaterThan(3);
    const min = parseFloat(getComputedStyle(el).getPropertyValue("--column-min")) * 16;
    for (const column of columns) {
      expect(column.getBoundingClientRect().width).toBeGreaterThanOrEqual(min - 0.5);
    }
    expect(el.scrollWidth).toBeGreaterThan(el.clientWidth);
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(document.documentElement.clientWidth);
  });

  // P15.18: like Shortcut's, the columns sit side by side as tall as the rest of
  // the window; each scrolls on its own and its header stays put.
  it("fills the window's height, and each column scrolls on its own under a fixed header", async () => {
    await page.viewport(1280, 900);
    await open(VIEWS.find((v) => v.name === "board, 36 tasks")!, "ours-light");
    const el = document.querySelector<HTMLElement>("[data-testid=board]")!;
    const columns = [...el.querySelectorAll<HTMLElement>(".column")];
    expect(new Set(columns.map((c) => Math.round(c.getBoundingClientRect().top))).size).toBe(1);
    expect(el.getBoundingClientRect().bottom).toBeLessThanOrEqual(window.innerHeight);
    expect(document.documentElement.scrollHeight).toBeLessThanOrEqual(window.innerHeight + 1);
    const open_ = columns.find((c) => c.dataset.state === "open")!;
    const scroll = open_.querySelector<HTMLElement>(".column-scroll")!;
    expect(getComputedStyle(scroll).overflowY).toBe("auto");
    expect(scroll.scrollHeight).toBeGreaterThan(scroll.clientHeight);
    const head = open_.querySelector("h3")!.getBoundingClientRect().top;
    await userEvent.wheel(scroll, { delta: { y: 400 } });
    await expect.poll(() => scroll.scrollTop).toBeGreaterThan(0);
    expect(open_.querySelector("h3")!.getBoundingClientRect().top).toBe(head);
    // The other columns did not move.
    expect(columns.filter((c) => c !== open_).every((c) => c.querySelector<HTMLElement>(".column-scroll")!.scrollTop === 0)).toBe(true);
  });

  it("shows one column at a time on a phone, with a tab per state", async () => {
    await page.viewport(375, 800);
    await open(VIEWS.find((v) => v.name === "board, 36 tasks")!, "ours-light");
    const el = document.querySelector<HTMLElement>("[data-testid=board]")!;
    expect(el.querySelectorAll(".column")).toHaveLength(1);
    expect(el.querySelectorAll("[role=tab]")).toHaveLength(7);
    const column = el.querySelector<HTMLElement>(".column")!;
    expect(column.getBoundingClientRect().width).toBeGreaterThan(300);
    // Scrolled to, the column fits on the screen, and its cards scroll inside it.
    expect(column.getBoundingClientRect().height).toBeLessThanOrEqual(window.innerHeight);
    const scroll = column.querySelector<HTMLElement>(".column-scroll")!;
    expect(scroll.scrollHeight).toBeGreaterThan(scroll.clientHeight);
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(document.documentElement.clientWidth);
  });

  it("scrolls sideways by trackpad", async () => {
    const el = await row(768);
    await userEvent.wheel(el, { delta: { x: 200 } });
    await expect.poll(() => el.scrollLeft).toBeGreaterThan(0);
  });

  it("scrolls sideways by Shift+wheel", async () => {
    const el = await row(768);
    await userEvent.keyboard("{Shift>}");
    await userEvent.wheel(el, { delta: { y: 200 } });
    await userEvent.keyboard("{/Shift}");
    await expect.poll(() => el.scrollLeft).toBeGreaterThan(0);
  });

  it("scrolls sideways by keyboard: Tab reaches the columns, the arrow keys move them", async () => {
    const el = await row(768);
    expect(el.getAttribute("role")).toBe("region");
    expect(el.getAttribute("aria-label")).toBe("Tasks by state");
    for (let n = 0; n < 60 && document.activeElement !== el; n += 1) {
      await userEvent.tab();
    }
    expect(document.activeElement).toBe(el);
    await userEvent.keyboard("{ArrowRight}{ArrowRight}{ArrowRight}");
    await expect.poll(() => el.scrollLeft).toBeGreaterThan(0);
  });
});

describe("a board of 36 tasks (P15.18)", () => {
  const big = VIEWS.find((v) => v.name === "board, 36 tasks")!;
  const grouped = VIEWS.find((v) => v.name === "board, grouped by initiative")!;

  it.each(["ours-light", "ours-dark"] as const)("overlaps nothing, grouped or not, %s theme", async (theme) => {
    for (const width of [1280, 768, 375]) {
      for (const view of [big, grouped]) {
        await page.viewport(width, 900);
        await open(view, theme);
        expect(overlaps()).toEqual([]);
        expect(spills()).toEqual([]);
        close();
      }
    }
  });

  it("keeps the state headers on top while the swimlanes scroll", async () => {
    await page.viewport(1280, 700);
    await open(grouped, "ours-light");
    const el = document.querySelector<HTMLElement>("[data-testid=board]")!;
    expect(el.querySelectorAll("[data-testid=lane]")).toHaveLength(2);
    const head = el.querySelector<HTMLElement>(".lanes > .column-head")!;
    const top = () => head.getBoundingClientRect().top - el.getBoundingClientRect().top;
    const before = top();
    expect(el.scrollHeight).toBeGreaterThan(el.clientHeight);
    // Over a lane's title: its cells scroll on their own, like the columns.
    await userEvent.wheel(el.querySelector<HTMLElement>("[data-testid=lane]")!, { delta: { y: 300 } });
    await expect.poll(() => el.scrollTop).toBeGreaterThan(0);
    expect(top()).toBe(before);
  });
});

// P15.25 fix: grouped, the lanes with work to do come first, a finished lane is
// folded last, and a lane's cells are framed like the ungrouped Board's columns
// and never taller than a lane may be, so open cards show without scrolling.
describe("swimlanes with a finished initiative first in the log", () => {
  const view = VIEWS.find((v) => v.name === "board, grouped, finished initiative first")!;

  it.each([
    [1280, 800],
    [800, 600],
  ])("puts open work first and frames each cell like a column at %ix%i", async (width, height) => {
    await page.viewport(width, height);
    await open(view, "ours-light");
    const el = document.querySelector<HTMLElement>("[data-testid=board]")!;
    const lanes = [...el.querySelectorAll<HTMLElement>("[data-testid=lane]")];
    expect(lanes.map((l) => l.textContent)).toEqual(["Phase 4 24", "Phase 5 12", "Phase 3 30 · all done"]);
    expect(lanes.map((l) => l.querySelector("button")!.getAttribute("aria-expanded"))).toEqual(["true", "true", "false"]);
    expect(el.textContent).not.toContain("Finished task");
    // The first open card is in sight without scrolling the board.
    const card = el.querySelector<HTMLElement>("[data-testid=lane-cell][data-state=open] [data-testid=card]")!;
    expect(card.getBoundingClientRect().bottom).toBeLessThanOrEqual(el.getBoundingClientRect().bottom);
    const column = getComputedStyle(document.querySelector(".lanes > .column-head")!);
    for (const cell of el.querySelectorAll<HTMLElement>("[data-testid=lane-cell]")) {
      const style = getComputedStyle(cell);
      expect(style.borderTopStyle).toBe("solid");
      expect(style.backgroundColor).toBe(column.backgroundColor);
      expect(cell.getBoundingClientRect().height).toBeLessThanOrEqual(22 * 16 + 1);
    }
    // Opened, the finished lane's done column scrolls inside its cell.
    lanes[2]!.querySelector("button")!.click();
    await expect.poll(() => el.textContent).toContain("Finished task 1");
    const done = [...el.querySelectorAll<HTMLElement>("[data-testid=lane-cell][data-state=done]")].at(-1)!;
    expect(done.getBoundingClientRect().height).toBeLessThanOrEqual(22 * 16 + 1);
    expect(done.scrollHeight).toBeGreaterThan(done.clientHeight);
    expect(overlaps()).toEqual([]);
    expect(spills()).toEqual([]);
  });

  it("keeps the project selector out of the board and offers no organization", async () => {
    await open(view, "ours-light");
    const project = document.querySelector<HTMLElement>("[data-testid=project]")!;
    expect(project.textContent).toContain("Acme API");
    expect(project.textContent).not.toContain("org_acme");
    expect(project.parentElement!.querySelector("h1")!.textContent).toBe("Board");
  });
});

// P15.25 fix: the global `label` rule (a column that grows to 14rem) reached the
// project selector and the Create page's kinds. At desktop width, in light and
// dark, the selector is one row read left to right, `[project ▾] / Board`, and
// each kind is a compact card, side by side; on a phone the cards stack.
describe.each(["ours-light", "ours-dark"] as const)("the work header and the Create page, %s theme", (theme) => {
  const middle = (r: DOMRect) => r.top + r.height / 2;

  it.each(["board, two projects", "create, two projects", "board"])("keeps the project, \"/\" and the title on one row at 1440x900: %s", async (name) => {
    await page.viewport(1440, 900);
    await open(VIEWS.find((view) => view.name === name)!, theme);
    const picker = document.querySelector<HTMLElement>("header.work-head > [data-testid=project]")!;
    const control = (picker.querySelector("select") ?? picker.querySelector("strong"))!.getBoundingClientRect();
    const title = document.querySelector<HTMLElement>("header.work-head > h1")!.getBoundingClientRect();
    const box = picker.getBoundingClientRect();
    expect(getComputedStyle(picker, "::after").content).toBe('"/"');
    // The selector takes its content's width: the "/" right after it, on its row.
    expect(box.height).toBeLessThanOrEqual(control.height + 4);
    expect(box.left).toBeLessThanOrEqual(control.left + 1);
    expect(box.right - control.right).toBeGreaterThan(4);
    expect(box.right - control.right).toBeLessThan(48);
    // Then the title, on the same row, right after it.
    expect(Math.abs(middle(title) - middle(control))).toBeLessThan(6);
    expect(Math.abs(title.top - box.top)).toBeLessThan(12);
    expect(title.left).toBeGreaterThan(box.right);
    expect(title.left - box.right).toBeLessThan(40);
    // Technical details at the far right.
    const details = document.querySelector<HTMLElement>("header.work-head > .technical")!.getBoundingClientRect();
    expect(details.left).toBeGreaterThan(title.right);
    expect(overlaps()).toEqual([]);
  });

  it("shows the two kinds as compact cards side by side at 1440x900", async () => {
    await page.viewport(1440, 900);
    await open(VIEWS.find((view) => view.name === "create, two projects")!, theme);
    const kinds = [...document.querySelectorAll<HTMLElement>("[data-testid=create-kind] > label")];
    expect(kinds).toHaveLength(2);
    const [task, initiative] = kinds.map((k) => k.getBoundingClientRect()) as [DOMRect, DOMRect];
    for (const r of [task, initiative]) {
      expect(r.height).toBeLessThan(80);
    }
    expect(Math.abs(task.top - initiative.top)).toBeLessThan(2);
    expect(initiative.left).toBeGreaterThan(task.right);
    expect(document.querySelector<HTMLElement>("[data-testid=create-kind]")!.getBoundingClientRect().height).toBeLessThan(160);
    // The whole card picks its kind.
    expect(getComputedStyle(kinds[1]!).cursor).toBe("pointer");
    expect(getComputedStyle(kinds[0]!).borderTopStyle).toBe("solid");
    expect(overlaps()).toEqual([]);
    expect(spills()).toEqual([]);
  });

  it("stacks the kinds on a phone", async () => {
    await page.viewport(375, 800);
    await open(VIEWS.find((view) => view.name === "create, two projects")!, theme);
    const [task, initiative] = [...document.querySelectorAll<HTMLElement>("[data-testid=create-kind] > label")].map((k) =>
      k.getBoundingClientRect(),
    ) as [DOMRect, DOMRect];
    expect(initiative.top).toBeGreaterThanOrEqual(task.bottom);
    expect(Math.abs(initiative.left - task.left)).toBeLessThan(2);
    expect(task.height).toBeLessThan(100);
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(document.documentElement.clientWidth);
  });
});

const SIGN_IN = VIEWS.find((view) => view.name === "sign-in")!;

describe("the pages before signing in", () => {
  it("follow the system's theme, or the one kept from Appearance", async () => {
    await open(SIGN_IN, "ours-light");
    document.documentElement.removeAttribute("data-theme");
    expect(getComputedStyle(document.body).backgroundColor).toBe("rgb(246, 241, 231)");
    // A theme chosen in Settings, Appearance, kept in this browser: a new page load
    // opens in it (main.tsx), with no switch on the page.
    const { applyTheme, chooseTheme, storedTheme } = await import("../src/theme");
    chooseTheme("ours-dark");
    close();
    await open(SIGN_IN, "ours-light");
    applyTheme(storedTheme());
    expect(document.documentElement.getAttribute("data-theme")).toBe("ours-dark");
    expect(getComputedStyle(document.body).backgroundColor).toBe("rgb(30, 15, 32)");
    expect(document.querySelector("[data-testid=theme]")).toBeNull();
    chooseTheme("system");
  });
});

describe("the sidebar on a phone (P15.17)", () => {
  it("opens its menu by keyboard and shows the page's sections", async () => {
    await page.viewport(375, 800);
    await open(VIEWS.find((view) => view.name === "settings, members")!, "ours-light");
    const toggle = document.querySelector<HTMLButtonElement>(".sidebar-toggle")!;
    const menu = document.querySelector<HTMLElement>(".sidebar-nav")!;
    expect(getComputedStyle(toggle).display).not.toBe("none");
    expect(getComputedStyle(menu).display).toBe("none");
    toggle.focus();
    await userEvent.keyboard("{Enter}");
    await expect.poll(() => toggle.getAttribute("aria-expanded")).toBe("true");
    expect(getComputedStyle(menu).display).not.toBe("none");
    const current = menu.querySelector<HTMLAnchorElement>('a[aria-current="page"]')!;
    expect(current.textContent).toBe("Members");
    expect(document.documentElement.scrollWidth).toBeLessThanOrEqual(document.documentElement.clientWidth);
  });

  it("hides the menu button on a wide screen, where the sidebar is always open", async () => {
    await open(VIEWS[0]!, "ours-light");
    expect(getComputedStyle(document.querySelector(".sidebar-toggle")!).display).toBe("none");
    expect(getComputedStyle(document.querySelector(".sidebar-nav")!).display).not.toBe("none");
  });
});

describe("Appearance (P15.17, decision 0181)", () => {
  it("chooses the theme from the swatch grid by keyboard and keeps it in this browser", async () => {
    await open(VIEWS.find((view) => view.name === "settings, appearance")!, "ours-light");
    document.documentElement.removeAttribute("data-theme");
    const radios = [...document.querySelectorAll<HTMLInputElement>('input[name="theme"]')];
    expect(radios.map((r) => r.value)).toEqual([
      "system",
      "ours-light",
      "ours-dark",
      "corporate",
      "hacker3000",
      "sunset",
      "abyss",
      "grass",
      "synthwave",
      "contrast",
    ]);
    // Tab lands on the chosen swatch, which shows its focus ring.
    for (let n = 0; n < 60 && document.activeElement !== radios[0]; n += 1) {
      await userEvent.tab();
    }
    expect(document.activeElement).toBe(radios[0]);
    const swatch = radios[0]!.closest<HTMLElement>(".swatch")!;
    expect(getComputedStyle(swatch).outlineStyle).toBe("solid");
    // Arrows walk the grid, each theme applied at once.
    for (const [index, radio] of radios.entries()) {
      if (index === 0) {
        continue;
      }
      await userEvent.keyboard("{ArrowRight}");
      expect(radio.checked).toBe(true);
      expect(document.documentElement.getAttribute("data-theme")).toBe(radio.value);
      expect(window.localStorage.getItem("agatha.theme")).toBe(radio.value);
    }
    expect(getComputedStyle(document.body).backgroundColor).toBe("rgb(255, 255, 255)");
    await userEvent.keyboard("{ArrowRight}");
    expect(radios[0]!.checked).toBe(true);
    expect(window.localStorage.getItem("agatha.theme")).toBeNull();
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
  });

  it("draws each card in its own look, fonts and shapes, whatever the page's", async () => {
    await open(VIEWS.find((view) => view.name === "settings, appearance")!, "hacker3000");
    const card = (choice: string) => document.querySelector<HTMLElement>(`.swatch[data-choice="${choice}"] .preview`)!;
    expect(getComputedStyle(card("ours-light")).backgroundColor).toBe("rgb(246, 241, 231)");
    expect(getComputedStyle(card("abyss")).backgroundColor).toBe("rgb(7, 13, 26)");
    expect(getComputedStyle(document.body).backgroundColor).toBe("rgb(0, 0, 0)");
    // The page is Hacker3000; ours' card keeps Atkinson and round corners.
    expect(getComputedStyle(document.body).fontFamily).toMatch(/^"JetBrains Mono"/);
    expect(getComputedStyle(card("ours-light").querySelector(".preview-title")!).fontFamily).toMatch(/^"Atkinson Hyperlegible Next"/);
    expect(getComputedStyle(card("sunset").querySelector(".preview-title")!).fontStyle).toBe("italic");
    expect(getComputedStyle(card("sunset").querySelector(".preview-primary")!).borderTopLeftRadius).toBe("999px");
    expect(getComputedStyle(card("ours-light").querySelector(".preview-primary")!).borderTopLeftRadius).toBe("8px");
  });

  it("loads every theme font from this origin only, each swapped in when it arrives", async () => {
    const { chooseTheme, LOOKS } = await import("../src/theme");
    for (const look of LOOKS) {
      await open(VIEWS.find((view) => view.name === "settings, appearance")!, look);
      chooseTheme(look);
      await document.fonts.ready;
    }
    chooseTheme("system");
    const fonts = performance.getEntriesByType("resource").filter((entry) => /\.(woff2?|ttf|otf)(\?|$)/.test(entry.name));
    expect(fonts.length).toBeGreaterThan(0);
    expect(fonts.map((entry) => new URL(entry.name).origin).filter((origin) => origin !== window.location.origin)).toEqual([]);
    const families = new Set([...document.fonts].filter((face) => face.status === "loaded").map((face) => face.family.replace(/"/g, "")));
    for (const family of ["JetBrains Mono", "Fraunces", "Inter", "Nunito", "Space Grotesk"]) {
      expect(families, family).toContain(family);
    }
  });
});

// The global `label` rule gave every label `flex: 1 1 14rem`: in a column (a
// Field, a form stacked on a phone) that basis is a height, and each label stood
// about 224 px tall over an empty gap before its control. Every view with a form,
// its folded parts open, at desktop and phone width: no label is taller than
// three lines of its text (about 80 px, its controls aside), and each Field's
// control starts right below its label, at least 8 px from what is stacked
// above and below it.
const FORMS = VIEWS.filter((view) => /sign-in|settings|create|invitation|register|link expired|get started|drafts|inbox, a passkey/.test(view.name));

describe.each([1440, 375])("labels at %i px", (width) => {
  it.each(FORMS.map((view) => [view.name, view] as const))("%s: each label as tall as its text, its control right below", async (_, view) => {
    await page.viewport(width, 900);
    await open(view, "ours-light");
    for (const details of document.querySelectorAll("details")) {
      details.open = true;
    }
    // The forms a button unfolds (Settings → Organizations).
    for (const button of document.querySelectorAll<HTMLButtonElement>("main button[aria-expanded=false][aria-controls]")) {
      button.click();
    }
    await new Promise((done) => requestAnimationFrame(() => done(null)));
    const controls = "input, select, textarea, button";
    // A theme card of Appearance is a picture with a name and a tagline, not a field's label.
    const tall = [...document.querySelectorAll<HTMLElement>("label:not(.swatch)")].filter(visible).flatMap((label) => {
      const own = [...label.querySelectorAll<HTMLElement>(controls)].reduce((h, c) => h - c.getBoundingClientRect().height, label.getBoundingClientRect().height);
      const line = Number.parseFloat(getComputedStyle(label).lineHeight) || 1.5 * Number.parseFloat(getComputedStyle(label).fontSize);
      return own > Math.max(80, 3 * line) ? [`${describe1(label)}: ${Math.round(own)} px`] : [];
    });
    expect(tall).toEqual([]);
    const apart = [...document.querySelectorAll<HTMLLabelElement>(".field > label")].filter(visible).flatMap((label) => {
      const control = document.getElementById(label.htmlFor);
      if (control === null || !visible(control)) {
        return [];
      }
      const gap = control.getBoundingClientRect().top - label.getBoundingClientRect().bottom;
      return gap < 0 || gap > 16 ? [`${describe1(label)}: ${Math.round(gap)} px`] : [];
    });
    expect(apart).toEqual([]);
    // Each Field stands apart from what is stacked above and below it: the
    // label or radio before it, the next Field's label, the submit button.
    const near = (a: DOMRect, b: DOMRect) => b.top - a.bottom;
    const touching = [...document.querySelectorAll<HTMLElement>(".field")].filter(visible).flatMap((field) => {
      const box = field.getBoundingClientRect();
      return [field.previousElementSibling, field.nextElementSibling].flatMap((other) => {
        if (other === null || !visible(other)) {
          return [];
        }
        const r = other.getBoundingClientRect();
        const gap = other === field.nextElementSibling ? near(box, r) : near(r, box);
        // Side by side in a row (the invitation form): not stacked, nothing to check.
        return gap < -1 || gap >= 8 ? [] : [`${describe1(field)} / ${describe1(other)}: ${Math.round(gap)} px`];
      });
    });
    expect(touching).toEqual([]);
    // A label's text sits right above its control or right against its left, never
    // apart from it with another field between (Settings → Add a person, PR #116).
    // Its text, not its box: a label that grows to share a row ends far from it.
    const loose = [...document.querySelectorAll<HTMLLabelElement>("label[for]")].filter(visible).flatMap((label) => {
      const control = document.getElementById(label.htmlFor);
      if (control === null || !visible(control) || label.contains(control)) {
        return [];
      }
      const range = document.createRange();
      range.selectNodeContents(label);
      const text = range.getBoundingClientRect();
      const box = control.getBoundingClientRect();
      const above = text.bottom <= box.top + 1 && box.top - text.bottom <= 16 && text.left >= box.left - 1 && text.left <= box.right;
      const before = text.right <= box.left + 1 && box.left - text.right <= 24 && text.bottom > box.top && text.top < box.bottom;
      return above || before ? [] : [`${describe1(label)}: ${Math.round(box.left - text.right)} px left, ${Math.round(box.top - text.bottom)} px above`];
    });
    expect(loose).toEqual([]);
    // Fields side by side in a row (Invite a person) share one line for their
    // labels and one for their controls.
    const rows = new Map<Element, HTMLElement[]>();
    for (const field of [...document.querySelectorAll<HTMLElement>(".field")].filter(visible)) {
      rows.set(field.parentElement!, [...(rows.get(field.parentElement!) ?? []), field]);
    }
    const askew = [...rows.values()].flatMap((fields) => {
      const byRow = fields.filter((f) => fields.some((o) => o !== f && Math.abs(o.getBoundingClientRect().top - f.getBoundingClientRect().top) < f.getBoundingClientRect().height / 2));
      const top = (f: HTMLElement, part: string) => f.querySelector(part)!.getBoundingClientRect().top;
      return byRow.flatMap((f) =>
        byRow
          .filter((o) => o !== f && Math.abs(o.getBoundingClientRect().top - f.getBoundingClientRect().top) < f.getBoundingClientRect().height / 2)
          .filter((o) => Math.abs(top(o, "label") - top(f, "label")) > 1 || Math.abs(top(o, "input, select, textarea") - top(f, "input, select, textarea")) > 1)
          .map((o) => `${describe1(f)} / ${describe1(o)}`),
      );
    });
    expect(askew).toEqual([]);
    // Every text control looks like the others (email and url included), and a
    // radio or checkbox takes the brand's primary color, not the browser's blue.
    const looks = [...document.querySelectorAll<HTMLElement>("input, textarea")].filter(visible).flatMap((control) => {
      const style = getComputedStyle(control);
      if (control.matches("[type=radio], [type=checkbox]")) {
        const primary = getComputedStyle(document.documentElement).getPropertyValue("--primary").trim();
        return style.accentColor === "auto" || primary === "" ? [`${describe1(control)}: accent ${style.accentColor}`] : [];
      }
      return style.borderTopStyle === "solid" && style.borderTopLeftRadius === "8px" ? [] : [`${describe1(control)}: unstyled`];
    });
    expect(looks).toEqual([]);
  });
});
