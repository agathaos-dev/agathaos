// Screenshots of every view for a pull request a person reviews by eye, not a
// check: `AGATHA_SCREENS=<folder> pnpm test:a11y` writes them to
// web/.screens/<folder>/ (ignored by git). Every view in papel and berenjena de
// noche at 1280 px, the board and the full inbox also at 768 and 375 px; the
// inbox, the board and the task page in every look (decision 0181).

import { afterEach, describe, it } from "vitest";
import { page } from "vitest/browser";

import { THEMES, close, open } from "./harness";
import { VIEWS } from "./views";

afterEach(close);

const FOLDER = import.meta.env.VITE_AGATHA_SCREENS as string;
const NARROW = ["task", "board", "board, 36 tasks", "board, grouped by initiative", "inbox, full", "team", "settings, adding a server", "work, next and queue"];

const EVERY_THEME = ["inbox, full", "board", "task"];

const shots = VIEWS.flatMap((view) =>
  [1280, ...(NARROW.includes(view.name) ? [768, 375] : [])].flatMap((width) =>
    THEMES.filter((theme) => (width === 1280 && EVERY_THEME.includes(view.name)) || theme === "ours-light" || theme === "ours-dark").map(
      (theme) => ({ view, width, theme }),
    ),
  ),
);

describe("screenshots", () => {
  it.each(shots.map((s) => [`${s.view.name} ${s.width} ${s.theme}`, s] as const))("%s", async (_, { view, width, theme }) => {
    await page.viewport(width, 900);
    await open(view, theme);
    const name = `${view.name.replace(/[^a-z0-9]+/g, "-")}-${width}-${theme}.jpg`;
    // The whole page: the frame grows to the page's height before the shot.
    await page.viewport(width, Math.max(600, document.documentElement.scrollHeight));
    await new Promise((done) => requestAnimationFrame(() => done(null)));
    await page.screenshot({
      path: `../.screens/${FOLDER}/${name}`,
      type: "jpeg",
      quality: 80,
    } as never);
    // On a phone, the sidebar's menu open as well (P15.17).
    const toggle = document.querySelector<HTMLButtonElement>(".sidebar-toggle");
    if (width === 375 && toggle !== null) {
      await page.viewport(width, 900);
      toggle.click();
      await new Promise((done) => requestAnimationFrame(() => done(null)));
      await page.screenshot({ path: `../.screens/${FOLDER}/${name.replace(".jpg", "-menu.jpg")}`, type: "jpeg", quality: 80 } as never);
    }
  });
});
