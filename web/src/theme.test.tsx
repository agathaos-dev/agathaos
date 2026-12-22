// @vitest-environment happy-dom
import { cleanup } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import styles from "./styles.css?raw";
import themeSource from "./theme.ts?raw";
import { LOOKS, MIGRATED, THEMES, THEME_CHOICES, THEME_NAMES, applyTheme, chooseTheme, storedTheme, themeOf } from "./theme";
import tokens from "./tokens.css?raw";

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});

describe("the eight themes with personality (decision 0181)", () => {
  it("offers ours as the system is, always light and always dark, then the seven others", () => {
    expect(THEMES).toEqual(["ours", "corporate", "hacker3000", "sunset", "abyss", "grass", "synthwave", "contrast"]);
    expect(THEME_CHOICES).toEqual([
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
    expect(Object.values(THEME_NAMES)).toEqual([
      "Cool design by ourselves",
      "Corporate bored",
      "Hacker3000",
      "Melancholic poetic sunset",
      "Deep work abyss",
      "Touch grass",
      "Synthwave overtime",
      "No-excuses contrast",
    ]);
  });

  it("defaults to ours, following the system between papel and berenjena de noche", () => {
    expect(storedTheme()).toBe("system");
    expect(themeOf(storedTheme())).toBe("ours");
    applyTheme(storedTheme());
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
    // Papel by default (:root), berenjena de noche when the system is dark, and
    // that rule never applies once a look is chosen. Corporate is never a default.
    expect(tokens).toContain(':root,\n[data-theme="ours-light"] {');
    expect(tokens).toContain("@media (prefers-color-scheme: dark) {\n  :root:not([data-theme]) {");
    expect(themeOf("ours-light")).toBe("ours");
    expect(themeOf("ours-dark")).toBe("ours");
  });

  it.each(LOOKS)("applies %s at once and keeps it across page loads", (id) => {
    chooseTheme(id);
    expect(document.documentElement.getAttribute("data-theme")).toBe(id);
    expect(window.localStorage.getItem("agatha.theme")).toBe(id);
    // A new page load (main.tsx): the stored choice before the first render.
    document.documentElement.removeAttribute("data-theme");
    applyTheme(storedTheme());
    expect(document.documentElement.getAttribute("data-theme")).toBe(id);
    expect(tokens).toContain(`[data-theme="${id}"] {`);
  });

  it.each([
    ["light", "ours-light"],
    ["dark", "ours-dark"],
    ["mustard", "synthwave"],
    ["terminal", "hacker3000"],
    ["ocean", "abyss"],
    ["forest", "grass"],
    ["sunset", "sunset"],
    ["contrast", "contrast"],
  ])("migrates the stored id %s of an earlier version to %s, and stores it", (old, look) => {
    window.localStorage.setItem("agatha.theme", old);
    expect(storedTheme()).toBe(look);
    expect(window.localStorage.getItem("agatha.theme")).toBe(look);
    applyTheme(storedTheme());
    expect(document.documentElement.getAttribute("data-theme")).toBe(look);
  });

  it("migrates every old id, and no old id is a look of its own any more", () => {
    expect(Object.keys(MIGRATED).sort()).toEqual(["dark", "forest", "light", "mustard", "ocean", "terminal"]);
    for (const old of ["light", "dark", "mustard", "terminal", "ocean", "forest"]) {
      expect(tokens).not.toContain(`[data-theme="${old}"]`);
      expect(styles).not.toContain(`[data-theme="${old}"]`);
    }
  });

  it("follows prefers-color-scheme for system: no data-theme, so only the system rule applies", () => {
    chooseTheme("abyss");
    chooseTheme("system");
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
    expect(storedTheme()).toBe("system");
    expect(window.localStorage.getItem("agatha.theme")).toBeNull();
  });

  it("ignores a stored value that is no theme", () => {
    window.localStorage.setItem("agatha.theme", "neon");
    expect(storedTheme()).toBe("system");
    window.localStorage.setItem("agatha.theme", "ours");
    expect(storedTheme()).toBe("system");
  });

  it("draws the Hacker3000 cursor after the page title, and not under reduced motion", () => {
    const rule = ':root[data-theme="hacker3000"] main h1::after {';
    const blink = styles.slice(styles.indexOf(rule), styles.indexOf("}", styles.indexOf(rule)));
    expect(blink).toMatch(/animation: cursor-blink/);
    expect(blink).toMatch(/content: "[^"]+" \/ "";/);
    const reduced = /@media \(prefers-reduced-motion: reduce\) \{\s*:root\[data-theme="hacker3000"\] main h1::after \{\s*content: none;/;
    expect(styles).toMatch(reduced);
  });
});

describe("theme fonts", () => {
  it("are bundled packages, Latin and Latin Extended only, never another origin", () => {
    const imports = [...themeSource.matchAll(/import\("([^"]+)"\)/g)].map((m) => m[1]!);
    expect(imports.length).toBeGreaterThan(0);
    for (const path of imports) {
      expect(path).toMatch(/^@fontsource\/(jetbrains-mono|fraunces|inter|nunito|space-grotesk)\/latin(-ext)?-\d{3}(-italic)?\.css$/);
    }
    expect(themeSource).not.toMatch(/https?:\/\//);
  });

  it("point only at files shipped with the app, swapped in when they arrive", async () => {
    const imports = [...themeSource.matchAll(/import\("([^"]+)"\)/g)].map((m) => m[1]!);
    for (const path of imports) {
      const css = ((await import(/* @vite-ignore */ `${path}?raw`)) as { default: string }).default;
      expect(css, path).toContain("font-display: swap;");
      const urls = [...css.matchAll(/url\(([^)]+)\)/g)].map((m) => m[1]!);
      expect(urls.length, path).toBeGreaterThan(0);
      expect(urls.every((url) => url.startsWith("./files/")), path).toBe(true);
    }
  });

  it("are loaded by a theme only: none at start, each theme's when it is chosen", () => {
    // main.tsx imports Atkinson only; the others come from theme.ts's loaders.
    for (const family of ["jetbrains-mono", "fraunces", "inter", "nunito", "space-grotesk"]) {
      expect(themeSource).toContain(`@fontsource/${family}/`);
      expect(themeSource).not.toMatch(new RegExp(`^import [^(]*@fontsource/${family}`, "m"));
    }
  });
});
