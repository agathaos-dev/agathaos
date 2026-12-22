// The theme: the system's (prefers-color-scheme, between ours in papel and ours in
// berenjena de noche) unless the person chose a look, a choice kept per browser.
// tokens.css reads it from data-theme on <html>.

/** The eight themes with personality (decision 0181). Only ours keeps the brand's
 * colors and font; the names stay in English in every locale (brand jokes). */
export const THEMES = ["ours", "corporate", "hacker3000", "sunset", "abyss", "grass", "synthwave", "contrast"] as const;

export type Theme = (typeof THEMES)[number];

/** Each theme's name, the same in every locale; its tagline is translated (look.*). */
export const THEME_NAMES: Readonly<Record<Theme, string>> = {
  ours: "Cool design by ourselves",
  corporate: "Corporate bored",
  hacker3000: "Hacker3000",
  sunset: "Melancholic poetic sunset",
  abyss: "Deep work abyss",
  grass: "Touch grass",
  synthwave: "Synthwave overtime",
  contrast: "No-excuses contrast",
};

/** What data-theme takes: ours in light (papel) or dark (berenjena de noche), and
 * the seven others. */
export const LOOKS = ["ours-light", "ours-dark", ...THEMES.filter((theme) => theme !== "ours")] as const;

export type Look = "ours-light" | "ours-dark" | Exclude<Theme, "ours">;

export type ThemeChoice = "system" | Look;

export const THEME_CHOICES: readonly ThemeChoice[] = ["system", ...(LOOKS as readonly Look[])];

/** The theme a choice draws with: "system" is ours, light or dark as the system is. */
export function themeOf(choice: ThemeChoice): Theme {
  return choice === "system" || choice === "ours-light" || choice === "ours-dark" ? "ours" : choice;
}

/** The ids of an earlier version, kept by browsers that chose one, and the look each became. */
export const MIGRATED: Readonly<Record<string, Look>> = {
  light: "ours-light",
  dark: "ours-dark",
  mustard: "synthwave",
  terminal: "hacker3000",
  ocean: "abyss",
  forest: "grass",
};

// Each theme's fonts, loaded only once the theme is drawn: bundled with the app
// (no request leaves the origin), Latin and Latin Extended only (en, es, pt-BR).
// Ours, corporate and contrast need none beyond Atkinson (main.tsx) or the system's.
const FONTS: Partial<Record<Theme, () => Promise<unknown>>> = {
  hacker3000: () =>
    Promise.all([
      import("@fontsource/jetbrains-mono/latin-ext-400.css"),
      import("@fontsource/jetbrains-mono/latin-400.css"),
      import("@fontsource/jetbrains-mono/latin-ext-700.css"),
      import("@fontsource/jetbrains-mono/latin-700.css"),
    ]),
  sunset: () =>
    Promise.all([
      import("@fontsource/fraunces/latin-ext-700-italic.css"),
      import("@fontsource/fraunces/latin-700-italic.css"),
    ]),
  abyss: () =>
    Promise.all([
      import("@fontsource/inter/latin-ext-400.css"),
      import("@fontsource/inter/latin-400.css"),
      import("@fontsource/inter/latin-ext-700.css"),
      import("@fontsource/inter/latin-700.css"),
    ]),
  grass: () =>
    Promise.all([
      import("@fontsource/nunito/latin-ext-400.css"),
      import("@fontsource/nunito/latin-400.css"),
      import("@fontsource/nunito/latin-ext-700.css"),
      import("@fontsource/nunito/latin-700.css"),
    ]),
  synthwave: () =>
    Promise.all([
      import("@fontsource/space-grotesk/latin-ext-400.css"),
      import("@fontsource/space-grotesk/latin-400.css"),
      import("@fontsource/space-grotesk/latin-ext-700.css"),
      import("@fontsource/space-grotesk/latin-700.css"),
    ]),
};

const loaded = new Set<Theme>();

/** Loads a theme's fonts once; a theme without its own resolves at once. */
export function loadThemeFonts(theme: Theme): Promise<unknown> {
  const load = FONTS[theme];
  if (load === undefined || loaded.has(theme)) {
    return Promise.resolve();
  }
  loaded.add(theme);
  return load().catch(() => {
    loaded.delete(theme); // the fallback font stays; a later choice tries again
  });
}

const KEY = "agatha.theme";

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null; // storage blocked: the choice lasts until the page closes
  }
}

function isLook(value: string | null | undefined): value is Look {
  return (LOOKS as readonly string[]).includes(value ?? "");
}

/** The stored choice; an id of an earlier version becomes its new look and is stored again. */
export function storedTheme(): ThemeChoice {
  const value = storage()?.getItem(KEY);
  if (isLook(value)) {
    return value;
  }
  const migrated = value === null || value === undefined ? undefined : MIGRATED[value];
  if (migrated === undefined) {
    return "system";
  }
  try {
    storage()?.setItem(KEY, migrated);
  } catch {
    // quota or privacy mode: migrate again on the next load
  }
  return migrated;
}

export function applyTheme(choice: ThemeChoice): void {
  const root = document.documentElement;
  if (choice === "system") {
    root.removeAttribute("data-theme");
  } else {
    root.setAttribute("data-theme", choice);
  }
  void loadThemeFonts(themeOf(choice));
}

export function chooseTheme(choice: ThemeChoice): void {
  try {
    if (choice === "system") {
      storage()?.removeItem(KEY);
    } else {
      storage()?.setItem(KEY, choice);
    }
  } catch {
    // quota or privacy mode: apply it for this page only
  }
  applyTheme(choice);
}
