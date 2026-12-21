import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // tokens.test.ts reads the style sheets as text (?raw), which vitest empties
  // otherwise. Every test starts with the Spanish and Portuguese chunks loaded.
  test: { css: true, setupFiles: ["src/testing/locales.ts"] },
});
