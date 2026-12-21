import { playwright } from "@vitest/browser-playwright";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The accessibility checks (a11y/README.md): every view of the app, rendered in
// headless Chromium with the real style sheets, checked by axe-core at WCAG 2.2 AA
// in both themes, and walked by keyboard. `pnpm test:a11y`; `pnpm test` stays in
// Node and happy-dom.
export default defineConfig({
  plugins: [react()],
  define: { "import.meta.env.VITE_AGATHA_SCREENS": JSON.stringify(process.env.AGATHA_SCREENS ?? "") },
  test: {
    setupFiles: ["src/testing/locales.ts"],
    // AGATHA_SCREENS=<folder> takes the screenshots instead (a11y/screens.shot.tsx).
    include: process.env.AGATHA_SCREENS ? ["a11y/screens.shot.tsx"] : ["a11y/**/*.a11y.tsx"],
    browser: {
      enabled: true,
      provider: playwright(),
      headless: true,
      instances: [{ browser: "chromium", viewport: { width: 1280, height: 900 } }],
    },
  },
});
