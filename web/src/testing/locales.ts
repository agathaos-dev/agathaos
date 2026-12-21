// Every test reads every language at once, as the app does once a chunk loaded
// (i18n.ts, `loadLocale`).
import { loadLocale } from "../i18n";

await Promise.all([loadLocale("es"), loadLocale("pt-BR")]);
