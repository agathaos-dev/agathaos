// @vitest-environment happy-dom
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App, forgetSessions } from "./App";

// The node as the app sees it: `/api` answers `info`, with `signed_in` once the
// browser holds the local session's cookie (null: the node does not answer);
// `/api/web/session` redeems `codes` (each once) and signs the browser in; every
// other route answers an empty 404.
const LOCAL = { node: "n_x", version: "0.1.0", teams: ["tm_acme"], persons: { tm_acme: "p_luis" }, web: true, hosted: null };

function node(codes: string[], info: object | null = LOCAL, signedIn = false) {
  const left = new Set(codes);
  let cookie = signedIn;
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = String(input);
    if (path === "/api") {
      return info === null ? Response.json({}, { status: 503 }) : Response.json({ ...info, signed_in: cookie });
    }
    if (path === "/api/web/session") {
      const { code } = JSON.parse(String(init?.body)) as { code: string };
      if (left.delete(code)) {
        cookie = true;
        return Response.json({ signed_in: true, expires_in: 2592000 });
      }
      return Response.json({ detail: "this link was used already or has expired" }, { status: 401 });
    }
    return Response.json({}, { status: 404 });
  });
}

const exchanged = (fetcher: ReturnType<typeof node>) =>
  fetcher.mock.calls.filter(([input]) => String(input) === "/api/web/session").length;

beforeEach(() => {
  forgetSessions();
  window.sessionStorage.clear();
  window.history.replaceState(null, "", "/");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("App, entering the local node once (decision ec1fecee)", () => {
  it("offers the command that signs this browser in when it holds no session", async () => {
    vi.stubGlobal("fetch", node([]));
    window.history.replaceState(null, "", "/t/tm_acme/tasks/sha256%3Aab");
    render(<App />);
    const auth = await screen.findByTestId("auth");
    expect(auth.textContent).toMatch(/Run agatha open once on this computer/);
    expect(auth.textContent).toMatch(/30 days/);
    expect(auth.textContent).not.toMatch(/already used/);
    expect(within(auth).getByText("agatha open sha256:ab --project tm_acme")).toBeTruthy();
  });

  it("exchanges the entry code once, then needs no link in another tab", async () => {
    const fetcher = node(["once"]);
    vi.stubGlobal("fetch", fetcher);
    window.history.replaceState(null, "", "/#s=once");
    render(<App />);
    expect(await screen.findByRole("link", { name: /inbox/i })).toBeTruthy();
    expect(window.location.hash).toBe("");
    expect(exchanged(fetcher)).toBe(1);
    // The page never holds a token: the node set an HttpOnly cookie.
    expect(window.sessionStorage.length).toBe(0);
    const headers = fetcher.mock.calls.map(([, init]) => (init?.headers ?? {}) as Record<string, string>);
    expect(headers.every((h) => h.Authorization === undefined)).toBe(true);
  });

  it("skips the exchange when this browser is signed in already", async () => {
    const fetcher = node(["spare"], LOCAL, true);
    vi.stubGlobal("fetch", fetcher);
    window.history.replaceState(null, "", "/board#s=spare");
    render(<App />);
    expect(await screen.findByRole("link", { name: /inbox/i })).toBeTruthy();
    expect(exchanged(fetcher)).toBe(0);
    expect(window.location.hash).toBe("");
  });

  it("says when a link was used already, with the command for a new one", async () => {
    vi.stubGlobal("fetch", node([]));
    window.history.replaceState(null, "", "/#s=used");
    render(<App />);
    const auth = await screen.findByTestId("auth");
    expect(auth.textContent).toMatch(/already used or has expired/);
    expect(within(auth).getByRole("button", { name: "Copy agatha inbox" })).toBeTruthy();
  });

  it("redeems a link once when the effect runs twice (StrictMode)", async () => {
    const fetcher = node(["strict"]);
    vi.stubGlobal("fetch", fetcher);
    window.history.replaceState(null, "", "/#s=strict");
    render(
      <StrictMode>
        <App />
      </StrictMode>,
    );
    expect(await screen.findByRole("link", { name: /inbox/i })).toBeTruthy();
    expect(exchanged(fetcher)).toBe(1);
    expect(screen.queryByTestId("auth")).toBeNull();
  });

  it("waits until a prerendered page is shown before it redeems the link", async () => {
    const fetcher = node(["prerendered"]);
    vi.stubGlobal("fetch", fetcher);
    Object.defineProperty(document, "prerendering", { value: true, configurable: true });
    try {
      window.history.replaceState(null, "", "/#s=prerendered");
      render(<App />);
      await new Promise((resolve) => setTimeout(resolve, 20));
      expect(fetcher).not.toHaveBeenCalled();
      expect(window.location.hash).toBe("#s=prerendered");
      Object.defineProperty(document, "prerendering", { value: false, configurable: true });
      document.dispatchEvent(new Event("prerenderingchange"));
      expect(await screen.findByRole("link", { name: /inbox/i })).toBeTruthy();
      expect(exchanged(fetcher)).toBe(1);
    } finally {
      delete (document as { prerendering?: boolean }).prerendering;
    }
  });
});

describe("App, the inbox count in the navigation", () => {
  const open = (kind: string, c: string) => ({
    kind,
    subject: `sha256:${c.repeat(64)}`,
    scope: "team",
    severity: 0,
    opened_by: `sha256:${c.repeat(64)}`,
    ms: 1792569600000,
    to: ["p_luis"],
    anchors: [],
    evidence: [],
    drafts: [],
  });

  // A node with two open items for p_luis; every other route answers an empty 404.
  function withInbox() {
    return vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === "/api") {
        return Response.json({ node: "n_x", version: "0.1.0", teams: ["tm_acme"], persons: { tm_acme: "p_luis" }, web: true, signed_in: true });
      }
      if (path === "/api/t/tm_acme/inbox/p_luis") {
        return Response.json({ person: "p_luis", at: null, items: [open("signal", "a"), open("decision", "b")] });
      }
      return Response.json({}, { status: 404 });
    });
  }

  for (const path of ["/", "/board", "/history", "/sign", "/settings"]) {
    it(`shows it on ${path}`, async () => {
      vi.stubGlobal("fetch", withInbox());
      window.history.replaceState(null, "", path);
      render(<App />);
      const link = await screen.findByTestId("nav-inbox");
      await waitFor(() => expect(link.querySelector(".badge")?.textContent).toBe("2"));
      expect(link.getAttribute("aria-current")).toBe(path === "/" ? "page" : null);
    });
  }
});

describe("App, the sidebar (P15.17)", () => {
  // A node whose members view says what p_luis may sign: `admin` adds people.
  function withMembers(admin: boolean, current: string | null = null) {
    return vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === "/api") {
        return Response.json({ ...LOCAL, signed_in: true });
      }
      if (path === "/api/onboarding") {
        return Response.json({ hosted: false, steps: [], current });
      }
      if (path === "/api/t/tm_acme/members") {
        return Response.json({
          team: "tm_acme",
          kind: "team",
          name: "Acme",
          person: "p_luis",
          node: "n_x",
          actions: admin ? ["person.added"] : [],
          roles: [],
          role_scopes: admin ? [{ scope: "team", title: null }] : [],
          members: [],
          drafts: [],
        });
      }
      return Response.json({}, { status: 404 });
    });
  }

  const nav = () => screen.getByRole("navigation", { name: "Main" });
  const names = (list: HTMLElement) =>
    [...list.querySelectorAll<HTMLAnchorElement>(":scope > li > a, :scope > a")].map((a) => a.textContent?.replace(/\d+$/, ""));
  const subsections = (label: string) =>
    within(within(nav()).getByRole("list", { name: label }))
      .getAllByRole("link")
      .map((a) => a.textContent);

  it("holds Inbox, Work, Progress and Decisions at the top and Settings at the bottom", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", "/");
    render(<App />);
    expect(await screen.findByTestId("sidebar")).toBeTruthy();
    expect(names(nav().querySelector<HTMLElement>(".side-main")!)).toEqual(["Inbox", "Work", "Progress", "Decisions"]);
    expect(names(nav().querySelector<HTMLElement>(".side-foot")!)).toEqual(["Settings"]);
    expect(screen.getByTestId("nav-inbox").getAttribute("aria-current")).toBe("page");
    expect(screen.queryByTestId("side-sub")).toBeNull();
  });

  it("lists the subsections of Work while a person is in it", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", "/board?view=queue");
    render(<App />);
    await screen.findByTestId("sidebar");
    expect(subsections("Work sections")).toEqual(["Next and queue", "Board", "Initiatives", "History", "Drafts"]);
    expect(screen.getByRole("link", { name: "Work" }).getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("link", { name: "Next and queue" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Board" }).getAttribute("href")).toBe("/board");
    expect(screen.getByRole("link", { name: "Drafts" }).getAttribute("href")).toBe("/sign");
    expect(screen.queryByRole("list", { name: "Settings sections" })).toBeNull();
  });

  it("keeps Board marked on a task opened from it (P15.19)", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", `/t/tm_acme/tasks/sha256%3A${"a".repeat(64)}?from=%2Fboard%3Fq%3Dretry`);
    render(<App />);
    expect((await screen.findByRole("link", { name: "Board" })).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Work" }).getAttribute("aria-current")).toBe("true");
    cleanup();
    window.history.replaceState(null, "", `/t/tm_acme/tasks/sha256%3A${"a".repeat(64)}`);
    render(<App />);
    expect((await screen.findByRole("link", { name: "Board" })).getAttribute("aria-current")).toBeNull();
  });

  it("marks Progress in the sidebar on its page, with no Work sections open", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", "/progress");
    render(<App />);
    const link = await within(await screen.findByTestId("sidebar")).findByRole("link", { name: "Progress" });
    expect(link.getAttribute("href")).toBe("/progress");
    expect(link.getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Work" }).getAttribute("aria-current")).toBeNull();
    expect(screen.queryByTestId("side-sub")).toBeNull();
  });

  it("marks Decisions in the sidebar on its map", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", "/decisions");
    render(<App />);
    const link = await within(await screen.findByTestId("sidebar")).findByRole("link", { name: "Decisions" });
    expect(link.getAttribute("href")).toBe("/decisions");
    expect(link.getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Progress" }).getAttribute("aria-current")).toBeNull();
    expect(screen.queryByTestId("side-sub")).toBeNull();
  });

  it("keeps Decisions marked on a decision's page", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", `/t/tm_acme/decisions/sha256%3A${"d".repeat(64)}`);
    render(<App />);
    const link = await within(await screen.findByTestId("sidebar")).findByRole("link", { name: "Decisions" });
    // A page inside the area, not the map itself.
    expect(link.getAttribute("aria-current")).toBe("true");
    expect(screen.getByTestId("nav-inbox").getAttribute("aria-current")).toBeNull();
  });

  it("reads the Decisions map first: what the sidebar reads for every project waits for it", async () => {
    window.localStorage.clear();
    const calls: string[] = [];
    let release: () => void = () => undefined;
    const graph = new Promise<void>((resolve) => (release = resolve));
    const members = withMembers(true);
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = String(input);
        calls.push(path);
        if (path === "/api/t/tm_acme/decision-graph") {
          await graph;
          return Response.json({ at: null, decisions: [], edges: [], timeline: [], initiatives: {}, tasks: {} });
        }
        return members(input);
      }),
    );
    window.history.replaceState(null, "", "/decisions?project=tm_acme");
    render(<App />);
    await waitFor(() => expect(calls).toContain("/api/t/tm_acme/decision-graph"));
    await new Promise((resolve) => setTimeout(resolve, 50));
    const sidebar = (path: string) => /\/inbox\/|\/board$|\/onboarding$/.test(path);
    expect(calls.filter(sidebar)).toEqual([]);
    release();
    expect(await screen.findByTestId("no-decisions")).toBeTruthy();
    await waitFor(() => expect(calls.filter(sidebar).length).toBeGreaterThan(0));
  });

  it("marks History and Drafts as subsections of Work", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", "/sign");
    render(<App />);
    expect((await screen.findByRole("link", { name: "Drafts" })).getAttribute("aria-current")).toBe("page");
  });

  it("shows every Settings section to an admin", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", "/settings/setup");
    render(<App />);
    expect(await screen.findByRole("link", { name: "Members" })).toBeTruthy();
    expect(subsections("Settings sections")).toEqual([
      "My account",
      "Members",
      "Invitations",
      "Gates",
      "Organizations",
      "Setup",
      "Integrations",
      "Appearance",
    ]);
    expect(screen.getByRole("link", { name: "Settings" }).getAttribute("aria-current")).toBe("true");
    expect(screen.getByRole("link", { name: "Setup" }).getAttribute("aria-current")).toBe("page");
    expect(screen.getByRole("link", { name: "Members" }).getAttribute("href")).toBe("/settings/members");
  });

  // P15.25: Create at the top of the sidebar, for a person core lets create.
  function withBoard(board: object) {
    const members = withMembers(false);
    return vi.fn(async (input: RequestInfo | URL) => (String(input) === "/api/t/tm_acme/board" ? Response.json(board) : members(input)));
  }

  it("shows Create at the top only to a person who may create, and opens the Create page in place", async () => {
    vi.stubGlobal("fetch", withBoard({ at: null, initiatives: [], actions: ["initiative.created"] }));
    window.history.replaceState(null, "", "/");
    render(<App />);
    const create = await screen.findByTestId("side-create");
    expect([create.textContent, create.getAttribute("href")]).toEqual(["Create", "/create"]);
    // Above Inbox and Work.
    const top = nav().querySelector<HTMLElement>(".side-top")!;
    expect(top.firstElementChild).toBe(create);
    const sidebar = screen.getByTestId("sidebar");
    create.click();
    expect(await screen.findByRole("heading", { level: 1, name: "Create" })).toBeTruthy();
    expect(window.location.pathname).toBe("/create");
    expect(screen.getByTestId("sidebar")).toBe(sidebar); // no reload: the sidebar stayed
    expect(screen.getByTestId("side-create").getAttribute("aria-current")).toBe("page");
    expect(await screen.findByTestId("new-initiative")).toBeTruthy();
    cleanup();

    const fetcher = withBoard({ at: null, initiatives: [], actions: [] });
    vi.stubGlobal("fetch", fetcher);
    window.history.replaceState(null, "", "/");
    render(<App />);
    await screen.findByTestId("sidebar");
    await waitFor(() => expect(fetcher.mock.calls.some(([input]) => String(input) === "/api/t/tm_acme/board")).toBe(true));
    await waitFor(() => expect(fetcher.mock.calls.filter(([input]) => String(input) === "/api/onboarding").length).toBeGreaterThan(0));
    expect(screen.queryByTestId("side-create")).toBeNull();
  });

  it("shows My account, Integrations and Appearance only to a person who does not run the team", async () => {
    const fetcher = withMembers(false);
    vi.stubGlobal("fetch", fetcher);
    window.history.replaceState(null, "", "/settings/account");
    render(<App />);
    await screen.findByRole("list", { name: "Settings sections" });
    await waitFor(() => expect(fetcher.mock.calls.some(([input]) => String(input) === "/api/t/tm_acme/members")).toBe(true));
    await waitFor(() => expect(subsections("Settings sections")).toEqual(["My account", "Integrations", "Appearance"]));
    expect(screen.getByRole("link", { name: "My account" }).getAttribute("aria-current")).toBe("page");
  });

  it("redirects the paths of P15.17 to the sections of P15.21", async () => {
    for (const [old, now, name] of [
      ["/organizations", "/settings/organizations", "Organizations"],
      ["/settings/team", "/settings/members", "Members"],
      ["/settings/connections", "/settings/setup", "Setup"],
      ["/settings/repos", "/settings/setup", "Setup"],
    ] as const) {
      vi.stubGlobal("fetch", withMembers(true));
      window.history.replaceState(null, "", old);
      render(<App />);
      expect(window.location.pathname).toBe(now);
      expect((await screen.findByRole("link", { name })).getAttribute("aria-current")).toBe("page");
      cleanup();
    }
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", "/organizations");
    render(<App />);
    await screen.findByRole("link", { name: "Organizations" });
    expect(screen.getByRole("link", { name: "My account" }).getAttribute("aria-current")).toBeNull();
  });

  it("redirects the Settings paths of P15.16, keeping the fragment", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", "/settings?section=team#keep");
    render(<App />);
    expect(window.location.pathname).toBe("/settings/members");
    expect(window.location.search).toBe("");
    expect(window.location.hash).toBe("#keep");
    expect((await screen.findByRole("link", { name: "Members" })).getAttribute("aria-current")).toBe("page");
    cleanup();
    window.history.replaceState(null, "", "/settings");
    render(<App />);
    expect(window.location.pathname).toBe("/settings/account");
    expect(await screen.findByRole("heading", { level: 1, name: "My account" })).toBeTruthy();
  });

  it("opens and closes the menu on a phone", async () => {
    vi.stubGlobal("fetch", withMembers(true));
    window.history.replaceState(null, "", "/");
    render(<App />);
    const toggle = await screen.findByRole("button", { name: "Menu" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    expect(toggle.getAttribute("aria-controls")).toBe("sidebar-nav");
    toggle.click();
    await waitFor(() => expect(toggle.getAttribute("aria-expanded")).toBe("true"));
    expect(screen.getByTestId("sidebar").hasAttribute("data-open")).toBe(true);
  });

  it("offers Get started only until the first run is finished", async () => {
    vi.stubGlobal("fetch", withMembers(false, "repository"));
    window.history.replaceState(null, "", "/");
    render(<App />);
    expect(await screen.findByRole("link", { name: "Get started" })).toBeTruthy();
    cleanup();
    vi.stubGlobal("fetch", withMembers(false));
    render(<App />);
    expect(await screen.findByRole("link", { name: "Settings" })).toBeTruthy();
    await waitFor(() => expect(screen.queryByRole("link", { name: "Get started" })).toBeNull());
  });
});


// Decision a1be013a, P15: the pages a person sees before signing in are one panel in
// the middle of the page, with no top bar, no theme switch and no sidebar.
describe("App, the pages before signing in", () => {
  const HOSTED = { ...LOCAL, hosted: "https://app.example.com", persons: {} };
  it.each([
    ["sign-in on a hosted node", "/", HOSTED, false, "login"],
    ["a local node with no session", "/board", LOCAL, false, "auth"],
    ["an invitation", "/join#i=code", HOSTED, false, "join"],
    ["a sign-in link", "/join#e=code", HOSTED, false, "join"],
    ["an invitation to create a passkey", "/invite#c=code", LOCAL, false, "auth"],
    ["founding a project", "/register", LOCAL, true, null],
  ] as const)("%s renders no top bar", async (_, path, info, signedIn, testId) => {
    vi.stubGlobal("fetch", node([], info, signedIn));
    window.history.replaceState(null, "", path);
    // A fresh module: the entry codes other tests exchanged stay in theirs.
    vi.resetModules();
    const { App: Fresh } = await import("./App");
    const { container } = render(<Fresh />);
    if (testId !== null) {
      await screen.findByTestId(testId);
    } else {
      await screen.findByRole("heading", { name: "Create your project" });
    }
    expect(container.querySelector(".app")?.getAttribute("data-layout")).toBe("gate");
    expect(container.querySelector("main.gate .gate-panel")).toBeTruthy();
    expect(container.querySelector("header.top, .top-inner, .sidebar")).toBeNull();
    expect(screen.queryByRole("group", { name: "Theme" })).toBeNull();
    expect(screen.queryByRole("navigation")).toBeNull();
    // The logo, once, in the panel.
    expect(screen.getAllByRole("link", { name: "Agatha OS" })).toHaveLength(1);
  });
});
