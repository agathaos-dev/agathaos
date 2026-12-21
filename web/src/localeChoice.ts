// The language chosen in Settings, Appearance (P15.17): one of the app's locales,
// kept per browser like the theme (theme.ts); none chosen means the browser's.

import { LOCALES, type Locale } from "./i18n";

const KEY = "agatha.locale";

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null; // storage blocked: the choice lasts until the page closes
  }
}

export function storedLocale(): Locale | null {
  const value = storage()?.getItem(KEY) ?? null;
  return LOCALES.find((locale) => locale === value) ?? null;
}

export function chooseLocale(choice: Locale | null): void {
  try {
    if (choice === null) {
      storage()?.removeItem(KEY);
    } else {
      storage()?.setItem(KEY, choice);
    }
  } catch {
    // quota or privacy mode: the choice lasts until the page closes
  }
}
