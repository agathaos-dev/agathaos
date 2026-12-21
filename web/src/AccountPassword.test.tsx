// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { AccountPassword } from "./AccountPassword";
import { Api } from "./api";
import { translator } from "./i18n";

function server(providers: string[], canSet: boolean, sent: unknown[] = []): Api {
  let username: string | null = null;
  return new Api(null, async (path, init) => {
    const method = init?.method ?? "GET";
    if (path === "/api/login/providers") return Response.json({ providers: providers.map((name) => ({ name })) });
    if (method === "PUT") ({ username } = JSON.parse(String(init?.body)));
    if (method === "DELETE") username = null;
    sent.push(method);
    return Response.json({ username, can_set: canSet });
  });
}

afterEach(() => cleanup());

describe("AccountPassword", () => {
  it("is hidden when the server offers passkeys only", async () => {
    const sent: unknown[] = [];
    render(<AccountPassword api={server(["passkey"], true, sent)} t={translator("en")} />);
    await waitFor(() => expect(sent).toEqual([]));
    expect(screen.queryByTestId("account-password")).toBeNull();
  });

  it("sets and removes a password from a passkey session", async () => {
    render(<AccountPassword api={server(["passkey", "password"], true)} t={translator("es")} />);
    fireEvent.change(await screen.findByLabelText("Usuario"), { target: { value: "ana" } });
    fireEvent.change(screen.getByLabelText("Nueva contraseña (12 caracteres o más)"), {
      target: { value: "correct horse battery" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Guardar contraseña" }));
    await screen.findByText("Contraseña guardada.");
    fireEvent.click(await screen.findByRole("button", { name: "Quitar contraseña" }));
    await screen.findByText("Contraseña quitada.");
  });

  it("asks for the passkey in a password session", async () => {
    render(<AccountPassword api={server(["passkey", "password"], false)} t={translator("en")} />);
    await screen.findByText("Sign in with your passkey to change your password.");
    expect(screen.queryByRole("button")).toBeNull();
  });
});
