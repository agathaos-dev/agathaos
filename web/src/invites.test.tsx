// @vitest-environment happy-dom
// Invitations, sign-in links for a new device and a first passkey (P15.13,
// decision a1be013a).
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type MembersView } from "./api";
import { EmailInvites, NewDeviceLink } from "./EmailInvites";
import { FirstPasskey } from "./FirstPasskey";
import { translator } from "./i18n";
import { JoinPage, linkFromLocation } from "./JoinPage";
import { LoginPage } from "./LoginPage";
import { Registrations } from "./Registrations";
import type { Credentials } from "./webauthn";

const t = translator("en");

interface Call {
  method: string;
  path: string;
  body: unknown;
}

function nodeApi(calls: Call[], answer: (path: string, body: unknown) => Response): Api {
  return new Api(null, async (path, init) => {
    const body = init?.body ? JSON.parse(String(init.body)) : null;
    calls.push({ method: init?.method ?? "GET", path, body });
    return answer(path, body);
  });
}

const assertion: Credentials = {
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

afterEach(() => {
  cleanup();
  window.location.hash = "";
});

describe("sign-in without email (decision a1be013a)", () => {
  it("has no email form and calls no email route", () => {
    const calls: Call[] = [];
    render(<LoginPage t={t} onSignedIn={vi.fn()} api={nodeApi(calls, () => Response.json({}))} />);
    expect(screen.queryByLabelText("Email address")).toBeNull();
    expect(screen.queryByTestId("email-link")).toBeNull();
    expect(screen.queryByRole("button", { name: /email/i })).toBeNull();
    // Only the login providers are asked (decision a61640f5), no email route.
    expect(calls.map((c) => c.path)).toEqual(["/api/login/providers"]);
  });
});

describe("JoinPage", () => {
  it("reads an invitation or a sign-in link from the fragment", () => {
    expect(linkFromLocation({ hash: "#i=abc" })).toEqual({ kind: "i", code: "abc" });
    expect(linkFromLocation({ hash: "#e=xyz" })).toEqual({ kind: "e", code: "xyz" });
    expect(linkFromLocation({ hash: "#c=old" })).toBeNull();
  });

  it("waits while the invitation is not signed, then joins with the same code", async () => {
    window.location.hash = "#i=code1";
    const calls: Call[] = [];
    let signed = false;
    const api = nodeApi(calls, () =>
      signed ? Response.json({ person: "p_dora" }) : Response.json({ detail: "p_luis has not signed your invitation yet" }, { status: 409 }),
    );
    const joined = vi.fn();
    render(<JoinPage t={t} api={api} onJoined={joined} />);
    expect(await screen.findByRole("status")).toHaveProperty(
      "textContent",
      "Your invitation is not signed yet: p_luis has not signed your invitation yet",
    );
    expect(window.location.hash).toBe(""); // the code left the address bar
    signed = true;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(joined).toHaveBeenCalledOnce());
    expect(calls.map((c) => [c.path, c.body])).toEqual([
      ["/api/web/join", { code: "code1" }],
      ["/api/web/join", { code: "code1" }],
    ]);
  });

  it("opens a sign-in link and says when it expired", async () => {
    window.location.hash = "#e=used";
    const api = nodeApi([], () => Response.json({ detail: "this sign-in link was used already" }, { status: 401 }));
    render(<JoinPage t={t} api={api} onJoined={vi.fn()} />);
    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "This link was used already or has expired: this sign-in link was used already",
    );
    expect(screen.getByRole("link", { name: "Go to sign-in" })).toHaveProperty("pathname", "/");
  });
});

describe("Registrations", () => {
  it("approves a first passkey with one assertion", async () => {
    const calls: Call[] = [];
    const api = nodeApi(calls, (path) =>
      path === "/api/webauthn/sign/options"
        ? Response.json({ publicKey: { challenge: "BwgJ", rpId: "app.example.com", allowCredentials: [], userVerification: "required", timeout: 1000 } })
        : Response.json({ id: "sha256:e", status: "valid", reason: null, detail: null, duplicate: false }, { status: 201 }),
    );
    const done = vi.fn();
    const found = {
      draft: "sha256:d",
      short: "dddddddd",
      person: "p_dora",
      key: "k_dora_1",
      device: "Chrome on macOS",
      fingerprint: "1a2b 3c4d 5e6f 7a8b 9c0d",
      fingerprint_phrase: "burger scout either near winner net bitter cover",
      created_ms: 0,
    };
    render(<Registrations api={api} registrations={[found]} onDone={done} t={t} credentials={assertion} />);
    expect(screen.getByRole("heading", { name: "p_dora registered a passkey on Chrome on macOS" })).toBeTruthy();
    // P15.23: the words to compare are in sight; the hex and the short id one click away.
    expect(screen.getByTestId("phrase").textContent).toBe("burger scout either near winner net bitter cover");
    const technical = screen.getByTestId("technical");
    expect(technical.hasAttribute("open")).toBe(false);
    expect(within(technical).getByTestId("fingerprint").textContent).toBe("1a2b 3c4d 5e6f 7a8b 9c0d");
    expect(technical.textContent).toContain("dddddddd");
    fireEvent.click(screen.getByRole("button", { name: "Approve with your passkey" }));
    await waitFor(() => expect(done).toHaveBeenCalledOnce());
    expect(calls.map((c) => c.path)).toEqual(["/api/webauthn/sign/options", "/api/drafts/sha256%3Ad/signature"]);
  });
});

describe("FirstPasskey", () => {
  it("offers one click to create the passkey, then says who approves it", async () => {
    const calls: Call[] = [];
    const api = nodeApi(calls, () => Response.json({ detail: "not used" }, { status: 500 }));
    const refresh = vi.fn(async () => ({}));
    render(
      <FirstPasskey
        api={api}
        status={{ tm_acme: { person: "p_dora", state: "none", approver: "p_luis" } }}
        refresh={refresh}
        onActive={vi.fn()}
        t={t}
      />,
    );
    expect(screen.getByRole("button", { name: "Create your passkey" })).toBeTruthy();
    cleanup();
    render(
      <FirstPasskey
        api={api}
        status={{ tm_acme: { person: "p_dora", state: "waiting", approver: "p_luis", draft: "dddddddd" } }}
        refresh={refresh}
        onActive={vi.fn()}
        t={t}
      />,
    );
    expect(screen.getByTestId("passkey-waiting").textContent).toContain("waits for p_luis");
    expect(screen.queryByRole("button")).toBeNull();
  });
});

// The clipboard of the page, recorded.
function clipboard(): string[] {
  const written: string[] = [];
  Object.defineProperty(navigator, "clipboard", {
    value: { writeText: async (text: string) => void written.push(text) },
    configurable: true,
  });
  return written;
}

const VIEW = {
  team: "tm_acme",
  kind: "team",
  person: "p_luis",
  roles: ["admin", "decider", "dev"],
  members: [
    { person: "p_luis", name: "Luis", roles: [{ role: "admin" }] },
    { person: "p_dora", name: "Dora", roles: [{ role: "decider" }] },
    { person: "p_gone", name: "Gone", roles: [] },
  ],
} as unknown as MembersView;

const INVITATION = {
  id: "ei_1",
  team: "tm_acme",
  person: "p_eva",
  email: "",
  invited_by: "p_luis",
  issued_ms: 0,
  expires_ms: 1_900_000_000_000,
  used_ms: null,
  state: "sent",
};

describe("EmailInvites", () => {
  it("invites, shows the one-use link to copy, then goes to sign the drafts", async () => {
    const written = clipboard();
    const calls: Call[] = [];
    const url = "https://app.example.com/join#i=fresh";
    const api = nodeApi(calls, (path) =>
      path.endsWith("/email-invitations") && calls.at(-1)?.method === "GET"
        ? Response.json({ invitations: [], email: false })
        : Response.json({ invitation: {}, drafts: [{ short: "aaaaaaaa" }, { short: "bbbbbbbb" }], url }, { status: 201 }),
    );
    const navigate = vi.fn();
    render(<EmailInvites api={api} view={VIEW} locale="en" t={t} navigate={navigate} />);
    await waitFor(() => expect(calls).toHaveLength(1));
    // No email provider: no address to ask for.
    expect(screen.queryByLabelText(/Email address/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Person id"), { target: { value: "p_dora" } });
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Dora" } });
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "decider" } });
    fireEvent.click(screen.getByRole("button", { name: "Invite" }));
    const issued = await screen.findByTestId("issued-invitation");
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ person: "p_dora", name: "Dora", role: "decider" });
    expect(within(issued).getByLabelText("Invitation link for p_dora")).toHaveProperty("value", url);
    fireEvent.click(within(issued).getByRole("button", { name: "Copy link" }));
    await waitFor(() => expect(written).toEqual([url]));
    expect(within(issued).getByRole("button", { name: "Copied" })).toBeTruthy();
    expect(navigate).not.toHaveBeenCalled();
    fireEvent.click(within(issued).getByRole("button", { name: "Sign the drafts" }));
    expect(navigate).toHaveBeenCalledWith("/sign?draft=aaaaaaaa&back=%2Fsettings%2Finvitations");
  });

  it("mails the link too when an email provider is configured", async () => {
    const calls: Call[] = [];
    const api = nodeApi(calls, (path) =>
      path.endsWith("/email-invitations") && calls.at(-1)?.method === "GET"
        ? Response.json({ invitations: [], email: true })
        : Response.json({ invitation: {}, drafts: [], url: "https://app.example.com/join#i=x" }, { status: 201 }),
    );
    render(<EmailInvites api={api} view={VIEW} locale="en" t={t} navigate={vi.fn()} />);
    const address = await screen.findByLabelText("Email address (optional: Agatha also emails the link)");
    fireEvent.change(screen.getByLabelText("Person id"), { target: { value: "p_dora" } });
    fireEvent.change(address, { target: { value: "dora@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Invite" }));
    expect((await screen.findByTestId("issued-invitation")).textContent).toContain("on its way to dora@example.com");
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ email: "dora@example.com" });
  });

  it("issues a new link for an older invitation, whose own link cannot be shown", async () => {
    const written = clipboard();
    const calls: Call[] = [];
    const url = "https://app.example.com/join#i=renewed";
    const api = nodeApi(calls, (path) =>
      path.endsWith("/link")
        ? Response.json({ invitation: { ...INVITATION, id: "ei_2" }, url }, { status: 201 })
        : Response.json({ invitations: [INVITATION], email: false }),
    );
    render(<EmailInvites api={api} view={VIEW} locale="en" t={t} navigate={vi.fn()} />);
    const row = await screen.findByText("p_eva");
    expect(row.parentElement?.textContent).toMatch(/Open until/);
    expect(screen.queryByRole("button", { name: "Copy link" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "New link" }));
    const issued = await screen.findByTestId("issued-invitation");
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual([
      "/api/t/tm_acme/email-invitations/p_eva/link",
    ]);
    fireEvent.click(within(issued).getByRole("button", { name: "Copy link" }));
    await waitFor(() => expect(written).toEqual([url]));
  });
});

describe("NewDeviceLink", () => {
  it("copies a one-use sign-in link for a member with a role", async () => {
    const written = clipboard();
    const calls: Call[] = [];
    const url = "https://app.example.com/join#e=device";
    const api = nodeApi(calls, () => Response.json({ person: "p_dora", url, expires_ms: 1_900_000_000_000 }, { status: 201 }));
    render(<NewDeviceLink api={api} view={VIEW} locale="en" t={t} />);
    const member = screen.getByLabelText("Member");
    // Members with a role; the admin's own device too. The first other member first.
    expect([...member.querySelectorAll("option")].map((o) => o.textContent)).toEqual(["Luis", "Dora"]);
    expect(member).toHaveProperty("value", "p_dora");
    fireEvent.click(screen.getByRole("button", { name: "Create sign-in link" }));
    const issued = await screen.findByTestId("issued-sign-in-link");
    expect(calls).toEqual([{ method: "POST", path: "/api/t/tm_acme/sign-in-links", body: { person: "p_dora" } }]);
    expect(issued.textContent).toContain("Send this link to p_dora. It works once, until");
    fireEvent.click(within(issued).getByRole("button", { name: "Copy link" }));
    await waitFor(() => expect(written).toEqual([url]));
  });
});
