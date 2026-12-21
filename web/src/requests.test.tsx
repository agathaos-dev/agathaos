// @vitest-environment happy-dom
// How many requests the app makes (performance task d96698db): loading Inbox,
// Board, Sign and Settings, and moving between them. The node's info once per
// session load, no endpoint asked twice while its answer is fresh, and the
// sidebar reads nothing again on a page change (api.ts keeps reads, refresh.ts).
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App, forgetSessions } from "./App";
import { navigate } from "./nav";
import { PEOPLE, membersView } from "./testing/technical";

const TEAM = "tm_acme";
const INFO = { node: "n_x", version: "0.1.0", teams: [TEAM], persons: { [TEAM]: "p_luis" }, web: true, hosted: null, signed_in: true };

const ANSWERS: Record<string, unknown> = {
  "/api": INFO,
  "/api/onboarding": { hosted: false, steps: [], current: null },
  [`/api/t/${TEAM}/members`]: membersView(TEAM, PEOPLE),
  [`/api/t/${TEAM}/board`]: { at: null, initiatives: [], actions: [] },
  [`/api/t/${TEAM}/inbox/p_luis`]: { items: [], registrations: [] },
  "/api/drafts": { drafts: [] },
  "/api/account/sessions": { sessions: [] },
};

function node() {
  return vi.fn(async (input: RequestInfo | URL) => {
    const answer = ANSWERS[String(input)];
    return answer === undefined ? Response.json({ detail: "not here" }, { status: 404 }) : Response.json(answer);
  });
}

type Node = ReturnType<typeof node>;

const paths = (fetcher: Node) => fetcher.mock.calls.map(([input]) => String(input));

function counts(list: string[]): Record<string, number> {
  const found: Record<string, number> = {};
  for (const path of list) {
    found[path] = (found[path] ?? 0) + 1;
  }
  return found;
}

// Until the app asked nothing new for a while.
async function settle(fetcher: Node): Promise<void> {
  let seen = -1;
  while (seen !== fetcher.mock.calls.length) {
    seen = fetcher.mock.calls.length;
    await act(() => new Promise((resolve) => setTimeout(resolve, 60)));
  }
}

async function open(path: string): Promise<Node> {
  const fetcher = node();
  vi.stubGlobal("fetch", fetcher);
  window.history.replaceState(null, "", path);
  render(<App />);
  await screen.findByTestId("sidebar");
  await settle(fetcher);
  return fetcher;
}

beforeEach(() => {
  forgetSessions();
  window.localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("requests of the web app", () => {
  for (const page of ["/", "/board", "/sign", "/settings/account"]) {
    it(`loads ${page} with one /api and no endpoint twice`, async () => {
      const fetcher = await open(page);
      const asked = counts(paths(fetcher));
      expect(asked["/api"]).toBe(1);
      expect(Object.entries(asked).filter(([, n]) => n > 1)).toEqual([]);
    });
  }

  it("asks nothing again moving between Inbox, Board, Sign and Settings", async () => {
    const fetcher = await open("/");
    const loaded = paths(fetcher).length;
    for (const page of ["/board", "/sign", "/settings/account", "/", "/board"]) {
      await act(async () => navigate(page));
      await settle(fetcher);
    }
    const asked = counts(paths(fetcher));
    expect(asked["/api"]).toBe(1);
    expect(Object.entries(asked).filter(([, n]) => n > 1)).toEqual([]);
    // Only what a page reads that no page before it read: its own data, once.
    const later = paths(fetcher).slice(loaded);
    expect(later.sort()).toEqual(["/api/account/sessions", "/api/drafts", "/api/login/providers"]);
  });

  it("reads Appearance without asking the node for members", async () => {
    const fetcher = await open("/settings/appearance");
    // The sidebar reads the members view (Team in Settings shows to an admin);
    // the page itself asks nothing more.
    expect(counts(paths(fetcher))[`/api/t/${TEAM}/members`]).toBe(1);
  });
});
