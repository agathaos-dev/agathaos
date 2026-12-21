// @vitest-environment happy-dom
// The Api's reads and the one refresh on showing the tab (api.ts, refresh.ts).
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, FRESH_MS } from "./api";
import { REFRESH_MS, refreshOnShow, useRefetchOnFocus } from "./refresh";
import { type Credentials, createPasskey } from "./webauthn";

function node() {
  const clock = { ms: 0 };
  const asked: string[] = [];
  let release: (() => void) | null = null;
  const api = new Api(
    null,
    async (path, init) => {
      asked.push(`${init?.method ?? "GET"} ${path}`);
      if (path === "/api/slow") {
        await new Promise<void>((resolve) => (release = resolve));
      }
      return path.includes("missing") ? Response.json({}, { status: 404 }) : Response.json({ path, list: [1, 2] });
    },
    () => clock.ms,
  );
  return { api, clock, asked, release: () => release?.() };
}

afterEach(() => {
  cleanup();
});

describe("Api reads", () => {
  it("shares one request between callers at once and answers from the cache while fresh", async () => {
    const { api, clock, asked } = node();
    const [a, b] = await Promise.all([api.drafts(), api.drafts()]);
    expect(asked).toEqual(["GET /api/drafts"]);
    expect(a).toEqual(b);
    clock.ms += FRESH_MS - 1;
    await api.drafts();
    expect(asked).toHaveLength(1);
    clock.ms += 1;
    await api.drafts();
    expect(asked).toHaveLength(2);
  });

  it("keeps the node's info until a write or a refresh", async () => {
    const { api, clock, asked } = node();
    await api.info();
    clock.ms += 10 * FRESH_MS;
    await api.info();
    expect(asked).toEqual(["GET /api"]);
    await api.logout();
    await api.info();
    expect(asked).toEqual(["GET /api", "POST /api/logout", "GET /api"]);
    api.refresh();
    await api.info();
    expect(asked.filter((a) => a === "GET /api")).toHaveLength(3);
  });

  it("gives each caller its own copy", async () => {
    const { api } = node();
    const first = (await api.info()) as unknown as { list: number[] };
    first.list.push(3);
    expect(((await api.info()) as unknown as { list: number[] }).list).toEqual([1, 2]);
  });

  it("asks again after a failed read, and a passkey's options empty nothing", async () => {
    const { api, asked } = node();
    await expect(api.board("missing")).rejects.toThrow();
    await expect(api.board("missing")).rejects.toThrow();
    expect(asked).toEqual(["GET /api/t/missing/board", "GET /api/t/missing/board"]);
    await api.gates("x");
    await api.signInOptions().catch(() => undefined);
    await api.gates("x");
    expect(asked.slice(2)).toEqual(["GET /api/t/x/gates", "POST /api/login/options"]);
  });

  it("reads the node's info, members, onboarding and board again right after a signature", async () => {
    const { api, asked } = node();
    const read = () => Promise.all([api.info(), api.members("tm_payments"), api.onboarding(), api.board("tm_payments")]);
    await read();
    await read();
    expect(asked).toHaveLength(4); // the second read is the cache's
    await api.submit("sha256:aa", { credential_id: "", client: "", authenticator: "", signature: "" });
    await read();
    expect(asked.slice(4)).toEqual([
      "POST /api/drafts/sha256%3Aaa/signature",
      "GET /api",
      "GET /api/t/tm_payments/members",
      "GET /api/onboarding",
      "GET /api/t/tm_payments/board",
    ]);
  });

  it("tells listeners after a write and on a refresh", async () => {
    const { api } = node();
    const heard: string[] = [];
    const stop = api.subscribe((change) => heard.push(change));
    await api.logout();
    api.refresh();
    stop();
    api.refresh();
    expect(heard).toEqual(["changed", "refresh"]);
  });
});

describe("refresh on showing the tab", () => {
  it("refreshes at most once every 30 seconds", () => {
    const { api, clock } = node();
    const watch = { last: 0 };
    expect(refreshOnShow(api, watch)).toBe(false);
    clock.ms = REFRESH_MS;
    expect(refreshOnShow(api, watch)).toBe(true);
    clock.ms += REFRESH_MS - 1;
    expect(refreshOnShow(api, watch)).toBe(false);
  });

  it("waits while a request is in flight", async () => {
    const { api, clock, release } = node();
    const slow = (api as unknown as { call: (m: string, p: string) => Promise<unknown> }).call("GET", "/api/slow");
    clock.ms = REFRESH_MS;
    expect(api.busy).toBe(true);
    expect(refreshOnShow(api, { last: 0 })).toBe(false);
    await vi.waitFor(() => expect(release).toBeTypeOf("function"));
    release();
    await slow;
    expect(refreshOnShow(api, { last: 0 })).toBe(true);
  });

  it("reloads every mounted reader once on showing the tab or focusing the window, and the sidebar after a write", async () => {
    const { api, clock } = node();
    const page = vi.fn();
    const sidebar = vi.fn();
    function Reader(props: { onRefresh: () => void; writes?: boolean }) {
      useRefetchOnFocus(api, props.onRefresh, props.writes === true ? ["refresh", "changed"] : undefined);
      return null;
    }
    render(
      <>
        <Reader onRefresh={page} />
        <Reader onRefresh={sidebar} writes />
      </>,
    );
    clock.ms = REFRESH_MS;
    document.dispatchEvent(new Event("visibilitychange"));
    window.dispatchEvent(new Event("focus"));
    expect(page).toHaveBeenCalledTimes(1);
    expect(sidebar).toHaveBeenCalledTimes(1);
    await api.logout();
    await vi.waitFor(() => expect(sidebar).toHaveBeenCalledTimes(2));
    expect(page).toHaveBeenCalledTimes(1);
  });

  // Last: the sheet's end is real time, which the other cases do not move.
  it("does not refresh right after a passkey sheet closed", async () => {
    const { api, clock } = node();
    const credentials = { create: async () => null } as unknown as Credentials;
    await createPasskey(credentials, {
      rp: { id: "localhost", name: "x" },
      user: { id: "AA", name: "p", displayName: "p" },
      challenge: "AA",
      pubKeyCredParams: [],
      timeout: 1,
      attestation: "none",
      authenticatorSelection: {},
    } as never).catch(() => undefined);
    clock.ms = REFRESH_MS;
    expect(refreshOnShow(api, { last: 0 })).toBe(false);
  });
});
