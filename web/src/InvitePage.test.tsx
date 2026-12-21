// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type InvitationInfo } from "./api";
import { translator } from "./i18n";
import { type InviteState, InvitePage, invitation } from "./InvitePage";
import type { Credentials } from "./webauthn";

const INFO: InvitationInfo = { token: "inv", team: "tm_acme", name: "Acme", person: "p_ana", invited_by: "p_luis" };
const CREATION = {
  rp: { id: "localhost", name: "Agatha" },
  user: { id: "AQI", name: "p_ana", displayName: "p_ana · Acme" },
  challenge: "BwgJ",
  pubKeyCredParams: [{ type: "public-key" as const, alg: -7 }],
  excludeCredentials: [],
  authenticatorSelection: {
    residentKey: "required" as const,
    requireResidentKey: true,
    userVerification: "required" as const,
    authenticatorAttachment: "cross-platform" as const,
  },
  attestation: "none" as const,
  timeout: 1000,
};

interface Call {
  method: string;
  path: string;
  headers: unknown;
}

function nodeApi(calls: Call[]): Api {
  return new Api(null, async (path, init) => {
    calls.push({ method: init?.method ?? "GET", path, headers: init?.headers });
    if (path === "/api/web/invitation") {
      return Response.json(INFO);
    }
    if (path === "/api/invitation/register/options") {
      return Response.json({ team: "tm_acme", person: "p_ana", publicKey: CREATION });
    }
    if (path === "/api/invitation/register/verify") {
      const draft = {
        id: "sha256:" + "a".repeat(64),
        short: "aaaaaaaa",
        phrase: "pistol hurry absent badge",
        person: "p_luis",
        type: "key.registered",
        context: { fingerprint_phrase: "burger scout either near winner net bitter cover" },
      };
      return Response.json({ key: "k_ana_1", draft, signer: "p_luis" });
    }
    return Response.json({ detail: `unexpected ${path}` }, { status: 500 });
  });
}

const authenticator: Credentials = {
  create: async () => {
    const response = {
      clientDataJSON: new Uint8Array([4]).buffer,
      getAuthenticatorData: () => new Uint8Array([5]).buffer,
      getPublicKey: () => new Uint8Array([6]).buffer,
    };
    return { type: "public-key", id: "x", rawId: new Uint8Array([9]).buffer, response } as unknown as Credential;
  },
  get: async () => null,
};

afterEach(() => cleanup());

describe("InvitePage", () => {
  it("exchanges the code for an invitation session, never a web session", async () => {
    const calls: Call[] = [];
    const replace = vi.fn();
    const location = {
      hash: "#c=code-1",
      hostname: "localhost",
      href: "http://localhost:7340/invite#c=code-1",
      pathname: "/invite",
      search: "",
      replace,
    } as unknown as Location;
    const state = await invitation(location, () => nodeApi(calls));
    expect(state.state).toBe("ready");
    expect(calls.map((c) => c.path)).toEqual(["/api/web/invitation"]);
    expect(window.location.hash).toBe("");
    // Opened at an IP address, the page moves to localhost first.
    const moved = await invitation({ ...location, hostname: "127.0.0.1", href: "http://127.0.0.1:7340/invite#c=x" });
    expect(moved.state).toBe("moving");
    expect(replace).toHaveBeenCalledWith("http://localhost:7340/invite#c=x");
  });

  it("redeems an invitation only once the prerendered page is shown", async () => {
    const calls: Call[] = [];
    const location = {
      hash: "#c=code-prerendered",
      hostname: "localhost",
      href: "http://localhost:7340/invite#c=code-prerendered",
      pathname: "/invite",
      search: "",
    } as unknown as Location;
    Object.defineProperty(document, "prerendering", { value: true, configurable: true });
    try {
      const first = invitation(location, () => nodeApi(calls));
      // A second run while waiting reuses the first exchange.
      expect(invitation(location, () => nodeApi(calls))).toBe(first);
      await new Promise((resolve) => setTimeout(resolve, 10));
      expect(calls).toEqual([]);
      Object.defineProperty(document, "prerendering", { value: false, configurable: true });
      document.dispatchEvent(new Event("prerenderingchange"));
      expect((await first).state).toBe("ready");
      expect(calls.map((c) => c.path)).toEqual(["/api/web/invitation"]);
    } finally {
      delete (document as { prerendering?: boolean }).prerendering;
    }
  });

  it("says what the passkey is registered for, and at which domain", async () => {
    const info = { ...INFO, origin: "https://app.example.com", rp_id: "app.example.com" };
    const start = () => Promise.resolve<InviteState>({ state: "ready", api: nodeApi([]), info });
    render(<InvitePage t={translator("es")} start={start} credentials={authenticator} />);
    expect((await screen.findByTestId("invite-domain")).textContent).toBe(
      "Esta passkey funciona solo en https://app.example.com (dominio app.example.com).",
    );
  });

  it("creates the passkey and says who signs its registration", async () => {
    const calls: Call[] = [];
    const api = nodeApi(calls);
    await api.exchangeInvitation("code-2");
    const start = () => Promise.resolve<InviteState>({ state: "ready", api, info: INFO });
    render(<InvitePage t={translator("en")} start={start} credentials={authenticator} />);
    const intro = await screen.findByText(/invited you as p_ana to project Acme/);
    expect(intro.textContent).toContain("p_luis invited you");
    fireEvent.click(screen.getByRole("button", { name: "Create passkey" }));
    const done = await screen.findByTestId("invited");
    expect(done.querySelector("p")?.textContent).toBe(
      "Passkey created. p_luis now signs its registration; until then it cannot sign.",
    );
    // P15.23: the words the admin's inbox item shows; the short id one click away.
    expect(within(done).getByTestId("phrase").textContent).toBe("burger scout either near winner net bitter cover");
    expect(within(done).getByTestId("technical").textContent).toContain("aaaaaaaa");
    const used = calls.slice(1);
    expect(used.map((c) => c.path)).toEqual(["/api/invitation/register/options", "/api/invitation/register/verify"]);
    expect(used.every((c) => (c.headers as Record<string, string>).Authorization === "Bearer inv")).toBe(true);
  });

  it("tells a person their own new passkey waits for a signature", async () => {
    const api = nodeApi([]);
    const info = { ...INFO, person: "p_luis" };
    const start = () => Promise.resolve<InviteState>({ state: "ready", api, info });
    render(<InvitePage t={translator("es")} start={start} credentials={authenticator} />);
    expect(await screen.findByText(/Crea otra passkey de p_luis para el proyecto Acme/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Crear passkey" }));
    expect((await screen.findByTestId("invited")).textContent).toContain("Firma su registro en la página Borradores");
  });

  it("shows the request token and fingerprint of a key request, and drafts nothing", async () => {
    const request = {
      team: "tm_acme",
      person: "p_ana",
      key: "k_ana_0123abcd",
      token: "agatha-key-request.v1.eyJr",
      fingerprint: "3f2a 91c0 7be4 d215 aa01",
      phrase: "dance pistol vehicle cotton river fringe hockey edit",
    };
    const api = new Api(null, async (path) => {
      if (path === "/api/invitation/register/options") {
        return Response.json({ team: "tm_acme", person: "p_ana", publicKey: CREATION });
      }
      return Response.json({ key: request.key, request });
    });
    const info = { ...INFO, invited_by: "p_ana", request: true };
    const start = () => Promise.resolve<InviteState>({ state: "ready", api, info });
    render(<InvitePage t={translator("en")} start={start} credentials={authenticator} />);
    expect(await screen.findByText(/Create your passkey as p_ana for project Acme on this computer/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Create passkey" }));
    const done = await screen.findByTestId("key-request");
    expect(done.textContent).toContain("Send this request token to an admin of tm_acme");
    expect((screen.getByLabelText("Request token") as HTMLTextAreaElement).value).toBe(request.token);
    expect(screen.getByTestId("phrase").textContent).toBe(request.phrase);
    expect(within(screen.getByTestId("technical")).getByTestId("fingerprint").textContent).toBe(request.fingerprint);
    expect(screen.queryByTestId("invited")).toBeNull();
  });

  it("says when the invitation was used or expired", async () => {
    render(<InvitePage t={translator("pt-BR")} start={() => Promise.resolve<InviteState>({ state: "expired" })} />);
    expect((await screen.findByTestId("auth")).textContent).toBe(
      "Este convite já foi usado ou expirou. Peça um link novo na página de Configurações.",
    );
  });
});
