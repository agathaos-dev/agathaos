import { describe, expect, it } from "vitest";

import mono from "@fontsource/atkinson-hyperlegible-mono/400.css?raw";
import textRegular from "@fontsource/atkinson-hyperlegible-next/400.css?raw";
import textBold from "@fontsource/atkinson-hyperlegible-next/700.css?raw";

import { LOOKS, type Look } from "./theme";
import tokens from "./tokens.css?raw";

// Every source of the app, as text (tests excluded: their fixtures hold no color).
const sources = import.meta.glob<string>(["./**/*.{ts,tsx,css}", "../index.html", "!./**/*.test.{ts,tsx}"], {
  query: "?raw",
  import: "default",
  eager: true,
});

const HEX = /#[0-9a-fA-F]{3,8}\b/g;

/** The custom properties of the first rule whose selector matches, var() resolved later. */
function block(selector: string): Record<string, string> {
  const start = tokens.indexOf(`${selector} {`);
  expect(start, selector).toBeGreaterThanOrEqual(0);
  const body = tokens.slice(start + selector.length + 2, tokens.indexOf("\n}", start));
  const values: Record<string, string> = {};
  for (const match of body.matchAll(/(--[\w-]+):\s*([^;]+);/g)) {
    values[match[1]!] = match[2]!.trim();
  }
  return values;
}

// The brand values, type and spacing, then ours' fonts and shapes, then papel's
// semantic tokens: on <html> all apply, as in the browser.
const shapes = block("[data-theme]");
const base = { ...block(":root"), ...shapes, ...block('[data-theme="ours-light"]') };
const darkManual = block('[data-theme="ours-dark"]');
const darkSystem = block("  :root:not([data-theme])");
// Each look's own block; a token it does not set falls back to ours' in papel.
const themes = Object.fromEntries(LOOKS.map((id) => [id, id === "ours-light" ? base : block(`[data-theme="${id}"]`)])) as Record<
  Look,
  Record<string, string>
>;

function resolve(theme: Record<string, string>, name: string): string {
  const value = theme[name] ?? base[name];
  expect(value, name).toBeDefined();
  const ref = /^var\((--[\w-]+)\)$/.exec(value!);
  return ref === null ? value!.toLowerCase() : resolve(theme, ref[1]!);
}

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r, g, b] = channels.map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
}

/** The hue (degrees) and saturation (0 to 1) of a color, as HSL gives them. */
function hsl(hex: string): { hue: number; saturation: number } {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as [number, number, number];
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const delta = max - min;
  if (delta === 0) {
    return { hue: 0, saturation: 0 };
  }
  const lightness = (max + min) / 2;
  const saturation = delta / (1 - Math.abs(2 * lightness - 1));
  const sector = max === r ? ((g - b) / delta + 6) % 6 : max === g ? (b - r) / delta + 2 : (r - g) / delta + 4;
  return { hue: sector * 60, saturation };
}

function hueDistance(a: number, b: number): number {
  const d = Math.abs(a - b) % 360;
  return Math.min(d, 360 - d);
}

/** The colors a background is drawn with: one, or every stop of a gradient. */
function fills(value: string): string[] {
  return value.startsWith("#") ? [value] : [...value.matchAll(HEX)].map((m) => m[0].toLowerCase());
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
}

// Text on the backgrounds it is drawn on, at 4.5:1 (WCAG 2.2 AA, normal text).
const TEXT: [string, string][] = [
  ["--text", "--bg"],
  ["--text", "--surface"],
  ["--muted", "--bg"],
  ["--muted", "--surface"],
  ["--accent", "--bg"],
  ["--accent", "--surface"],
  ["--body", "--surface"],
  ["--primary-text", "--primary-fill"],
  // Create, at the top of the sidebar: the bar's color on its accent.
  ["--nav-bg", "--nav-active"],
  ["--accent-text", "--accent"],
  ["--secondary-text", "--surface"],
  ["--chip", "--chip-bg"],
  ["--signal-on", "--signal"],
  ["--signal-text", "--bg"],
  ["--signal-text", "--surface"],
  ["--ok", "--bg"],
  ["--ok", "--surface"],
  ["--ok", "--ok-bg"],
  ["--error", "--bg"],
  ["--error", "--surface"],
  ["--error", "--error-bg"],
  ["--danger-text", "--danger"],
  // The navigation bar: dark in every theme, and checked against every stop of
  // its fill when that is a gradient (sunset).
  ["--nav-text", "--nav-bg"],
  ["--nav-active", "--nav-bg"],
  ["--logo-name", "--nav-bg"],
  ["--logo-os", "--nav-bg"],
];

// Large text, icons and component boundaries, at 3:1.
const GRAPHICS: [string, string][] = [
  ["--field-border", "--bg"],
  ["--field-border", "--surface"],
  ["--focus", "--bg"],
  ["--focus", "--surface"],
  ["--nav-focus", "--nav-bg"],
  ["--mark", "--nav-bg"],
];
// Not checked: a mostaza badge on papel (1.7:1). Its tinta text (9.4:1) carries
// the meaning and the badge needs no visible boundary (WCAG 1.4.11). Neither do
// buttons, which their label identifies: their border (--control-border, 1.5:1
// and 1.9:1) is the brandbook's, while the fields' (--field-border) is darkened
// or lightened to 3:1. Nor the navigation bar's line in dark (--nav-border),
// which only sets the bar above the page.

describe("design tokens", () => {
  it("hold every color: no hex value outside tokens.css", () => {
    const found = Object.entries(sources)
      .filter(([path]) => !path.endsWith("/tokens.css"))
      .flatMap(([path, text]) => [...text.matchAll(HEX)].map((m) => `${path}: ${m[0]}`));
    expect(Object.keys(sources).length).toBeGreaterThan(20);
    expect(found).toEqual([]);
  });

  it("hold the brand values of the brandbook", () => {
    expect(base).toMatchObject({
      "--berenjena": "#3c1e40",
      "--mostaza": "#e3b23c",
      "--ciruela": "#7a5a7e",
      "--papel": "#f6f1e7",
      "--tinta": "#1e0f20",
      "--linea": "#e3dcd0",
      "--senal": "#e3b23c",
      "--mostaza-texto": "#7e5a0a",
      "--exito": "#2a7354",
      "--error-brand": "#b3261e",
    });
    expect(base["--gradient"]).toContain("#26122a 0%, #5b2b5e 55%, #8e4e6e 100%");
  });

  it("give the dark theme the same values from the system preference and the switch", () => {
    expect(darkSystem).toEqual(darkManual);
  });

  it("follow the system preference only while no theme is chosen", () => {
    // Under a dark system, a chosen theme takes none of berenjena de noche's values.
    expect(tokens).toContain("@media (prefers-color-scheme: dark) {\n  :root:not([data-theme]) {");
    expect(tokens).not.toMatch(/:not\(\[data-theme="/);
  });

  it("give each theme every semantic token; ours keeps the brandbook's logo", () => {
    const semantic = Object.keys(block('[data-theme="ours-light"]')).filter((name) => !["--logo-name", "--logo-os", "--mark"].includes(name));
    for (const id of LOOKS.filter((theme) => theme !== "ours-light")) {
      expect(Object.keys(themes[id]).sort(), id).toEqual(expect.arrayContaining(semantic.sort()));
    }
    for (const id of ["ours-light", "ours-dark"] as const) {
      expect([resolve(themes[id], "--logo-name"), resolve(themes[id], "--logo-os"), resolve(themes[id], "--mark")], id).toEqual([
        "#ffffff",
        "#e3b23c",
        "#ffffff",
      ]);
    }
  });

  // The brand's colors (docs/brand/README.md): only ours draws with them.
  const BRAND = ["--berenjena", "--mostaza", "--ciruela", "--papel", "--tinta", "--linea", "--senal", "--mostaza-texto"].map((name) =>
    base[name]!.toLowerCase(),
  );
  const OTHERS = LOOKS.filter((id) => id !== "ours-light" && id !== "ours-dark");

  it.each(OTHERS)("%s: the primary button, Create and the logo take no brand color", (id) => {
    const theme = themes[id];
    const drawn = ["--primary", "--primary-fill", "--primary-text", "--nav-active", "--logo-name", "--logo-os", "--mark"];
    for (const name of drawn) {
      expect(BRAND, `${id} ${name}`).not.toContain(resolve(theme, name));
    }
    // The logo's "OS" and Create are the sidebar's accent.
    expect(resolve(theme, "--logo-os")).toBe(resolve(theme, "--nav-active"));
  });

  it.each(OTHERS)("%s: no token resolves to a brand color, the attention amber included", (id) => {
    const theme = themes[id];
    const leaks = Object.keys(theme)
      .filter((name) => !name.startsWith("--font") && !name.startsWith("--radius"))
      .flatMap((name) => fills(resolve(theme, name)).filter((color) => BRAND.includes(color)).map((color) => `${name}: ${color}`));
    expect(leaks).toEqual([]);
  });

  it.each(LOOKS)("%s: an amber still means attention and red an error, each its own hue", (id) => {
    const theme = themes[id];
    const signal = hsl(resolve(theme, "--signal"));
    const error = hsl(resolve(theme, "--error"));
    const danger = hsl(resolve(theme, "--danger"));
    expect(signal.hue).toBeGreaterThanOrEqual(35);
    expect(signal.hue).toBeLessThanOrEqual(55);
    for (const red of [error, danger]) {
      expect(hueDistance(red.hue, 0)).toBeLessThanOrEqual(25);
      expect(red.saturation).toBeGreaterThan(0.5);
      expect(hueDistance(red.hue, signal.hue)).toBeGreaterThanOrEqual(25);
    }
    // Nor do the theme's own accents look like an error: a colored accent keeps
    // its distance from red (black or white ones have no hue).
    for (const name of ["--primary", "--accent", "--chip", "--focus", "--nav-active"]) {
      const accent = hsl(resolve(theme, name));
      if (accent.saturation > 0.15) {
        expect(hueDistance(accent.hue, error.hue), `${id} ${name}`).toBeGreaterThanOrEqual(25);
      }
    }
  });

  it("give each theme its own fonts and shapes; only ours keeps the brand's font", () => {
    const font = (id: Look, name: string) => resolve(themes[id], name);
    expect(font("ours-light", "--font-text")).toMatch(/^"atkinson hyperlegible next"/);
    expect(font("ours-dark", "--font-text")).toMatch(/^"atkinson hyperlegible next"/);
    expect(font("corporate", "--font-text")).toBe("arial, helvetica, sans-serif");
    for (const name of ["--font-text", "--font-display", "--font-mono"]) {
      expect(font("hacker3000", name), name).toMatch(/^"jetbrains mono"/);
    }
    expect(font("sunset", "--font-display")).toMatch(/^"fraunces"/);
    expect(font("sunset", "--font-display-style")).toBe("italic");
    expect(font("sunset", "--font-text")).toMatch(/^"atkinson hyperlegible next"/);
    expect(font("abyss", "--font-text")).toMatch(/^"inter"/);
    expect(font("grass", "--font-text")).toMatch(/^"nunito"/);
    expect(font("synthwave", "--font-text")).toMatch(/^"space grotesk"/);
    expect(font("contrast", "--font-text")).toMatch(/^"atkinson hyperlegible next"/);
    // Shapes: square Hacker3000 with outlined buttons, pills at sunset, 2px corporate.
    expect(resolve(themes.hacker3000, "--radius")).toBe("0");
    expect(resolve(themes.hacker3000, "--radius-control")).toBe("0");
    expect(resolve(themes.hacker3000, "--primary-fill")).toBe(resolve(themes.hacker3000, "--surface"));
    expect(resolve(themes.hacker3000, "--caret-shape")).toBe("block");
    expect(resolve(themes.sunset, "--radius-control")).toBe("999px");
    expect(resolve(themes.sunset, "--radius-card")).toBe("16px");
    expect(resolve(themes.corporate, "--radius")).toBe("2px");
    expect(parseInt(resolve(themes.grass, "--radius"))).toBeGreaterThanOrEqual(14);
    expect(parseInt(resolve(themes.grass, "--radius-large"))).toBeLessThanOrEqual(18);
    // No-excuses contrast: larger text, 3px borders, a thick blue focus ring.
    expect(parseFloat(resolve(themes.contrast, "--size-base"))).toBeGreaterThan(100);
    expect(resolve(themes.contrast, "--border-width")).toBe("3px");
    expect(parseFloat(resolve(themes.contrast, "--focus-width"))).toBeGreaterThanOrEqual(3);
    expect(resolve(themes.contrast, "--focus")).toBe("#0047ff");
    expect(resolve(themes.contrast, "--text")).toBe("#000000");
    expect(resolve(themes.contrast, "--bg")).toBe("#ffffff");
    // Ours keeps today's shapes.
    expect([resolve(base, "--radius"), resolve(base, "--radius-large"), resolve(base, "--border-width")]).toEqual(["8px", "12px", "1px"]);
  });

  it("draw the sunset sidebar as a fade from dusk to night", () => {
    expect(resolve(themes.sunset, "--nav-fill")).toMatch(/^linear-gradient\(/);
    const [dusk, night] = fills(resolve(themes.sunset, "--nav-fill")).map(luminance);
    expect(dusk!).toBeGreaterThan(night!);
  });

  it("take the starting palettes Luis approved", () => {
    const pick = (id: Look, names: string[]) => names.map((name) => resolve(themes[id], name));
    expect(pick("corporate", ["--bg", "--nav-bg", "--primary", "--text"])).toEqual(["#f3f4f6", "#1f3a5f", "#2b579a", "#333333"]);
    expect(pick("hacker3000", ["--bg", "--text", "--nav-bg"])).toEqual(["#000000", "#33ff66", "#031a08"]);
    expect(pick("sunset", ["--bg", "--surface", "--primary", "--text"])).toEqual(["#2a1b3d", "#3b2550", "#ffb38a", "#f7e6da"]);
    expect(pick("abyss", ["--bg", "--surface", "--accent", "--text"])).toEqual(["#070d1a", "#0e1a2e", "#4ff0e0", "#dce7f5"]);
    expect(pick("grass", ["--bg", "--primary", "--text"])).toEqual(["#eef3e6", "#3f6b2e", "#1f2a16"]);
    expect(pick("synthwave", ["--bg", "--surface", "--primary", "--accent", "--text"])).toEqual([
      "#1a0b2e",
      "#2a1248",
      "#ff3ea5",
      "#29e7ff",
      "#f5e9ff",
    ]);
  });

  it("take the themes from the brandbook: papel, and berenjena de noche (P15.10)", () => {
    const roles = ["--bg", "--surface", "--line", "--text", "--muted", "--primary", "--primary-text", "--chip", "--chip-bg"];
    expect(roles.map((name) => resolve(base, name))).toEqual([
      "#f6f1e7",
      "#fffcf6",
      "#e3dcd0",
      "#1e0f20",
      "#7a5a7e",
      "#3c1e40",
      "#ffffff",
      "#5b2b5e",
      "#ede6ee",
    ]);
    expect(roles.map((name) => resolve(darkManual, name))).toEqual([
      "#1e0f20",
      "#2a1730",
      "#452a4b",
      "#f6f1e7",
      "#c9b8cc",
      "#e3b23c",
      "#1e0f20",
      "#d9b8dd",
      "#3c1e40",
    ]);
    expect(resolve(darkManual, "--nav-border")).toBe("#4e2d53");
  });

  it("hold no Solarized value", () => {
    for (const solarized of ["#002b36", "#073642", "#586e75", "#657b83", "#839496", "#93a1a1", "#eee8d5", "#fdf6e3"]) {
      expect(tokens.toLowerCase()).not.toContain(solarized);
    }
    expect(tokens.toLowerCase()).not.toContain("solar");
  });

  it("put the navigation bar on berenjena in papel and berenjena de noche, the current page in mostaza", () => {
    for (const theme of [base, darkManual]) {
      expect(resolve(theme, "--nav-bg")).toBe("#3c1e40");
      expect(resolve(theme, "--nav-active")).toBe("#e3b23c");
      expect(resolve(theme, "--logo-os")).toBe("#e3b23c");
    }
  });

  it("space every view on one scale", () => {
    const scale = Object.entries(base).filter(([name]) => name.startsWith("--space-"));
    expect(scale.map(([, value]) => value)).toEqual(["2px", "4px", "8px", "12px", "16px", "24px", "32px", "48px"]);
  });

  it("never use mostaza as text on papel", () => {
    expect(resolve(base, "--signal-text")).toBe("#7e5a0a");
    expect(contrast("#e3b23c", "#f6f1e7")).toBeLessThan(3);
  });

  // Every theme, every pair; a pair on the bar also on each stop of its fill.
  function backgrounds(theme: Record<string, string>, bg: string): string[] {
    return bg === "--nav-bg" ? [resolve(theme, bg), ...fills(resolve(theme, "--nav-fill"))] : [resolve(theme, bg)];
  }

  for (const name of LOOKS) {
    const theme = themes[name];
    // No-excuses contrast reaches AAA (7:1) on text.
    const text = name === "contrast" ? 7 : 4.5;
    it.each(TEXT)(`${name}: %s on %s reaches ${text}:1`, (fg, bg) => {
      for (const color of backgrounds(theme, bg)) {
        expect(contrast(resolve(theme, fg), color), color).toBeGreaterThanOrEqual(text);
      }
    });
    it.each(GRAPHICS)(`${name}: %s on %s reaches 3:1`, (fg, bg) => {
      for (const color of backgrounds(theme, bg)) {
        expect(contrast(resolve(theme, fg), color), color).toBeGreaterThanOrEqual(3);
      }
    });
  }

  it("check every look: ours in light and dark, which alone follow the system, and seven more", () => {
    expect(Object.keys(themes)).toEqual(["ours-light", "ours-dark", "corporate", "hacker3000", "sunset", "abyss", "grass", "synthwave", "contrast"]);
  });
});

describe("spacing", () => {
  // Offsets that are not spacing: the hidden text of screen readers, and a task
  // list's checkbox pulled into the list's indent.
  const OFFSETS = ["-1px", "-1.3rem"];

  it("takes every margin, padding and gap of the style sheet from the scale", () => {
    const styles = sources["./styles.css"]!;
    const loose = [...styles.matchAll(/^\s*((?:margin|padding)(?:-[a-z-]+)?|(?:row-|column-)?gap):\s*([^;]+);/gm)]
      .filter(([, , value]) =>
        value!
          .replace(/calc\(-1 \* var\(--[\w-]+\)\)|var\(--[\w-]+\)/g, "")
          .split(/\s+/)
          .some((part) => part !== "" && part !== "0" && part !== "auto" && !OFFSETS.includes(part)),
      )
      .map(([line]) => line!.trim());
    expect(loose).toEqual([]);
  });
});

describe("fonts", () => {
  it("are bundled with the app: no font or style sheet comes from another origin", () => {
    for (const css of [textRegular, textBold, mono]) {
      expect(css).toContain("url(./files/");
      expect(css).not.toMatch(/url\(\s*["']?(https?:)?\/\//);
    }
    const external = Object.entries(sources).filter(([, text]) => /fonts\.googleapis|@import\s+url\(\s*["']?https?:/.test(text));
    expect(external).toEqual([]);
  });

  it("are the brand's: Atkinson Hyperlegible Next for text, Mono for code and ids", () => {
    expect(base["--font-text"]).toMatch(/^"Atkinson Hyperlegible Next"/);
    expect(base["--font-mono"]).toMatch(/^"Atkinson Hyperlegible Mono"/);
    expect(textRegular).toContain("font-family: 'Atkinson Hyperlegible Next'");
    expect(mono).toContain("font-family: 'Atkinson Hyperlegible Mono'");
  });
});
