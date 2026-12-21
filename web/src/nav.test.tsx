// @vitest-environment happy-dom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import { NAVIGATED, appLink, navigate } from "./nav";

const LOCAL = { node: "n_x", version: "0.1.0", teams: ["tm_acme"], persons: { tm_acme: "p_luis" }, web: true, hosted: null, signed_in: true };

// A signed-in local node; every other route answers an empty 404, enough for the
// pages to render their heading and the sidebar.
function node() {
  return vi.fn(async (input: RequestInfo | URL) =>
    String(input) === "/api" ? Response.json(LOCAL) : Response.json({}, { status: 404 }),
  );
}

// A click on a link with `href`, as the document's listener sees it.
function clicked(href: string, init: MouseEventInit = {}, attrs: Record<string, string> = {}): MouseEvent {
  const a = document.createElement("a");
  a.href = href;
  a.textContent = "link";
  for (const [name, value] of Object.entries(attrs)) {
    a.setAttribute(name, value);
  }
  document.body.append(a);
  const event = new MouseEvent("click", { bubbles: true, cancelable: true, button: 0, ...init });
  Object.defineProperty(event, "target", { value: a });
  a.remove();
  return event;
}

let assign: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  assign = vi.spyOn(window.location, "assign").mockImplementation(() => undefined);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("appLink: which clicks stay in the app", () => {
  it("takes a plain click on a page of the app", () => {
    expect(appLink(clicked("/board"))).toBe("/board");
    expect(appLink(clicked("/t/tm_acme/tasks/sha256%3Aab?from=%2Fboard"))).toBe("/t/tm_acme/tasks/sha256%3Aab?from=%2Fboard");
    expect(appLink(clicked("/settings"))).toBe("/settings/account");
  });

  it("leaves modifier keys and other buttons to the browser", () => {
    for (const init of [{ metaKey: true }, { ctrlKey: true }, { shiftKey: true }, { altKey: true }, { button: 1 }]) {
      expect(appLink(clicked("/board", init))).toBeNull();
    }
  });

  it("leaves new tabs, downloads, other origins and the node's routes to the browser", () => {
    expect(appLink(clicked("/board", {}, { target: "_blank" }))).toBeNull();
    expect(appLink(clicked("/board", {}, { download: "" }))).toBeNull();
    expect(appLink(clicked("https://example.com/board"))).toBeNull();
    expect(appLink(clicked("/api/t/tm_acme/export"))).toBeNull();
    expect(appLink(clicked("#section"))).toBeNull();
  });

  it("loads the invitation and email-link pages in full: they exchange their code first", () => {
    expect(appLink(clicked("/invite#i=abc"))).toBeNull();
    expect(appLink(clicked("/join#e=abc"))).toBeNull();
  });
});

describe("navigate", () => {
  it("pushes an app URL without loading the document", () => {
    const seen = vi.fn();
    window.addEventListener(NAVIGATED, seen);
    navigate("/sign?draft=ab12");
    window.removeEventListener(NAVIGATED, seen);
    expect(window.location.pathname + window.location.search).toBe("/sign?draft=ab12");
    expect(seen).toHaveBeenCalledOnce();
    expect(assign).not.toHaveBeenCalled();
  });

  it("loads anything else in full", () => {
    navigate("/invite#i=abc");
    expect(assign).toHaveBeenCalledOnce();
  });
});

describe("App, navigation inside one document", () => {
  it("opens an app link, then goes back and forward, without a document load", async () => {
    vi.stubGlobal("fetch", node());
    (window as unknown as { agathaMarker?: string }).agathaMarker = "same document";
    render(<App />);
    const sidebar = await screen.findByTestId("sidebar");
    const app = document.querySelector(".app");
    expect(app?.getAttribute("data-page")).toBe("inbox");

    fireEvent.click(within(sidebar).getByRole("link", { name: "Work" }));
    await waitFor(() => expect(app?.getAttribute("data-page")).toBe("board"));
    expect(window.location.pathname).toBe("/board");
    expect(screen.getByTestId("sidebar")).toBe(sidebar); // the shell stays mounted

    fireEvent.click(within(sidebar).getByRole("link", { name: "Settings" }));
    await waitFor(() => expect(app?.getAttribute("data-page")).toBe("settings"));

    act(() => {
      window.history.back();
    });
    await waitFor(() => expect(app?.getAttribute("data-page")).toBe("board"));
    act(() => {
      window.history.forward();
    });
    await waitFor(() => expect(app?.getAttribute("data-page")).toBe("settings"));
    expect(window.location.pathname).toBe("/settings/account");

    expect(assign).not.toHaveBeenCalled();
    expect((window as unknown as { agathaMarker?: string }).agathaMarker).toBe("same document");
  });

  it("does not take a link opened with a modifier key", async () => {
    vi.stubGlobal("fetch", node());
    render(<App />);
    const sidebar = await screen.findByTestId("sidebar");
    const work = within(sidebar).getByRole("link", { name: "Work" });
    const click = new MouseEvent("click", { bubbles: true, cancelable: true, button: 0, metaKey: true });
    // happy-dom would follow the link: stop it after the app's listener had its turn.
    document.addEventListener("click", (e) => e.preventDefault(), { once: true });
    work.dispatchEvent(click);
    expect(window.location.pathname).toBe("/");
    expect(document.querySelector(".app")?.getAttribute("data-page")).toBe("inbox");
  });
});
