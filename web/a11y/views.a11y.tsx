// P15.7: every view, in every theme (P15.20), has no WCAG 2.2 AA violation axe-core finds,
// never says something by color alone, and stops motion for whoever asks.

import { afterEach, describe, expect, it } from "vitest";

import { THEMES, check, close, open } from "./harness";
import { VIEWS } from "./views";

afterEach(close);

// The colors that carry a meaning (tokens.css): a signal (mostaza), an error or
// a danger (red), success.
const MEANINGFUL = ["--signal", "--signal-text", "--error", "--danger", "--ok"];

function resolved(token: string): string {
  const probe = document.createElement("span");
  probe.style.color = `var(${token})`;
  document.body.append(probe);
  const color = getComputedStyle(probe).color;
  probe.remove();
  return color;
}

// The visible elements painted in a meaningful color. Appearance's theme
// previews are pictures of a theme (aria-hidden): their mostaza dot means nothing.
function meaningful(): HTMLElement[] {
  const colors = new Set(MEANINGFUL.map(resolved));
  return [...document.querySelectorAll<HTMLElement>("main *")].filter((el) => {
    if (el.closest(".swatch-preview") !== null) {
      return false;
    }
    const style = getComputedStyle(el);
    const painted =
      colors.has(style.color) ||
      colors.has(style.backgroundColor) ||
      (colors.has(style.borderLeftColor) && parseFloat(style.borderLeftWidth) > 0) ||
      (colors.has(style.borderTopColor) && parseFloat(style.borderTopWidth) > 0);
    return painted && el.checkVisibility();
  });
}

// Those with nothing to read: no text, no accessible name (WCAG 1.4.1).
function colorOnly(): string[] {
  return meaningful()
    .filter((el) => (el.textContent ?? "").trim() === "" && (el.getAttribute("aria-label") ?? "") === "")
    .map((el) => `${el.tagName.toLowerCase()}.${el.className}`);
}

describe.each(THEMES)("WCAG 2.2 AA, %s theme", (theme) => {
  it.each(VIEWS.map((view) => [view.name, view] as const))("%s", async (_, view) => {
    const node = await open(view, theme);
    expect(await check()).toEqual([]);
    expect(colorOnly()).toEqual([]);
    expect(node.unanswered).toEqual([]);
  });
});

describe("color", () => {
  it("finds the meaningful colors it checks (the full inbox's signals)", async () => {
    await open(VIEWS.find((v) => v.name === "inbox, full")!, "ours-light");
    expect(meaningful().length).toBeGreaterThan(0);
  });
});

describe("motion", () => {
  it("the style sheets stop animations and transitions under prefers-reduced-motion", async () => {
    await open(VIEWS[0]!, "ours-light");
    const rules = [...document.styleSheets].flatMap((sheet) => [...sheet.cssRules]);
    const reduced = rules.filter(
      (rule): rule is CSSMediaRule => rule instanceof CSSMediaRule && rule.conditionText.includes("prefers-reduced-motion: reduce"),
    );
    const text = reduced.map((rule) => rule.cssText).join("\n");
    expect(text).toMatch(/animation-duration: 0\.01ms !important/);
    expect(text).toMatch(/transition-duration: 0\.01ms !important/);
  });

  it("the Hacker3000 theme's cursor blinks after the page title, and is not drawn under reduced motion", async () => {
    await open(VIEWS.find((v) => v.name === "board")!, "hacker3000");
    const title = document.querySelector("main h1")!;
    const cursor = getComputedStyle(title, "::after");
    expect(cursor.animationName).toBe("cursor-blink");
    expect(cursor.content).not.toBe("none");
    expect(getComputedStyle(document.body).fontFamily).toMatch(/^"JetBrains Mono"/);
    const reduced = [...document.styleSheets]
      .flatMap((sheet) => [...sheet.cssRules])
      .filter((rule): rule is CSSMediaRule => rule instanceof CSSMediaRule && rule.conditionText.includes("prefers-reduced-motion: reduce"))
      .flatMap((rule) => [...rule.cssRules])
      .filter((rule): rule is CSSStyleRule => rule instanceof CSSStyleRule && rule.selectorText.includes('[data-theme="hacker3000"] main h1::after'));
    expect(reduced.map((rule) => rule.style.content)).toEqual(["none"]);
  });
});
