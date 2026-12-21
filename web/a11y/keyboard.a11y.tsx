// P15.7, keyboard: every control of every view is reached by Tab and shows where
// the focus is; and a keyboard-only path through sign-in, the inbox, signing and
// Settings, where the passkey buttons are pressed from the keyboard.

import { cleanup, render, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { userEvent } from "vitest/browser";

import { Api } from "../src/api";
import { translator } from "../src/i18n";
import { InboxPage } from "../src/InboxPage";
import { LoginPage } from "../src/LoginPage";
import { SettingsPage } from "../src/SettingsPage";
import { SignPage } from "../src/SignPage";
import { StartPage } from "../src/StartPage";
import type { Credentials } from "../src/webauthn";
import { DRAFTS, EMPTY_INFO, ORG, PERSON, TEAM, onboarding } from "./fixtures";
import { THEMES, close, fixtureNode, open } from "./harness";
import { VIEWS, type Routes } from "./views";

const t = translator("en");

afterEach(close);

// The controls a person can operate, as the page shows them. Of a group of radio
// buttons only the checked one is a Tab stop (arrow keys move inside the group);
// so is a roving group (`data-roving`, the Decisions map's rows): its one element
// with tabindex 0 is the stop, the arrow keys reach the others.
function controls(): HTMLElement[] {
  const all = document.querySelectorAll<HTMLElement>(
    "a[href], button, input, select, textarea, summary, [tabindex]:not([tabindex='-1'])",
  );
  // checkVisibility: not inside a closed <details>, whose content keeps its boxes.
  return [...all].filter((el) => {
    if ((el as HTMLButtonElement).disabled || !el.checkVisibility()) {
      return false;
    }
    const roving = el.closest("[data-roving]");
    if (roving !== null && el.tabIndex === -1) {
      return roving.querySelector("[tabindex='0']") === null;
    }
    const radio = el as HTMLInputElement;
    if (radio.type === "radio" && radio.name !== "" && !radio.checked) {
      return document.querySelector(`input[type=radio][name="${radio.name}"]:checked`) === null;
    }
    return true;
  });
}

function described(el: Element): string {
  const text = (el.getAttribute("aria-label") ?? el.textContent ?? "").trim().slice(0, 40);
  return `<${el.tagName.toLowerCase()}> "${text}"`;
}

// A focus indicator: the outline of :focus-visible (styles.css), or a shadow.
function focusShown(el: Element): boolean {
  const style = getComputedStyle(el);
  return (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2) || style.boxShadow !== "none";
}

// Tabs from the top of the page until `wanted` holds; every stop on the way must
// show its focus. Returns the element reached.
async function tabTo(wanted: (el: HTMLElement) => boolean, limit = 400): Promise<HTMLElement> {
  (document.activeElement as HTMLElement | null)?.blur();
  for (let n = 0; n < limit; n += 1) {
    await userEvent.tab();
    const el = document.activeElement as HTMLElement;
    expect(focusShown(el), `no visible focus on ${described(el)}`).toBe(true);
    if (wanted(el)) {
      return el;
    }
  }
  throw new Error(`Tab never reached the control after ${limit} stops`);
}

const named = (name: string | RegExp) => (el: HTMLElement) =>
  typeof name === "string" ? el.textContent?.trim() === name : name.test(el.textContent?.trim() ?? "");

describe.each(THEMES)("keyboard, every view, %s theme", (theme) => {
  it.each(VIEWS.map((view) => [view.name, view] as const))("%s: Tab reaches every control, focus shown", async (_, view) => {
    await open(view, theme);
    const wanted = controls();
    const reached = new Set<Element>();
    (document.activeElement as HTMLElement | null)?.blur();
    for (let n = 0; n < wanted.length + 5; n += 1) {
      await userEvent.tab();
      const el = document.activeElement;
      if (el === null || el === document.body) {
        break;
      }
      expect(focusShown(el), `no visible focus on ${described(el)}`).toBe(true);
      reached.add(el);
    }
    expect(wanted.filter((el) => !reached.has(el)).map(described)).toEqual([]);
  });
});

// A passkey that answers every request, as a person touching their authenticator.
function passkey(): Credentials & { asked: string[] } {
  const asked: string[] = [];
  return {
    asked,
    get: async () => {
      asked.push("get");
      const response = {
        clientDataJSON: new Uint8Array([4]).buffer,
        authenticatorData: new Uint8Array([5]).buffer,
        signature: new Uint8Array([48, 69]).buffer,
      };
      return { type: "public-key", id: "x", rawId: new Uint8Array([1, 2, 3]).buffer, response } as unknown as Credential;
    },
    create: async () => {
      asked.push("create");
      const response = {
        clientDataJSON: new Uint8Array([4]).buffer,
        getAuthenticatorData: () => new Uint8Array([5]).buffer,
        getPublicKey: () => new Uint8Array([6]).buffer,
      };
      return { type: "public-key", id: "x", rawId: new Uint8Array([9]).buffer, response } as unknown as Credential;
    },
  };
}

const REQUEST = { challenge: "BwgJ", rpId: "localhost", allowCredentials: [], userVerification: "required", timeout: 1000 };
const CREATION = {
  rp: { id: "localhost", name: "Agatha" },
  user: { id: "AQID", name: PERSON, displayName: PERSON },
  challenge: "BwgJ",
  pubKeyCredParams: [{ type: "public-key", alg: -7 }],
  excludeCredentials: [],
  authenticatorSelection: { residentKey: "required", requireResidentKey: true, userVerification: "required" },
  attestation: "none",
  timeout: 1000,
};

function api(routes: Routes) {
  const node = fixtureNode(routes);
  const calls: string[] = [];
  const fetcher = (input: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? "GET"} ${decodeURIComponent(input.split("?")[0] ?? "")}`);
    return node.fetcher(input, init);
  };
  return { api: new Api("fixture-token", fetcher), calls, unanswered: node.unanswered };
}

const view = (name: string) => VIEWS.find((v) => v.name === name)!;

describe("keyboard only: sign-in, inbox, signing, Settings, Get started", () => {
  it("signs in with the passkey button from the keyboard", async () => {
    const { api: node, calls } = api({ "POST /api/login/options": { publicKey: REQUEST }, "POST /api/login": {} });
    const credentials = passkey();
    const onSignedIn = vi.fn();
    render(<LoginPage t={t} api={node} credentials={credentials} onSignedIn={onSignedIn} />);
    await tabTo(named("Sign in with a passkey"));
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(onSignedIn).toHaveBeenCalled());
    expect(credentials.asked).toEqual(["get"]);
    expect(calls).toContain("POST /api/login");
  });

  it("acts on an inbox item from the keyboard", async () => {
    const { api: node, calls, unanswered } = api({
      ...view("inbox, full").routes,
      [`POST /api/t/${TEAM}/drafts`]: { draft: DRAFTS[0] },
    });
    const navigate = vi.fn<(url: string) => void>();
    render(<InboxPage api={node} locale="en" t={t} navigate={navigate} />);
    // Tab once the items are there: while the inbox loads, the page has no control yet.
    await waitFor(() => expect(document.querySelector('[data-testid="inbox-item"]')).not.toBeNull());
    await tabTo(named(/^Sign: /));
    await userEvent.keyboard("{Enter}");
    // The preview before signing takes the focus on "Continue to sign".
    await waitFor(() => expect(document.activeElement?.textContent).toBe("Continue to sign"));
    expect(calls).not.toContain(`POST /api/t/${TEAM}/drafts`);
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(expect.stringMatching(/^\/sign\?draft=/)));
    expect(calls).toContain(`POST /api/t/${TEAM}/drafts`);
    expect(unanswered).toEqual([]);
  });

  it("signs a draft with the passkey button from the keyboard", async () => {
    // The first "Sign" button: the decision's draft, signed on its own.
    const access = DRAFTS[0]!;
    const { api: node, calls } = api({
      "GET /api/drafts": { drafts: DRAFTS },
      "POST /api/webauthn/sign/options": { draft: access, publicKey: REQUEST },
      [`POST /api/drafts/${access.id}/signature`]: {
        status: 201,
        body: { id: access.id, team: TEAM, status: "valid", reason: "", detail: "", duplicate: false },
      },
    });
    const credentials = passkey();
    render(<SignPage api={node} locale="en" t={t} credentials={credentials} />);
    await waitFor(() => expect(document.body.textContent).toContain("Runbook"));
    await tabTo(named("Sign"));
    await userEvent.keyboard(" ");
    await waitFor(() => expect(calls).toContain(`POST /api/drafts/${access.id}/signature`));
    expect(credentials.asked).toEqual(["get"]);
  });

  it("founds the organization on Get started from the keyboard", async () => {
    let asked: unknown = null;
    const { api: node } = api({
      "GET /api": EMPTY_INFO,
      "GET /api/onboarding": onboarding("organization"),
      "POST /api/organizations": (body: unknown) => {
        asked = body;
        return { draft: { ...DRAFTS[0]!, type: "organization.created" }, page: "register" };
      },
    });
    const navigate = vi.fn<(url: string) => void>();
    render(<StartPage api={node} locale="en" t={t} navigate={navigate} pollMs={0} />);
    await waitFor(() => expect(document.body.textContent).toContain("Step 1 of 6"));
    const label = (text: string) => (el: HTMLElement) =>
      el.tagName === "INPUT" && (el as HTMLInputElement).labels?.[0]?.textContent === text;
    await tabTo(label("Name"));
    await userEvent.keyboard("Acme");
    await userEvent.tab(); // the id, which follows the name
    await userEvent.tab();
    await userEvent.keyboard("p_luis"); // Tab selected the field's text: typing replaces it
    await userEvent.tab();
    await userEvent.keyboard("git@example.test:acme/log.git{Enter}");
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(expect.stringMatching(/^\/register\?back=/)));
    expect(asked).toEqual({ organization: "org_acme", name: "Acme", person: "p_luis", log_remote: "git@example.test:acme/log.git" });
  });

  it("adds a passkey in Settings from the keyboard", async () => {
    const registered = { key: "k_luis_new", draft: { ...DRAFTS[2]!, type: "key.registered", short: "99999999" } };
    const { api: node, calls } = api({
      ...view("settings").routes,
      [`POST /api/t/${ORG}/webauthn/register/options`]: { publicKey: CREATION },
      [`POST /api/t/${ORG}/webauthn/register/verify`]: registered,
      [`POST /api/t/${TEAM}/webauthn/register/options`]: { publicKey: CREATION },
      [`POST /api/t/${TEAM}/webauthn/register/verify`]: registered,
    });
    const credentials = passkey();
    const navigate = vi.fn<(url: string) => void>();
    render(<SettingsPage api={node} locale="en" t={t} navigate={navigate} credentials={credentials} />);
    await waitFor(() => expect(document.body.textContent).toContain("MacBook"));
    // "Add a passkey" asks for its name first: type a name, then Tab on to the button.
    await tabTo((el) => el.tagName === "BUTTON" && el.textContent === "Add a passkey");
    await userEvent.keyboard("{Enter}");
    const field = await tabTo((el) => el.tagName === "INPUT" && (el as HTMLInputElement).labels?.[0]?.textContent?.includes("Passkey name") === true);
    await userEvent.keyboard("YubiKey");
    expect((field as HTMLInputElement).value).toBe("YubiKey");
    await userEvent.tab();
    expect(document.activeElement?.textContent).toBe("Add a passkey in this browser");
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(navigate).toHaveBeenCalledWith(expect.stringMatching(/^\/sign\?draft=99999999/)));
    expect(credentials.asked).toEqual(["create"]);
    expect(calls.some((c) => c.endsWith("/webauthn/register/verify"))).toBe(true);
    cleanup();
  });
});
