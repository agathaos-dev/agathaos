// Navigation inside one document (nav.ts), in a real browser: Inbox → Board → a
// task → back keeps the same document (a marker set on `window` survives, which
// a page load would clear), the sidebar never leaves the DOM, the new page's
// heading takes the focus, and back restores where the Board was scrolled.
// Create, at the top of the sidebar (P15.25), opens its page the same way.

import { waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { userEvent } from "vitest/browser";

import { close, open } from "./harness";
import { TEAM } from "./fixtures";
import { VIEWS, type Routes } from "./views";

// The project the Board shows is the one chosen last in this browser (P15.25).
beforeEach(() => window.localStorage.setItem("agatha.project", TEAM));
afterEach(() => {
  window.localStorage.removeItem("agatha.project");
  close();
});

const view = (name: string) => {
  const found = VIEWS.find((v) => v.name === name);
  if (found === undefined) {
    throw new Error(`no view named ${name}`);
  }
  return found;
};

it("goes Inbox → Board → a task → back in one document, the sidebar always shown", async () => {
  // The full inbox last: each view also answers the empty one.
  const routes: Routes = { ...view("board").routes, ...view("task").routes, ...view("inbox, full").routes };
  await open({ ...view("inbox, full"), routes }, "ours-light");
  const marker = window as unknown as { agathaMarker?: string };
  marker.agathaMarker = "one document";
  const sidebar = document.querySelector('[data-testid="sidebar"]');
  expect(sidebar).not.toBeNull();
  // Every frame from here on has the sidebar.
  let lost = false;
  const watch = new MutationObserver(() => {
    lost ||= !document.body.contains(sidebar);
  });
  watch.observe(document.body, { childList: true, subtree: true });

  await userEvent.click(document.querySelector<HTMLElement>("#sidebar-nav a[href='/board']")!);
  await waitFor(() => expect(document.body.textContent).toContain("Runbook"));
  expect(window.location.pathname).toBe("/board");
  await waitFor(() => expect(document.activeElement?.tagName).toBe("H1"));

  // The fixture Board fits the viewport: room to scroll, outside the app.
  const room = document.createElement("div");
  room.style.height = "3000px";
  document.body.append(room);
  window.scrollTo(0, 200);
  const scrolled = window.scrollY;
  expect(scrolled).toBeGreaterThan(0);
  const card = [...document.querySelectorAll<HTMLAnchorElement>("main a")].find((a) => a.textContent === "Task view");
  await userEvent.click(card!);
  await waitFor(() => expect(document.body.textContent).toContain("Built the timeline"));
  expect(window.location.pathname).toMatch(/^\/t\/.+\/tasks\//);

  window.history.back();
  await waitFor(() => expect(window.location.pathname).toBe("/board"));
  await waitFor(() => expect(document.body.textContent).toContain("Runbook"));
  await waitFor(() => expect(window.scrollY).toBe(scrolled));

  await userEvent.click(document.querySelector<HTMLElement>("#sidebar-nav [data-testid=side-create]")!);
  await waitFor(() => expect(document.body.textContent).toContain("The why: a goal"));
  expect(window.location.pathname).toBe("/create");

  watch.disconnect();
  room.remove();
  expect(lost).toBe(false);
  expect(marker.agathaMarker).toBe("one document");
});
