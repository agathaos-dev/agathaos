// Opens a view of the app in the test page as main.tsx does (style sheets, fonts,
// theme), with `fetch` answered by the fixture node of the view (views.ts).

import "@fontsource/atkinson-hyperlegible-next/400.css";
import "@fontsource/atkinson-hyperlegible-next/700.css";
import "@fontsource/atkinson-hyperlegible-mono/400.css";
import "../src/tokens.css";
import "../src/styles.css";

import { cleanup, render, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { vi } from "vitest";

import type { App as AppType } from "../src/App";
import { LOOKS, type Look, applyTheme } from "../src/theme";
import type { Answer, Routes, View } from "./views";

// Every view is checked in every look: the eight themes, ours in light and dark
// (decision 0181).
export const THEMES = LOOKS;
export type Theme = Look;

// WCAG 2.0, 2.1 and 2.2 at levels A and AA, as axe-core tags its rules.
export const WCAG_AA = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa"];

function answered(answer: Answer): Response {
  if (typeof answer === "object" && answer !== null && "status" in answer && "body" in answer) {
    const { status, body } = answer as { status: number; body: unknown };
    return Response.json(body, { status });
  }
  return Response.json(answer);
}

// The fixture node: the routes of the view, and the calls it had no answer for.
export function fixtureNode(routes: Routes) {
  const unanswered: string[] = [];
  const state = { asked: 0 };
  const fetcher = async (input: RequestInfo | URL, init?: RequestInit) => {
    state.asked += 1;
    const url = new URL(String(input), window.location.origin);
    const key = `${init?.method ?? "GET"} ${decodeURIComponent(url.pathname)}`;
    const route = routes[key];
    if (route === undefined) {
      unanswered.push(key);
      return Response.json({ detail: "not in the fixture" }, { status: 404 });
    }
    const body = init?.body === undefined ? undefined : (JSON.parse(String(init.body)) as unknown);
    return answered(typeof route === "function" ? (route as (body: unknown) => Answer)(body) : route);
  };
  return { fetcher, unanswered, state };
}

const START = window.location.pathname;
let opened = 0;

export async function open(view: View, theme: Theme, routes: Routes = view.routes) {
  cleanup();
  window.sessionStorage.clear();
  window.history.replaceState(null, "", view.path);
  document.title = "Agatha OS";
  applyTheme(theme);
  const node = fixtureNode(routes);
  vi.stubGlobal("fetch", node.fetcher);
  // A fresh copy of App.tsx for each view, so no module state carries one view into the next.
  opened += 1;
  const { App } = (await import(/* @vite-ignore */ `../src/App.tsx?view=${opened}`)) as { App: typeof AppType };
  render(<App />);
  await waitFor(
    () => {
      if (!document.body.textContent?.includes(view.ready)) {
        throw new Error("not ready");
      }
    },
    { timeout: 5000, onTimeout: () => new Error(`"${view.name}" never showed "${view.ready}"; unanswered: ${node.unanswered.join(", ")}`) },
  );
  await settled(node.state);
  return node;
}

// Until the view stops asking the node (a list some views load after the rest,
// like Settings' invitations) and has drawn what it got.
async function settled(state: { asked: number }) {
  let seen = -1;
  while (seen !== state.asked) {
    seen = state.asked;
    await new Promise((done) => setTimeout(done, 50));
  }
}

export function close() {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", START);
}

// The violations as one readable line each: rule, impact, and the elements.
export function described(results: axe.AxeResults): string[] {
  return results.violations.flatMap((v) =>
    v.nodes.map((n) => `${v.id} (${v.impact ?? "?"}): ${n.target.join(" ")} — ${n.failureSummary?.replace(/\s+/g, " ") ?? v.help}`),
  );
}

export async function check(): Promise<string[]> {
  const results = await axe.run(document, { runOnly: { type: "tag", values: WCAG_AA }, resultTypes: ["violations"] });
  return described(results);
}
