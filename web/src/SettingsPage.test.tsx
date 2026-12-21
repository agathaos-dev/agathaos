// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { type AccountSession, Api, type DraftSummary, type GatesView, type InvitationState, type MembersView } from "./api";
import { translator } from "./i18n";
import type { SettingsSection } from "./routes";
import { SettingsPage } from "./SettingsPage";
import type { Credentials } from "./webauthn";

const TEAM = "tm_acme";
const id = (c: string) => `sha256:${c.repeat(64)}`;
const INITIATIVE = id("1");
const MS = 1792569600000;

const LUIS_PASSKEY = {
  key: "k_luis_4237b0bf",
  key_class: "presence" as const,
  person: "p_luis",
  registered_by: id("a"),
  active: true,
  actions: ["key.revoked"],
  warnings: ["last_presence_key", "no_admin_left", "no_decider_left"],
  this_node: false,
  on_this_node: true,
};

const VIEW: MembersView = {
  team: TEAM,
  kind: "team",
  name: "Acme",
  person: "p_luis",
  node: "n_luis_mac",
  actions: ["person.added"],
  roles: ["admin", "decider", "dev", "observer", "client"],
  role_scopes: [
    { scope: "team", title: null },
    { scope: INITIATIVE, title: "Phase 4" },
  ],
  members: [
    {
      person: "p_ana",
      name: "Ana",
      added_by: id("b"),
      roles: [{ scope: INITIATIVE, title: "Phase 4", role: "dev", warnings: [] }],
      keys: [],
      actions: ["key.registered"],
    },
    {
      person: "p_luis",
      name: "p_luis",
      added_by: id("a"),
      roles: [
        { scope: "team", title: null, role: "admin", warnings: ["no_admin_left"] },
        { scope: "team", title: null, role: "dev", warnings: [] },
      ],
      keys: [
        LUIS_PASSKEY,
        {
          key: "k_luis_mac",
          key_class: "node",
          person: "p_luis",
          node: "n_luis_mac",
          registered_by: id("c"),
          active: true,
          actions: ["key.revoked"],
          warnings: [],
          this_node: true,
          on_this_node: false,
        },
        {
          key: "k_luis_old",
          key_class: "presence",
          person: "p_luis",
          registered_by: id("d"),
          revoked_by: id("e"),
          active: false,
          actions: [],
          warnings: [],
          this_node: false,
          on_this_node: false,
        },
      ],
      actions: ["key.registered"],
    },
  ],
  drafts: [],
};

function draftOf(type: string, data: Record<string, unknown>, short = "ffffffff"): DraftSummary {
  return {
    id: id(short[0] ?? "f"),
    short,
    team: TEAM,
    type,
    person: "p_luis",
    data,
    context: {},
    blocked_by: [],
    ready: true,
    created_ms: MS,
  };
}

interface Call {
  method: string;
  path: string;
  body: unknown;
}

const RULE = id("d");
const DROPPED = id("6");
const GATE = id("9");
const IN_FORCE = {
  version: RULE,
  rule: { kind: "must_not_depend", from: "core/**", to: "node/**" },
  origin: "decision.proposed",
  scope: "team",
  in_force: true,
  subject: "Core stays independent",
  state: "signed",
};
const DEFINED = {
  version: id("4"),
  rule: { kind: "requires_evidence", evidence_kind: "ci", result: "success" },
  origin: "rule.defined",
  scope: "team",
  in_force: true,
};
const NO_GATES: GatesView = {
  at: null,
  team: TEAM,
  person: "p_luis",
  actions: ["gate.configured"],
  points: ["merge", "close", "deploy"],
  gates: {},
  rules: [IN_FORCE, DEFINED],
  rule_docs: { [RULE]: IN_FORCE, [id("4")]: DEFINED },
  evaluators: ["k_ci", "k_luis_mac"],
  keys: {
    k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false },
    k_luis_mac: { person: "p_luis", node: "n_luis_mac", active: true, this_node: true },
  },
  targets: {},
  drafts: [],
};
const GATES: GatesView = {
  ...NO_GATES,
  gates: {
    [GATE]: {
      point: "close",
      strict: true,
      // As `gates.view_all` lists them; `rule_docs` says the rest.
      rules: [
        { version: RULE, in_force: true },
        { version: DROPPED, in_force: false },
      ],
      enforces: [RULE],
      evaluators: ["k_ci"],
      configured_by: { kind: "person", person: "p_luis" },
      ms: MS,
      results: { [id("2")]: { result: "failed", evaluation: id("e") } },
      disputes: [],
    },
  },
  rule_docs: {
    ...NO_GATES.rule_docs,
    [DROPPED]: { version: DROPPED, rule: { kind: "layers" }, origin: "decision.proposed", in_force: false, subject: "Old layers", state: "superseded" },
  },
  targets: { [id("2")]: "Pay without stock" },
};

function show(
  view: MembersView,
  options: {
    locale?: "en" | "es" | "pt-BR";
    credentials?: Credentials;
    gates?: GatesView;
    invitations?: InvitationState[];
    devices?: AccountSession[];
    section?: SettingsSection;
    hosted?: boolean;
  } = {},
) {
  const locale = options.locale ?? "en";
  const calls: Call[] = [];
  let made = 0;
  let devices = [...(options.devices ?? [])];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    if (path === "/api") {
      const hosted = options.hosted ? { hosted: "https://app.example.com" } : {};
      return Response.json({ node: "n_luis_mac", version: "0", teams: [TEAM], persons: { [TEAM]: "p_luis" }, web: true, ...hosted });
    }
    if (path === `/api/t/${TEAM}/email-invitations`) {
      return Response.json({ invitations: [], email: false });
    }
    if (path === "/api/account/sessions") {
      return Response.json({ sessions: devices });
    }
    if (path.startsWith("/api/account/sessions/") && method === "DELETE") {
      const id = decodeURIComponent(path.split("/").pop() ?? "");
      devices = devices.filter((d) => d.id !== id);
      return Response.json({ revoked: id });
    }
    if (path === `/api/t/${TEAM}/members`) {
      return Response.json(view);
    }
    if (path === `/api/t/${TEAM}/gates`) {
      return Response.json(options.gates ?? NO_GATES);
    }
    if (path === `/api/t/${TEAM}/drafts` && method === "POST") {
      made += 1;
      return Response.json({ draft: draftOf(body.type, body.data, `${made}`.repeat(8)) }, { status: 201 });
    }
    if (path === `/api/t/${TEAM}/invitations` && method === "GET") {
      return Response.json({ invitations: options.invitations ?? [] });
    }
    if (path === `/api/t/${TEAM}/invitations`) {
      return Response.json({ person: body.person, url: "http://localhost:7340/invite#c=abc" }, { status: 201 });
    }
    if (path === "/api/organizations") {
      return Response.json({ draft: draftOf("organization.created", {}, "aaaaaaaa"), page: "register" }, { status: 201 });
    }
    if (path === `/api/t/${TEAM}/key-requests`) {
      const check = { person: SERVER, key: "k_agatha_server_0a1b2c3d", fingerprint: FINGERPRINT, phrase: PHRASE, registered: false };
      const made = body.matches === true ? { draft: draftOf("key.registered", { person: SERVER }, "77777777") } : {};
      return Response.json({ ...check, ...made });
    }
    if (path === `/api/t/${TEAM}/webauthn/register/options`) {
      return Response.json({ team: TEAM, person: "p_luis", publicKey: CREATION });
    }
    if (path === `/api/t/${TEAM}/webauthn/register/verify`) {
      return Response.json({ key: "k_luis_new", draft: draftOf("key.registered", {}, "99999999") });
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  const navigate = vi.fn<(url: string) => void>();
  render(
    <SettingsPage
      api={api}
      locale={locale}
      t={translator(locale)}
      navigate={navigate}
      credentials={options.credentials}
      section={options.section ?? "members"}
    />,
  );
  return { calls, navigate };
}

const SERVER = "p_agatha_server";
const FINGERPRINT = "0a1b 2c3d 4e5f 6a7b 8c9d";
const PHRASE = "angle earth sniff sudden blouse zebra cliff trade"; // what people compare (P15.23)

const CREATION = {
  rp: { id: "localhost", name: "Agatha" },
  user: { id: "AQI", name: "p_luis", displayName: "p_luis · Acme" },
  challenge: "BwgJ",
  pubKeyCredParams: [{ type: "public-key" as const, alg: -7 }],
  excludeCredentials: [{ type: "public-key" as const, id: "AQID" }],
  authenticatorSelection: { residentKey: "required" as const, requireResidentKey: true, userVerification: "required" as const },
  attestation: "none" as const,
  timeout: 1000,
};

function posted(calls: Call[]): unknown[] {
  return calls.filter((c) => c.method === "POST").map((c) => c.body);
}

function member(person: string): HTMLElement {
  const found = screen.getAllByTestId("member").find((m) => m.dataset.person === person);
  if (found === undefined) {
    throw new Error(`no member ${person}`);
  }
  return found;
}

function pending(person: string): HTMLElement {
  const found = screen.getAllByTestId("pending").find((m) => m.dataset.person === person);
  if (found === undefined) {
    throw new Error(`no pending invitation for ${person}`);
  }
  return found;
}

function signParams(url: string): (string | null)[] {
  const params = new URL(url, "http://localhost").searchParams;
  return [params.get("draft"), params.get("back")];
}

afterEach(() => cleanup());

describe("SettingsPage", () => {
  it("lists the signed-in devices and signs one out", async () => {
    const device = (id: string, name: string, current: boolean): AccountSession => ({
      id,
      device: name,
      logins: [],
      created_ms: 1792569600000,
      used_ms: 1792569600000,
      expires_ms: 1792569600000 + 30 * 86400000,
      current,
    });
    const { calls } = show(VIEW, {
      devices: [device("as_1", "Laptop browser", true), device("as_2", "Old browser", false)],
      section: "account",
    });
    const devices = await screen.findByTestId("devices");
    await within(devices).findByText("Old browser");
    expect(devices.textContent).toContain("30 days after its last use");
    expect(within(devices).getByText("This device")).toBeTruthy();
    const old = devices.querySelector('[data-session="as_2"]') as HTMLElement;
    fireEvent.click(within(old).getByRole("button", { name: "Sign out this device" }));
    await waitFor(() => expect(within(devices).queryByText("Old browser")).toBeNull());
    expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/account/sessions/as_2")).toBe(true);
    expect(within(devices).getByText("That device is signed out.")).toBeTruthy();
  });

  it("lists members with their roles and keys, as core read them", async () => {
    show(VIEW);
    await screen.findAllByTestId("member");
    const luis = within(member("p_luis"));
    expect(luis.getByText("you")).toBeTruthy();
    const roles = luis.getAllByTestId("role").map((r) => r.textContent);
    expect(roles).toEqual(["admin whole projectRevoke", "dev whole projectRevoke"]);
    // Your own passkeys are in My account only (P15.21); your computers stay here.
    const keys = luis.getAllByTestId("key");
    expect(keys.map((k) => k.dataset.class)).toEqual(["node"]);
    expect(within(keys[0]!).getByText("n_luis_mac · this computer · active")).toBeTruthy();
    expect(luis.getByRole("link", { name: "My account" }).getAttribute("href")).toBe("/settings/account");

    const ana = within(member("p_ana"));
    expect(ana.getByText("No keys: this person cannot sign yet.")).toBeTruthy();
    expect(ana.getByTestId("role").textContent).toBe("dev Phase 4 (11111111)Revoke");
    // Invitations and adding people are their own section.
    expect(ana.queryByRole("button", { name: "Invite to create a passkey" })).toBeNull();
    expect(screen.queryByTestId("passkeys")).toBeNull();
    expect(screen.queryByTestId("add-person")).toBeNull();
    expect(screen.queryByTestId("limit")).toBeNull();
  });

  it("shows each role of a member once", async () => {
    show(VIEW);
    await screen.findAllByTestId("member");
    for (const m of VIEW.members) {
      const card = member(m.person);
      const tags = [...card.querySelectorAll(".tag")].map((tag) => tag.textContent).filter((text) => text !== "you");
      expect(tags).toEqual(m.roles.map((role) => role.role));
    }
  });

  it("confirms a revocation with core's warnings before it makes the draft", async () => {
    const first = show(VIEW, { section: "account" });
    const passkey = (await within(await screen.findByTestId("passkeys")).findAllByTestId("key"))[0]!;
    fireEvent.click(within(passkey).getByRole("button", { name: "Revoke" }));
    const confirm = within(passkey).getByRole("alertdialog", { name: "Revoke key k_luis_4237b0bf?" });
    const warnings = within(confirm).getAllByRole("listitem").map((li) => li.textContent);
    expect(warnings).toEqual([
      "It is the last passkey of p_luis: p_luis cannot sign anything until an admin registers a new one.",
      "Nobody else holds admin for the project with a passkey: nobody could add persons, keys or roles again, and the project could not recover a lost passkey.",
      "Nobody else holds decider for the project with a passkey: nobody could sign the project's decisions.",
    ]);
    fireEvent.click(within(confirm).getByRole("button", { name: "Keep it" }));
    expect(within(passkey).queryByRole("alertdialog")).toBeNull();
    expect(posted(first.calls)).toEqual([]);
    cleanup();

    const { calls, navigate } = show(VIEW);
    await screen.findAllByTestId("member");
    const nodeKey = within(member("p_luis")).getAllByTestId("key")[0]!;
    fireEvent.click(within(nodeKey).getByRole("button", { name: "Revoke" }));
    const dialog = within(nodeKey).getByRole("alertdialog");
    expect(within(dialog).getByText("It is this computer's own key.")).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([{ type: "key.revoked", data: { key: "k_luis_mac" } }]);
    expect(signParams(navigate.mock.calls[0]![0])).toEqual(["11111111", "/settings/members"]);
  });

  it("revokes a role after its warning", async () => {
    const { calls, navigate } = show(VIEW);
    await screen.findAllByTestId("member");
    const admin = within(member("p_luis")).getAllByTestId("role")[0]!;
    fireEvent.click(within(admin).getByRole("button", { name: "Revoke" }));
    const confirm = within(admin).getByRole("alertdialog", { name: "Revoke admin of p_luis (whole project)?" });
    expect(within(confirm).getByTestId("warnings").textContent).toContain("Nobody else holds admin");
    fireEvent.click(within(confirm).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([{ type: "role.revoked", data: { person: "p_luis", role: "admin", scope: "team" } }]);
  });

  it("adds a person from the terminal on a local node: the commands, no form (record 0179)", async () => {
    show(VIEW, { section: "invitations" });
    const terminal = await screen.findByTestId("add-from-terminal");
    expect(terminal.textContent).toContain(`agatha person add --person p_<name> --name <name> --project ${TEAM}`);
    expect(terminal.textContent).toContain(`agatha role grant --person p_<name> --role dev --project ${TEAM}`);
    expect(screen.queryByTestId("add-person")).toBeNull();
    expect(screen.queryByTestId("pending-invitations")).toBeNull();
    expect(screen.queryByTestId("email-invite")).toBeNull();
  });

  it("shows three parts in Invitations on a server: invite, the invitations, a new device's link (record 0179)", async () => {
    show(VIEW, { section: "invitations", hosted: true });
    expect(await screen.findByTestId("email-invite")).toBeTruthy();
    expect(screen.getByTestId("device-link")).toBeTruthy();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Invite a person",
      "Sign-in link for a new device",
    ]);
    for (const gone of ["add-person", "pending-invitations", "add-from-terminal", "waiting", "limit-fold"]) {
      expect(screen.queryByTestId(gone)).toBeNull();
    }
    expect(screen.queryByRole("button", { name: "Invite to create a passkey" })).toBeNull();
    // A member with no passkey yet gets a sign-in link too: they create it when they first sign.
    const options = [...within(screen.getByTestId("device-link")).getByLabelText("Member").querySelectorAll("option")];
    expect(options.map((o) => o.value)).toContain("p_ana");
  });

  it("grants a role from a member's card", async () => {
    const { calls, navigate } = show(VIEW);
    await screen.findAllByTestId("member");
    const ana = within(member("p_ana"));
    fireEvent.change(ana.getByLabelText("Role"), { target: { value: "observer" } });
    fireEvent.click(ana.getByRole("button", { name: "Grant role" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([{ type: "role.granted", data: { person: "p_ana", role: "observer", scope: "team" } }]);
  });

  it("gives the person a link for a passkey on another device, from Account", async () => {
    show(VIEW, { section: "account" });
    fireEvent.click(await within(await screen.findByTestId("passkeys")).findByRole("button", { name: "Add a passkey" }));
    fireEvent.click(screen.getByRole("button", { name: "Add a passkey on another device" }));
    const mine = await within(screen.getByTestId("passkeys")).findByTestId("invitation");
    expect(mine.textContent).toContain("Open this link in the browser where you create the new passkey.");
  });

  it("adds a passkey in this browser and sends its registration to the Sign page", async () => {
    const created: unknown[] = [];
    const credentials: Credentials = {
      create: async (options) => {
        created.push(options);
        const response = {
          clientDataJSON: new Uint8Array([4]).buffer,
          getAuthenticatorData: () => new Uint8Array([5]).buffer,
          getPublicKey: () => new Uint8Array([6]).buffer,
        };
        return { type: "public-key", id: "x", rawId: new Uint8Array([9]).buffer, response } as unknown as Credential;
      },
      get: async () => null,
    };
    const { calls, navigate } = show(VIEW, { credentials, section: "account" });
    fireEvent.click(await within(await screen.findByTestId("passkeys")).findByRole("button", { name: "Add a passkey" }));
    const name = screen.getByLabelText("Passkey name");
    fireEvent.change(name, { target: { value: "YubiKey 5C" } });
    fireEvent.click(screen.getByRole("button", { name: "Add a passkey in this browser" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    const options = (created[0] as CredentialCreationOptions).publicKey;
    // The passkey this authenticator may hold already is excluded.
    expect([...new Uint8Array(options?.excludeCredentials?.[0]?.id as ArrayBuffer)]).toEqual([1, 2, 3]);
    expect(posted(calls)[1]).toEqual({
      credential_id: "CQ",
      client: "BA",
      authenticator: "BQ",
      public_key: "Bg",
      name: "YubiKey 5C",
    });
    expect(signParams(navigate.mock.calls[0]![0])).toEqual(["99999999", "/settings/account"]);
  });

  it("names each passkey with its domain and the date it was added", async () => {
    const named = { ...LUIS_PASSKEY, name: "Chrome · macOS", rp_id: "app.example.com", added_ms: MS };
    show(
      { ...VIEW, members: VIEW.members.map((m) => (m.person === "p_luis" ? { ...m, keys: [named, ...m.keys.slice(1)] } : m)) },
      { section: "account" },
    );
    await within(await screen.findByTestId("passkeys")).findAllByTestId("key");
    const [first] = within(screen.getByTestId("passkeys")).getAllByTestId("key");
    expect(within(first!).getByTestId("key-name").textContent).toBe("Chrome · macOS");
    expect(first!.textContent).toContain("for app.example.com · added 2026-10-21 · signs on this computer · active");
    // The default name is this browser and system, editable before the passkey is made.
    fireEvent.click(screen.getByRole("button", { name: "Add a passkey" }));
    expect((screen.getByLabelText("Passkey name") as HTMLInputElement).maxLength).toBe(64);
  });

  it("says when the authenticator holds one of the person's passkeys already", async () => {
    const credentials: Credentials = {
      create: async () => {
        throw new DOMException("excluded", "InvalidStateError");
      },
      get: async () => null,
    };
    const { navigate } = show(VIEW, { credentials, section: "account" });
    fireEvent.click(await within(await screen.findByTestId("passkeys")).findByRole("button", { name: "Add a passkey" }));
    fireEvent.click(screen.getByRole("button", { name: "Add a passkey in this browser" }));
    const message = await screen.findByTestId("message");
    expect(message.textContent).toContain("This authenticator already holds one of your passkeys");
    expect(navigate).not.toHaveBeenCalled();
  });

  it("offers nothing a person may not sign", async () => {
    const view: MembersView = {
      ...VIEW,
      person: "p_ana",
      actions: [],
      role_scopes: [],
      members: VIEW.members.map((m) => ({
        ...m,
        actions: m.person === "p_ana" ? ["key.registered"] : [],
        keys: m.keys.map((k) => ({ ...k, actions: [] })),
      })),
    };
    // Team is for a person who runs it (P15.17): no member, no form, no button.
    show(view);
    expect(await screen.findByTestId("admin-only")).toBeTruthy();
    expect(screen.queryByTestId("member")).toBeNull();
    expect(screen.queryByTestId("add-person")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByLabelText("Role")).toBeNull();
  });

  it("points to the drafts that wait for a signature", async () => {
    const drafts = [
      { id: id("7"), short: "77777777", type: "role.granted", data: {}, person: "p_ana" },
      { id: id("8"), short: "88888888", type: "person.added", data: {}, person: "p_cruz" },
    ];
    // Members counts the drafts about members and links to Drafts instead of
    // listing them again (P15.21); the newcomers' drafts are on Drafts only.
    show({ ...VIEW, drafts });
    await screen.findAllByTestId("member");
    const [waiting] = screen.getAllByTestId("waiting");
    expect(screen.getAllByTestId("waiting")).toHaveLength(1);
    expect(waiting!.textContent).toContain("Drafts about these people waiting for a passkey: 1.");
    expect(within(waiting!).getByRole("link", { name: "Open Drafts" }).getAttribute("href")).toBe("/sign");
    expect(screen.queryByText(/77777777/)).toBeNull();
  });

  it("lists the team's gates with their rules, trusted evaluators and results", async () => {
    show(VIEW, { gates: GATES, section: "gates" });
    expect(screen.getByRole("heading", { level: 1, name: "Gates" })).toBeTruthy();
    const gates = within(await screen.findByTestId("gates"));
    const [gate] = await gates.findAllByTestId("configured-gate");
    const g = within(gate!);
    expect(g.getByText("close gate 99999999 · strict")).toBeTruthy();
    expect(g.getByText(/Configured by p_luis/)).toBeTruthy();
    const rule = g.getByRole("link", { name: "Core stays independent" });
    expect(rule.getAttribute("href")).toBe(`/t/${TEAM}/decisions/${encodeURIComponent(RULE)}`);
    const rules = within(g.getByTestId("gate-rules")).getAllByRole("listitem").map((li) => li.textContent);
    expect(rules).toEqual(["Core stays independent in force", "Old layers not in force"]);
    expect(g.getByTestId("evaluators").textContent).toBe("Trusted evaluators: k_ci (n_ci · p_luis).");
    expect(g.getByTestId("gate-result").textContent).toBe("Pay without stock: failed (eeeeeeee)");
  });

  it("configures a gate from the rules in force and computer keys, signed on the Sign page", async () => {
    const { calls, navigate } = show(VIEW, { section: "gates" });
    const form = within(await screen.findByTestId("configure-gate"));
    expect(within(screen.getByTestId("gates")).getByText("No gate is configured.")).toBeTruthy();
    fireEvent.change(form.getByLabelText("Point"), { target: { value: "close" } });
    fireEvent.click(form.getByLabelText("Core stays independent"));
    fireEvent.click(form.getByLabelText("requires_evidence evidence_kind=ci result=success"));
    fireEvent.click(form.getByLabelText("Strict: count only the evaluations of its trusted evaluators"));
    expect(form.getByText("A strict gate without trusted evaluators accepts no evaluation.")).toBeTruthy();
    expect((form.getByRole("button", { name: "Configure gate" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(form.getByLabelText("k_luis_mac (n_luis_mac · p_luis)"));
    fireEvent.click(form.getByLabelText("k_ci (n_ci · p_luis)"));
    fireEvent.click(form.getByRole("button", { name: "Configure gate" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(signParams(navigate.mock.calls[0]![0])).toEqual(["11111111", "/settings/gates"]);
    expect(posted(calls)).toEqual([
      {
        type: "gate.configured",
        data: { point: "close", rules: [RULE, id("4")], strict: true, evaluators: ["k_ci", "k_luis_mac"] },
      },
    ]);
  });

  it("replaces a gate from it, without the rules no longer in force", async () => {
    const { calls, navigate } = show(VIEW, { gates: GATES, section: "gates" });
    const gates = within(await screen.findByTestId("gates"));
    expect(await gates.findByRole("heading", { name: "Configure a gate" })).toBeTruthy();
    expect(gates.getByText(/To change a gate, replace it: once that draft is signed, the replaced gate counts at no point\./)).toBeTruthy();
    fireEvent.click(gates.getByRole("button", { name: "Replace this gate" }));
    let form = within(gates.getByTestId("configure-gate"));
    expect(form.getByRole("heading", { name: "Replace gate 99999999" })).toBeTruthy();
    expect(form.getByTestId("replace-note").textContent).toBe(
      "Once this draft is signed, gate 99999999 counts at no point (merge, close or deploy): the new gate takes its place.",
    );
    // Cancelling goes back to a new gate, which replaces none.
    fireEvent.click(form.getByRole("button", { name: "Cancel" }));
    expect(gates.getByRole("heading", { name: "Configure a gate" })).toBeTruthy();
    fireEvent.click(gates.getByRole("button", { name: "Replace this gate" }));
    form = within(gates.getByTestId("configure-gate"));
    expect((form.getByLabelText("Point") as HTMLSelectElement).value).toBe("close");
    expect((form.getByLabelText("Core stays independent") as HTMLInputElement).checked).toBe(true);
    expect(form.getByTestId("dropped-rules").textContent).toBe("Rules no longer in force are left out: Old layers.");
    fireEvent.click(form.getByRole("button", { name: "Configure gate" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([
      {
        type: "gate.configured",
        data: { point: "close", rules: [RULE], strict: true, evaluators: ["k_ci"], replaces: GATE },
      },
    ]);
  });

  it("shows a replaced gate as replaced, the gate that replaced it and what that one enforces now", async () => {
    const NEW_GATE = id("8");
    const SUCCESSOR = id("5");
    const RETIRED = id("3");
    const NEW_LAYERS = {
      version: SUCCESSOR,
      rule: { kind: "layers", layers: ["web/**", "core/**"] },
      origin: "decision.proposed",
      scope: "team",
      in_force: true,
      subject: "New layers",
      state: "signed",
    };
    const gates: GatesView = {
      ...GATES,
      rules: [...GATES.rules, NEW_LAYERS],
      gates: {
        [GATE]: { ...GATES.gates[GATE]!, replaced_by: [NEW_GATE] },
        [NEW_GATE]: {
          point: "close",
          strict: false,
          // A superseded decision, followed to the one that replaced it, and a retired rule.
          rules: [
            { version: DROPPED, in_force: false },
            { version: RETIRED, in_force: false },
          ],
          enforces: [SUCCESSOR],
          replaces: GATE,
          evaluators: [],
          configured_by: { kind: "person", person: "p_luis" },
          ms: MS,
          results: {},
          disputes: [],
        },
      },
      rule_docs: {
        ...GATES.rule_docs,
        [DROPPED]: { ...GATES.rule_docs[DROPPED]!, superseded_by: SUCCESSOR },
        [SUCCESSOR]: NEW_LAYERS,
        [RETIRED]: {
          version: RETIRED,
          rule: { kind: "requires_evidence", evidence_kind: "ci", result: "success" },
          origin: "rule.defined",
          scope: "team",
          in_force: false,
          retired_by: id("b"),
        },
      },
    };
    const { calls, navigate } = show(VIEW, { gates, section: "gates" });
    const shown = within(await screen.findByTestId("gates"));
    const [old, replacing] = await shown.findAllByTestId("configured-gate");
    const o = within(old!);
    expect(old!.dataset.replaced).toBe("true");
    expect(o.getByText("replaced")).toBeTruthy();
    expect(o.getByTestId("gate-replaced-by").textContent).toBe("Replaced by 88888888: it counts at no point.");
    expect(o.queryByRole("button")).toBeNull();
    const r = within(replacing!);
    expect(replacing!.dataset.replaced).toBeUndefined();
    expect(r.getByTestId("gate-replaces").textContent).toBe("Replaces gate 99999999.");
    const listed = within(r.getByTestId("gate-rules")).getAllByRole("listitem").map((li) => li.textContent);
    expect(listed).toEqual(["Old layers not in force", "requires_evidence evidence_kind=ci result=success retired"]);
    expect(r.getByText("Enforces now, in place of a decision it lists that was superseded:")).toBeTruthy();
    const enforced = within(r.getByTestId("gate-enforces")).getAllByRole("listitem").map((li) => li.textContent);
    expect(enforced).toEqual(["New layers in force"]);
    expect(within(r.getByTestId("gate-enforces")).getByRole("link", { name: "New layers" }).getAttribute("href")).toBe(
      `/t/${TEAM}/decisions/${encodeURIComponent(SUCCESSOR)}`,
    );
    expect(shown.getAllByRole("button", { name: "Replace this gate" })).toHaveLength(1);
    // Its replacement starts from the rules in force it enforces now.
    fireEvent.click(r.getByRole("button", { name: "Replace this gate" }));
    const form = within(shown.getByTestId("configure-gate"));
    expect(form.getByRole("heading", { name: "Replace gate 88888888" })).toBeTruthy();
    expect((form.getByLabelText("New layers") as HTMLInputElement).checked).toBe(true);
    expect((form.getByLabelText("Core stays independent") as HTMLInputElement).checked).toBe(false);
    expect(form.getByTestId("dropped-rules").textContent).toBe("Rules no longer in force are left out: Old layers, 33333333.");
    fireEvent.click(form.getByRole("button", { name: "Configure gate" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([
      { type: "gate.configured", data: { point: "close", rules: [SUCCESSOR], strict: false, replaces: NEW_GATE } },
    ]);
  });

  it("offers no gate configuration to a person who may not sign one", async () => {
    show(VIEW, {
      gates: { ...GATES, actions: [], drafts: [{ id: id("7"), short: "77777777", type: "gate.configured", data: {} }] },
      section: "gates",
    });
    const gates = within(await screen.findByTestId("gates"));
    expect(await gates.findByText("Only an admin of the project with a passkey configures gates.")).toBeTruthy();
    expect(gates.queryByTestId("configure-gate")).toBeNull();
    expect(gates.queryByRole("button")).toBeNull();
    expect(gates.getByText("Only an admin of the project with a passkey configures gates.")).toBeTruthy();
    expect(gates.getByTestId("waiting").textContent).toContain("Draft 77777777 (Configure gate) waits for your signature.");
  });

  it("shows an error for the one log whose members call fails, and every other log", async () => {
    const ORG = "org_acme";
    const BROKEN = "tm_broken";
    const orgView: MembersView = {
      ...VIEW,
      team: ORG,
      kind: "organization",
      role_scopes: [{ scope: "organization", title: null }],
      members: [
        {
          person: "p_luis",
          name: "p_luis",
          added_by: id("a"),
          roles: [{ scope: "organization", title: null, role: "admin", warnings: ["no_admin_left"] }],
          keys: [LUIS_PASSKEY],
          actions: ["key.registered"],
        },
      ],
    };
    const api = new Api("tok", async (path) => {
      if (path === "/api") {
        return Response.json({ node: "n_luis_mac", version: "0", teams: [ORG, BROKEN, TEAM], web: true });
      }
      if (path === `/api/t/${ORG}/members`) {
        return Response.json(orgView);
      }
      if (path === `/api/t/${TEAM}/members`) {
        return Response.json(VIEW);
      }
      if (path.endsWith("/gates")) {
        return Response.json(NO_GATES);
      }
      return Response.json({ detail: "Internal Server Error" }, { status: 500 });
    });
    render(<SettingsPage api={api} locale="en" t={translator("en")} navigate={vi.fn()} section="members" />);
    const failed = await screen.findByTestId("log-failed");
    expect(failed.dataset.team).toBe(BROKEN);
    expect(failed.textContent).toContain("tm_broken could not be read");
    const sections = document.querySelectorAll<HTMLElement>("section.team-settings");
    expect([...sections].map((s) => s.dataset.team)).toEqual([ORG, BROKEN, TEAM]);
    expect(screen.getByText("Organization org_acme")).toBeTruthy();
    expect(screen.getByText("Project tm_acme")).toBeTruthy();
    const org = within(sections[0]!);
    expect(org.getAllByTestId("role").map((r) => r.textContent)).toEqual(["admin whole organizationRevoke"]);
    expect(within(sections[2]!).getAllByTestId("member")).toHaveLength(2);
  });

  it("translates the page", async () => {
    show(VIEW, { locale: "es", gates: GATES, section: "gates" });
    await screen.findByTestId("gates");
    expect(screen.getByRole("heading", { level: 1, name: "Controles" })).toBeTruthy();
    expect(await screen.findByText("Control close 99999999 · estricto")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Reemplazar este control" })).toBeTruthy();
    cleanup();
    show(VIEW, { locale: "es", section: "account" });
    expect(await screen.findByRole("heading", { name: "Tus passkeys" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Mi cuenta", level: 1 })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Agregar una passkey" }));
    expect(screen.getByRole("button", { name: "Agregar una passkey en este navegador" })).toBeTruthy();
    cleanup();
    show(VIEW, { locale: "pt-BR" });
    await screen.findAllByTestId("member");
    expect(screen.getByRole("heading", { name: "Membros" })).toBeTruthy();
  });
});

describe("My account and the admin sections (P15.16, P15.17, P15.21)", () => {
  it("keeps My account personal: devices, profile and your passkeys, no members and no team changes", async () => {
    show(VIEW, { section: "account" });
    expect(await screen.findByRole("heading", { level: 1, name: "My account" })).toBeTruthy();
    expect(await screen.findByTestId("passkeys")).toBeTruthy();
    const profile = screen.getByTestId("profile");
    expect(within(profile).getByTestId("profile-name").textContent).toBe("p_luis");
    expect(profile.textContent).toContain("p_luis");
    expect(screen.getByTestId("devices")).toBeTruthy();
    expect(screen.queryByTestId("members")).toBeNull();
    expect(screen.queryByTestId("add-person")).toBeNull();
    expect(screen.queryByTestId("gates")).toBeNull();
    // The passkey's name is asked only once the person chooses to add one.
    expect(screen.queryByLabelText("Passkey name")).toBeNull();
  });

  it("shows each member as one line, with ids, keys and role changes folded", async () => {
    show(VIEW);
    expect(await screen.findByRole("heading", { level: 1, name: "Members" })).toBeTruthy();
    await screen.findAllByTestId("member");
    const ana = member("p_ana");
    const more = ana.querySelector("details.member-more") as HTMLDetailsElement;
    expect(more.open).toBe(false);
    expect(within(ana).getByTestId("member-signs").textContent).toBe("No passkey yet: cannot sign");
    expect(within(member("p_luis")).getByTestId("member-signs").textContent).toBe("Signs with a passkey");
    // Outside the fold: no raw id, no key and no form.
    const outside = [...ana.children].filter((c) => c !== more).map((c) => c.textContent).join(" ");
    expect(outside).not.toContain("p_ana");
    expect(outside).toContain("dev");
    for (const part of [...ana.children].filter((c) => c !== more)) {
      expect(part.querySelector("form, [data-testid=key], code")).toBeNull();
    }
    // Members holds one kind of action: no invitations, gates or server here.
    for (const other of ["add-person", "pending-invitations", "gates", "limit-fold", "fold-add-server"]) {
      expect(screen.queryByTestId(other)).toBeNull();
    }
    expect(screen.queryByTestId("not-admin")).toBeNull();
    expect(screen.queryByTestId("admin-only")).toBeNull();
  });

  it("hides the parts that change the team from a person who does not run it", async () => {
    const view: MembersView = {
      ...VIEW,
      person: "p_ana",
      actions: [],
      role_scopes: [],
      members: VIEW.members.map((m) => ({ ...m, actions: [], keys: m.keys.map((k) => ({ ...k, actions: [] })) })),
    };
    for (const section of ["members", "invitations", "gates", "organizations", "setup"] as const) {
      show(view, { section });
      expect(await screen.findByTestId("admin-only")).toBeTruthy();
      expect(screen.queryByTestId("member")).toBeNull();
      for (const fold of ["add-person", "pending-invitations", "fold-add-server", "gates", "limit-fold", "new-organization", "command"]) {
        expect(screen.queryByTestId(fold)).toBeNull();
      }
      cleanup();
    }
    // What is the person's own stays theirs.
    show(view, { section: "account" });
    expect(await screen.findByTestId("passkeys")).toBeTruthy();
    expect(screen.queryByTestId("admin-only")).toBeNull();
    cleanup();
    show(view, { section: "appearance" });
    expect(await screen.findByTestId("appearance")).toBeTruthy();
    expect(screen.queryByTestId("admin-only")).toBeNull();
  });

  it("renders each admin section for an admin", async () => {
    const shows: [SettingsSection, string, string][] = [
      ["members", "Members", "members"],
      ["invitations", "Invitations", "add-from-terminal"],
      ["gates", "Gates", "gates"],
      ["organizations", "Organizations", "org-none"],
      ["setup", "Setup", "connections-agents"],
    ];
    for (const [section, title, part] of shows) {
      show(VIEW, { section });
      expect(await screen.findByRole("heading", { level: 1, name: title })).toBeTruthy();
      expect(await screen.findByTestId(part)).toBeTruthy();
      expect(screen.queryByTestId("admin-only")).toBeNull();
      cleanup();
    }
  });

  it("prefills the founder of a new organization with the signed-in person", async () => {
    const { calls } = show(VIEW, { section: "organizations" });
    fireEvent.click(await screen.findByRole("button", { name: "Create an organization" }));
    const form = within(screen.getByTestId("new-organization"));
    expect(form.queryByLabelText("Your person id (p_…)")).toBeNull();
    expect(form.getByTestId("org-founder").textContent).toBe("Founder: p_luis, the person signed in.");
    fireEvent.change(form.getByLabelText("Name"), { target: { value: "Acme" } });
    fireEvent.change(form.getByLabelText("Empty git repository for the organization log"), { target: { value: "/srv/org.git" } });
    fireEvent.click(form.getByRole("button", { name: "Draft the organization" }));
    await waitFor(() => expect(form.getByRole("link", { name: "Continue" }).getAttribute("href")).toBe("/register"));
    expect(calls.find((c) => c.path === "/api/organizations")?.body).toEqual({
      organization: "org_acme",
      name: "Acme",
      person: "p_luis",
      log_remote: "/srv/org.git",
    });
  });
});

describe("Add a server", () => {
  afterEach(cleanup);

  const SERVER_MEMBER = {
    person: SERVER,
    name: "Agatha server",
    added_by: id("7"),
    roles: [{ scope: "team", title: null, role: "observer", warnings: [] }],
    keys: [],
    actions: ["key.registered"],
  };
  const ORIGIN = "https://app.example.com";

  function steps(): Record<string, string | undefined> {
    return Object.fromEntries(screen.getAllByTestId("server-step").map((s) => [s.dataset.step, s.dataset.state]));
  }

  it("adds the origin, then the person with the observer role, one draft at a time", async () => {
    const { calls, navigate } = show(VIEW, { section: "setup" });
    const server = within(await screen.findByTestId("add-server"));
    expect(steps()).toEqual({ origin: "todo", person: "todo", passkey: "todo", keys: "todo", revoke: "todo" });
    fireEvent.change(server.getByLabelText("Address (origin)"), { target: { value: ORIGIN } });
    fireEvent.click(server.getByRole("button", { name: "Add the address" }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=11111111&back=%2Fsettings%2Fsetup"));
    expect(posted(calls)).toEqual([{ type: "team.origin_added", data: { origin: ORIGIN } }]);

    cleanup();
    const next = show({ ...VIEW, origins: ["http://localhost:7340", ORIGIN] }, { section: "setup" });
    const again = within(await screen.findByTestId("add-server"));
    expect(steps().origin).toBe("done");
    expect(again.getByText(`${ORIGIN} is an address of this project.`)).toBeTruthy();
    fireEvent.click(again.getByRole("button", { name: "Add it as an observer" }));
    await waitFor(() => expect(next.navigate).toHaveBeenCalledWith("/sign?draft=11111111&back=%2Fsettings%2Fsetup"));
    expect(posted(next.calls)).toEqual([
      { type: "person.added", data: { person: SERVER, name: "Agatha server" } },
      { type: "role.granted", data: { person: SERVER, role: "observer", scope: "team" } },
    ]);
  });

  it("registers the temporary passkey only when the fingerprints match", async () => {
    const view = { ...VIEW, origins: [ORIGIN], members: [...VIEW.members, SERVER_MEMBER] };
    const { calls, navigate } = show(view, { section: "setup" });
    const server = within(await screen.findByTestId("add-server"));
    expect(steps()).toMatchObject({ origin: "done", person: "done", passkey: "todo" });
    expect(server.getByTestId("command").textContent).toContain(`agatha key request --presence --person ${SERVER}`);
    const token = server.getByLabelText("Request token from the server");

    // Does not match: nothing is drafted, and the token is cleared.
    fireEvent.change(token, { target: { value: "agatha-key-request.v1.abc" } });
    fireEvent.click(server.getByRole("button", { name: "Show the fingerprint" }));
    expect((await server.findByTestId("server-fingerprint")).textContent).toBe(PHRASE);
    fireEvent.click(server.getByRole("button", { name: "It does not match" }));
    expect(await server.findByText(/Nothing was registered/)).toBeTruthy();
    expect(server.queryByTestId("server-fingerprint")).toBeNull();
    expect((token as HTMLTextAreaElement).value).toBe("");
    expect(posted(calls)).toEqual([{ token: "agatha-key-request.v1.abc", matches: false }]);

    // Matches: the key.registered draft, signed on the Sign page.
    fireEvent.change(token, { target: { value: "agatha-key-request.v1.abc" } });
    fireEvent.click(server.getByRole("button", { name: "Show the fingerprint" }));
    fireEvent.click(await server.findByRole("button", { name: "It matches" }));
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=77777777&back=%2Fsettings%2Fsetup"));
    expect(posted(calls).slice(1)).toEqual([
      { token: "agatha-key-request.v1.abc", matches: false },
      { token: "agatha-key-request.v1.abc", matches: true },
    ]);
  });

  it("waits for the server's keys, then revokes the temporary passkey", async () => {
    const key = (k: string, keyClass: "presence" | "node" | "encryption", active = true) => ({
      key: k,
      key_class: keyClass,
      person: SERVER,
      registered_by: id("8"),
      ...(active ? {} : { revoked_by: id("9") }),
      active,
      actions: active ? ["key.revoked"] : [],
      warnings: [],
      this_node: false,
      on_this_node: false,
    });
    const temporary = key("k_agatha_server_0a1b2c3d", "presence");
    const waiting = { ...SERVER_MEMBER, keys: [temporary] };
    show({ ...VIEW, origins: [ORIGIN], members: [...VIEW.members, waiting] }, { section: "setup" });
    await screen.findByTestId("add-server");
    expect(steps()).toMatchObject({ passkey: "done", keys: "todo" });
    expect(screen.getByText(/Waiting for the server's computer key/)).toBeTruthy();

    cleanup();
    const keys = [temporary, key("k_server_node", "node"), key("k_server_enc", "encryption")];
    const { calls, navigate } = show({ ...VIEW, origins: [ORIGIN], members: [...VIEW.members, { ...SERVER_MEMBER, keys }] }, { section: "setup" });
    const server = within(await screen.findByTestId("add-server"));
    expect(steps()).toMatchObject({ keys: "done", revoke: "todo" });
    fireEvent.click(server.getByRole("button", { name: "Revoke k_agatha_server_0a1b2c3d" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([{ type: "key.revoked", data: { key: "k_agatha_server_0a1b2c3d" } }]);

    cleanup();
    const revoked = [key("k_agatha_server_0a1b2c3d", "presence", false), ...keys.slice(1)];
    show({ ...VIEW, origins: [ORIGIN], members: [...VIEW.members, { ...SERVER_MEMBER, keys: revoked }] }, { section: "setup" });
    expect(await screen.findByTestId("server-done")).toBeTruthy();
  });
});

describe("the theme cards of Appearance (decision 0181)", () => {
  afterEach(() => {
    window.localStorage.clear();
    document.documentElement.removeAttribute("data-theme");
  });

  function appearance(locale: "en" | "es" | "pt-BR") {
    const api = new Api("tok", async () => Response.json({ node: "n", version: "0", teams: [], web: true }));
    render(<SettingsPage api={api} locale={locale} t={translator(locale)} section="appearance" chosenLocale={null} onLocale={vi.fn()} />);
  }

  it("are one radio group of ten cards, each drawn in its own look with a title, a button and a mark", () => {
    appearance("en");
    const group = screen.getByRole("group", { name: "Theme" });
    const radios = within(group).getAllByRole("radio") as HTMLInputElement[];
    expect(radios.map((radio) => radio.value)).toEqual([
      "system",
      "ours-light",
      "ours-dark",
      "corporate",
      "hacker3000",
      "sunset",
      "abyss",
      "grass",
      "synthwave",
      "contrast",
    ]);
    // One name per radio, so arrow keys move within one group (native radios).
    expect(new Set(radios.map((radio) => radio.name))).toEqual(new Set(["theme"]));
    const cards = radios.map((radio) => radio.closest("label")!);
    expect(cards.map((card) => card.querySelector(".swatch-name")?.textContent)).toEqual([
      "Cool design by ourselves",
      "Cool design by ourselves",
      "Cool design by ourselves",
      "Corporate bored",
      "Hacker3000",
      "Melancholic poetic sunset",
      "Deep work abyss",
      "Touch grass",
      "Synthwave overtime",
      "No-excuses contrast",
    ]);
    expect(cards.map((card) => card.querySelector(".swatch-tagline")?.textContent)).toEqual([
      "Light or dark, as your soul is.",
      "Always light.",
      "Always dark.",
      "Per my last email.",
      "I'm in.",
      "Every merge is a small goodbye.",
      "Notifications can't swim this deep.",
      "Ship it, then go outside.",
      "Deploying at 2 a.m. like it's 1986.",
      "Readable from the back of the room.",
    ]);
    const previews = [...group.querySelectorAll<HTMLElement>(".swatch-preview")];
    expect(previews.every((preview) => preview.getAttribute("aria-hidden") === "true")).toBe(true);
    expect(previews.map((preview) => [...preview.querySelectorAll(".preview")].map((p) => p.getAttribute("data-theme")).join("+"))).toEqual([
      "ours-light+ours-dark",
      "ours-light",
      "ours-dark",
      "corporate",
      "hacker3000",
      "sunset",
      "abyss",
      "grass",
      "synthwave",
      "contrast",
    ]);
    for (const preview of group.querySelectorAll(".preview")) {
      expect(preview.querySelector(".preview-bar")).toBeTruthy();
      expect(preview.querySelector(".preview-title")?.textContent).toBe("Aa");
      expect(preview.querySelector(".preview-primary")).toBeTruthy();
    }
    expect((within(group).getByDisplayValue("system") as HTMLInputElement).checked).toBe(true);
    fireEvent.click(within(group).getByDisplayValue("hacker3000"));
    expect(document.documentElement.getAttribute("data-theme")).toBe("hacker3000");
    expect(window.localStorage.getItem("agatha.theme")).toBe("hacker3000");
  });

  it("keeps the names in English and translates the taglines", () => {
    appearance("es");
    const cards = within(screen.getByRole("group", { name: "Tema" }))
      .getAllByRole("radio")
      .map((radio) => (radio as HTMLInputElement).closest("label")!);
    expect(cards[3]!.querySelector(".swatch-name")?.textContent).toBe("Corporate bored");
    expect(cards.map((card) => card.querySelector(".swatch-tagline")?.textContent)).toEqual([
      "Claro u oscuro, como tu alma.",
      "Siempre claro.",
      "Siempre oscuro.",
      "Según mi último correo.",
      "Estoy dentro.",
      "Cada merge es una pequeña despedida.",
      "Las notificaciones no nadan tan hondo.",
      "Publícalo y sal a tomar aire.",
      "Desplegando a las 2 a. m. como si fuera 1986.",
      "Se lee desde el fondo de la sala.",
    ]);
    cleanup();
    appearance("pt-BR");
    const taglines = [...screen.getByRole("group", { name: "Tema" }).querySelectorAll(".swatch-tagline")].map((t) => t.textContent);
    expect(taglines[4]).toBe("Estou dentro.");
    expect(taglines[7]).toBe("Publique e vá lá fora.");
  });

  it("shows the migrated look of a choice stored before decision 0181", () => {
    window.localStorage.setItem("agatha.theme", "terminal");
    appearance("en");
    expect((within(screen.getByRole("group", { name: "Theme" })).getByDisplayValue("hacker3000") as HTMLInputElement).checked).toBe(true);
  });
});

describe("Setup and Appearance (P15.17, P15.21)", () => {
  afterEach(cleanup);

  it("shows Setup read-only once, with the commands that set each part up folded as help", async () => {
    show(VIEW, { section: "setup" });
    expect(await screen.findByRole("heading", { level: 1, name: "Setup" })).toBeTruthy();
    const parts = ["connections-agents", "connections-servers", "connections-trackers", "connections-github"];
    for (const part of parts) {
      const section = within(await screen.findByTestId(part));
      const help = section.getByTestId("setup-help") as HTMLDetailsElement;
      expect(help.open).toBe(false);
      expect(within(help).getByText("How to set it up", { selector: "summary" })).toBeTruthy();
      expect(within(help).getAllByTestId("command").length).toBeGreaterThan(0);
    }
    expect(screen.getAllByTestId("read-only")).toHaveLength(1);
    expect(screen.getByTestId("read-only").textContent).toContain("this page cannot change it yet");
    const commands = screen.getAllByTestId("command").map((c) => c.querySelector("code")?.textContent);
    expect(commands).toContain("agatha hooks install --tool claude-code");
    expect(commands).toContain("agatha shortcut poll");
    expect(commands).toContain("agatha ingest ci");
    // Adding a server, the one part with an API, is folded under Registered servers.
    expect(within(screen.getByTestId("connections-servers")).getByTestId("fold-add-server")).toBeTruthy();
  });

  it("shows the repositories in Setup too: linked repositories, the log's sync and the baseline", async () => {
    show(VIEW, { section: "setup", locale: "es" });
    expect(await screen.findByRole("heading", { level: 1, name: "Instalación" })).toBeTruthy();
    for (const part of ["repos-linked", "repos-log", "repos-baseline"]) {
      expect(await screen.findByTestId(part)).toBeTruthy();
    }
    expect(screen.getByTestId("read-only").textContent).toContain("Solo lectura");
    expect(within(screen.getByTestId("repos-log")).getByTestId("command").textContent).toContain("agatha sync");
    expect(within(screen.getByTestId("repos-baseline")).getAllByTestId("command")[0]!.textContent).toContain(
      "agatha baseline graph",
    );
  });

  it("chooses the theme and the language of this browser", async () => {
    const onLocale = vi.fn();
    const api = new Api("tok", async () => Response.json({ node: "n", version: "0", teams: [], web: true }));
    render(
      <SettingsPage api={api} locale="en" t={translator("en")} section="appearance" chosenLocale={null} onLocale={onLocale} />,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Appearance" })).toBeTruthy();
    const theme = within(screen.getByRole("group", { name: "Theme" }));
    expect((theme.getByDisplayValue("system") as HTMLInputElement).checked).toBe(true);
    fireEvent.click(theme.getByLabelText(/Always dark/));
    expect(document.documentElement.getAttribute("data-theme")).toBe("ours-dark");
    expect((theme.getByLabelText(/Always dark/) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(theme.getByLabelText(/as your soul is/));
    expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
    const language = within(screen.getByRole("group", { name: "Language" }));
    expect((language.getByLabelText("The browser's language") as HTMLInputElement).checked).toBe(true);
    fireEvent.click(language.getByLabelText("Español"));
    expect(onLocale).toHaveBeenCalledWith("es");
    expect(screen.queryByTestId("admin-only")).toBeNull();
  });
});
