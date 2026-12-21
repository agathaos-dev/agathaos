// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api } from "./api";
import { translator } from "./i18n";
import { LoginPage } from "./LoginPage";
import type { Credentials } from "./webauthn";

const REQUEST = {
  challenge: "BwgJ",
  rpId: "app.example.com",
  allowCredentials: [],
  userVerification: "required" as const,
  timeout: 1000,
};

interface Call {
  method: string;
  path: string;
  body: unknown;
}

function nodeApi(calls: Call[], login: Response): Api {
  return new Api(null, async (path, init) => {
    calls.push({ method: init?.method ?? "GET", path, body: init?.body ? JSON.parse(String(init.body)) : null });
    if (path === "/api/login/options") {
      return Response.json({ publicKey: REQUEST });
    }
    if (path === "/api/login") {
      return login;
    }
    return Response.json({ detail: `unexpected ${path}` }, { status: 500 });
  });
}

const authenticator: Credentials = {
  create: async () => null,
  get: async () => {
    const response = {
      clientDataJSON: new Uint8Array([4]).buffer,
      authenticatorData: new Uint8Array([5]).buffer,
      signature: new Uint8Array([6]).buffer,
    };
    return { type: "public-key", id: "x", rawId: new Uint8Array([9]).buffer, response } as unknown as Credential;
  },
};

afterEach(() => cleanup());

describe("LoginPage", () => {
  it("signs in with a passkey: an assertion over the node's challenge, no token kept", async () => {
    const calls: Call[] = [];
    const signedIn = vi.fn();
    const api = nodeApi(calls, Response.json({ logins: [{ team: "tm_acme", person: "p_ana", key: "k_ana_1" }] }));
    render(
      <LoginPage t={translator("en")} onSignedIn={signedIn} api={api} credentials={authenticator} />,
    );
    // One passkey button: no team to pick, the node finds them from the passkey. No
    // email form (decision a1be013a): a link comes from an admin.
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Sign in with a passkey"]);
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("form")).toBeNull();
    expect(screen.getByTestId("login-help").textContent).toBe(
      "No passkey on this device? Ask an admin of your project for a sign-in link.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Sign in with a passkey" }));
    await waitFor(() => expect(signedIn).toHaveBeenCalledOnce());
    // The providers route is asked once; this node lists none, so no password form.
    expect(calls.map((c) => c.path).filter((p) => p !== "/api/login/providers")).toEqual([
      "/api/login/options",
      "/api/login",
    ]);
    expect(calls.find((c) => c.path === "/api/login")?.body).toEqual({ credential_id: "CQ", client: "BA", authenticator: "BQ", signature: "Bg" });
    expect(api.signedIn).toBe(false); // the cookie, never a token the page holds
  });

  it("says why the node refused the sign-in", async () => {
    const signedIn = vi.fn();
    const refused = Response.json({ detail: "sign-in refused: origin is not this node's hosted origin" }, { status: 401 });
    render(
      <LoginPage
        t={translator("es")}
        onSignedIn={signedIn}
        api={nodeApi([], refused)}
        credentials={authenticator}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Iniciar sesión con una passkey" }));
    const alert = await screen.findByTestId("login-failed");
    expect(alert.textContent).toBe(
      "No se pudo iniciar sesión: sign-in refused: origin is not this node's hosted origin",
    );
    expect(signedIn).not.toHaveBeenCalled();
  });

  it("disables the button while the passkey prompt is open, and a double click asks once", async () => {
    let answer: (credential: Credential | null) => void = () => undefined;
    const get = vi.fn(() => new Promise<Credential | null>((resolve) => (answer = resolve)));
    const signedIn = vi.fn();
    const calls: Call[] = [];
    const api = nodeApi(calls, Response.json({ logins: [{ team: "tm_acme", person: "p_ana", key: "k_ana_1" }] }));
    render(
      <LoginPage t={translator("en")} onSignedIn={signedIn} api={api} credentials={{ create: async () => null, get }} />,
    );
    const button = screen.getByRole("button", { name: "Sign in with a passkey" });
    fireEvent.click(button);
    fireEvent.click(button);
    expect(button.hasAttribute("disabled")).toBe(true);
    await waitFor(() => expect(get).toHaveBeenCalledOnce());
    fireEvent.click(button);
    answer((await authenticator.get({})) as Credential);
    await waitFor(() => expect(signedIn).toHaveBeenCalledOnce());
    expect(get).toHaveBeenCalledOnce();
    expect(calls.filter((c) => c.path.endsWith("/login/options"))).toHaveLength(1);
  });

  it("gives the button back when the passkey prompt is cancelled", async () => {
    const get = vi.fn(async () => {
      throw new DOMException("cancelled", "NotAllowedError");
    });
    render(
      <LoginPage
        t={translator("en")}
        onSignedIn={vi.fn()}
        api={nodeApi([], Response.json({}))}
        credentials={{ create: async () => null, get }}
      />,
    );
    const button = screen.getByRole("button", { name: "Sign in with a passkey" });
    fireEvent.click(button);
    expect((await screen.findByTestId("login-failed")).textContent).toContain("cancelled or timed out");
    expect(button.hasAttribute("disabled")).toBe(false);
    fireEvent.click(button);
    await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  });

  it("offers the password form when the server lists it, and says why it refused", async () => {
    const signedIn = vi.fn();
    const api = new Api(null, async (path) => {
      if (path === "/api/login/providers") {
        return Response.json({ providers: [{ name: "passkey" }, { name: "password" }] });
      }
      return Response.json({ detail: "sign-in refused: wrong username or password" }, { status: 401 });
    });
    render(<LoginPage t={translator("en")} onSignedIn={signedIn} api={api} credentials={authenticator} />);
    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "ana" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "nope" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in with a password" }));
    expect((await screen.findByTestId("login-failed")).textContent).toBe(
      "Sign-in failed: sign-in refused: wrong username or password",
    );
    expect(signedIn).not.toHaveBeenCalled();
  });
});
