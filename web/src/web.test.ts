import { readFileSync } from "node:fs";

import { describe, expect, it, vi } from "vitest";

import { Api, codeFromLocation, localhostUrl, whenShown } from "./api";
import { decode, encode } from "./base64url";
import { anchorHref, anchorLabel, keyText, violationText } from "./gates";
import { translator } from "./i18n";
import { rows, shortId } from "./present";
import { moved } from "./queue";
import { visibleSections } from "./Sidebar";
import {
  APP_PATHS,
  ENTITY_KINDS,
  SETTINGS_SECTIONS,
  isAppPath,
  redirectPath,
  settingsPath,
  settingsSection,
  workPath,
  workView,
  backFrom,
  taskFrom,
  workFrom,
  decisionPath,
  historyAnchor,
  historyPath,
  historyQuery,
  initiativePath,
  linkCommand,
  route,
  signPath,
  taskPath,
} from "./routes";
import { implementationTitle, taskChanges } from "./tasks";
import recorded from "./fixtures/attestation-none.json";
import { createPasskey, type Credentials, deviceName, PasskeyBusy, PasskeyError, signChallenge } from "./webauthn";

describe("base64url", () => {
  it("round-trips bytes without padding", () => {
    const bytes = new Uint8Array([0, 1, 250, 251, 252, 253, 254, 255]);
    const text = encode(bytes);
    expect(text).toBe("AAH6-_z9_v8");
    expect([...decode(text)]).toEqual([...bytes]);
    expect(() => decode("AAH6+/z9")).toThrow();
    expect(() => decode("A")).toThrow();
  });
});

function fakeCredentials(response: object, rawId = new Uint8Array([1, 2, 3])): Credentials & { calls: unknown[] } {
  const calls: unknown[] = [];
  const credential = { type: "public-key", id: "x", rawId: rawId.buffer, response };
  return {
    calls,
    create: async (options) => {
      calls.push(options);
      return credential as unknown as Credential;
    },
    get: async (options) => {
      calls.push(options);
      return credential as unknown as Credential;
    },
  };
}

describe("webauthn", () => {
  it("decodes creation options and encodes the registration", async () => {
    const credentials = fakeCredentials({
      clientDataJSON: new Uint8Array([4]).buffer,
      getAuthenticatorData: () => new Uint8Array([5]).buffer,
      getPublicKey: () => new Uint8Array([6]).buffer,
    });
    const registration = await createPasskey(credentials, {
      rp: { id: "localhost", name: "Agatha" },
      user: { id: "AQI", name: "p_luis", displayName: "p_luis · Team" },
      challenge: "BwgJ",
      pubKeyCredParams: [{ type: "public-key", alg: -7 }],
      authenticatorSelection: { residentKey: "required", requireResidentKey: true, userVerification: "required" },
      attestation: "none",
      timeout: 1000,
    });
    expect(registration).toEqual({ credential_id: "AQID", client: "BA", authenticator: "BQ", public_key: "Bg" });
    const options = (credentials.calls[0] as CredentialCreationOptions).publicKey;
    expect([...new Uint8Array(options?.challenge as ArrayBuffer)]).toEqual([7, 8, 9]);
    expect(options?.authenticatorSelection?.userVerification).toBe("required");
  });

  // A passkey manager that answers null to getPublicKey() (LastPass), or lacks the
  // helpers: the key and the authenticator data come from attestationObject.
  it("registers a passkey from a recorded attestation with no getPublicKey", async () => {
    const options = {
      rp: { id: "localhost", name: "Agatha" },
      user: { id: "AQI", name: "p_luis", displayName: "p_luis · Team" },
      challenge: recorded.challenge,
      pubKeyCredParams: [{ type: "public-key" as const, alg: -7 }],
      authenticatorSelection: { residentKey: "required" as const, requireResidentKey: true, userVerification: "required" as const },
      attestation: "none" as const,
      timeout: 1000,
    };
    const expected = {
      credential_id: recorded.rawId,
      client: recorded.clientDataJSON,
      authenticator: recorded.authData,
      public_key: recorded.spki,
    };
    const response = {
      clientDataJSON: decode(recorded.clientDataJSON).buffer,
      attestationObject: decode(recorded.attestationObject).buffer,
    };
    const nullKey = fakeCredentials({ ...response, getPublicKey: () => null }, decode(recorded.rawId));
    expect(await createPasskey(nullKey, options)).toEqual(expected);
    const bare = fakeCredentials(response, decode(recorded.rawId));
    expect(await createPasskey(bare, options)).toEqual(expected);
    // Without attested credential data (flag AT unset) there is no key to read:
    // {"authData": rpIdHash, flags UP|UV, signCount} in CBOR.
    const authData = [...new Uint8Array(32), 0x05, 0, 0, 0, 0];
    const noKey = Uint8Array.from([0xa1, 0x68, ...new TextEncoder().encode("authData"), 0x58, 37, ...authData]);
    const broken = fakeCredentials({ ...response, attestationObject: noKey.buffer }, decode(recorded.rawId));
    await expect(createPasskey(broken, options)).rejects.toBeInstanceOf(PasskeyError);
  });

  it("decodes the passkeys to exclude and keeps the attachment", async () => {
    const credentials = fakeCredentials({
      clientDataJSON: new Uint8Array([4]).buffer,
      getAuthenticatorData: () => new Uint8Array([5]).buffer,
      getPublicKey: () => new Uint8Array([6]).buffer,
    });
    await createPasskey(credentials, {
      rp: { id: "localhost", name: "Agatha" },
      user: { id: "AQI", name: "p_ana", displayName: "p_ana · Team" },
      challenge: "BwgJ",
      pubKeyCredParams: [{ type: "public-key", alg: -7 }],
      excludeCredentials: [{ type: "public-key", id: "AQID" }],
      authenticatorSelection: {
        residentKey: "required",
        requireResidentKey: true,
        userVerification: "required",
        authenticatorAttachment: "cross-platform",
      },
      attestation: "none",
      timeout: 1000,
    });
    const options = (credentials.calls[0] as CredentialCreationOptions).publicKey;
    expect([...new Uint8Array(options?.excludeCredentials?.[0]?.id as ArrayBuffer)]).toEqual([1, 2, 3]);
    expect(options?.authenticatorSelection?.authenticatorAttachment).toBe("cross-platform");
  });

  it("decodes request options and encodes the assertion", async () => {
    const credentials = fakeCredentials({
      clientDataJSON: new Uint8Array([4]).buffer,
      authenticatorData: new Uint8Array([5]).buffer,
      signature: new Uint8Array([48, 69]).buffer,
    });
    const assertion = await signChallenge(credentials, {
      challenge: "BwgJ",
      rpId: "localhost",
      allowCredentials: [{ type: "public-key", id: "AQID" }],
      userVerification: "required",
      timeout: 1000,
    });
    expect(assertion).toEqual({ credential_id: "AQID", client: "BA", authenticator: "BQ", signature: "MEU" });
    const options = (credentials.calls[0] as CredentialRequestOptions).publicKey;
    expect(options?.rpId).toBe("localhost");
    expect([...new Uint8Array(options?.allowCredentials?.[0]?.id as ArrayBuffer)]).toEqual([1, 2, 3]);
  });
});

describe("api", () => {
  it("reads the one-use code from the fragment only", () => {
    expect(codeFromLocation({ hash: "#c=abc" })).toBe("abc");
    expect(codeFromLocation({ hash: "" })).toBeNull();
  });

  it("moves 127.0.0.1 to localhost", () => {
    expect(localhostUrl({ hostname: "127.0.0.1", href: "http://127.0.0.1:7340/sign#c=x" })).toBe(
      "http://localhost:7340/sign#c=x",
    );
    expect(localhostUrl({ hostname: "localhost", href: "http://localhost:7340/sign" })).toBeNull();
  });

  it("sends the session token and reports node errors", async () => {
    const seen: RequestInit[] = [];
    const api = new Api("tok", async (_path, init) => {
      seen.push(init ?? {});
      return new Response(JSON.stringify({ detail: "sign draft abcd1234 first" }), { status: 409 });
    });
    await expect(api.signOptions("sha256:00")).rejects.toThrow("sign draft abcd1234 first");
    expect((seen[0]?.headers as Record<string, string>).Authorization).toBe("Bearer tok");
  });

  it("says when nothing waits on the node, from the next task on, or after a while", async () => {
    vi.useFakeTimers();
    try {
      let answer: (r: Response) => void = () => undefined;
      const api = new Api("tok", () => new Promise<Response>((resolve) => (answer = resolve)));
      let idle = false;
      void api.idle(3000).then(() => (idle = true));
      // A read started in the same task as `idle` is waited for.
      const read = api.decisionGraph("tm_x");
      await vi.advanceTimersByTimeAsync(100);
      expect(idle).toBe(false);
      answer(Response.json({ decisions: [] }));
      await read;
      await vi.advanceTimersByTimeAsync(0);
      expect(idle).toBe(true);
      // A read that never answers holds it 3 s at most.
      let late = false;
      void api.board("tm_x");
      void api.idle(3000).then(() => (late = true));
      await vi.advanceTimersByTimeAsync(2900);
      expect(late).toBe(false);
      await vi.advanceTimersByTimeAsync(200);
      expect(late).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });

  it("treats 422 as a stored invalid event only for signatures", async () => {
    const api = new Api("tok", async () => new Response(JSON.stringify({ detail: "refused", status: "invalid" }), { status: 422 }));
    const registration = { credential_id: "AQ", client: "AQ", authenticator: "AQ", public_key: "AQ" };
    await expect(api.registerVerify("tm_x", registration)).rejects.toThrow("refused");
    const assertion = { credential_id: "AQ", client: "AQ", authenticator: "AQ", signature: "AQ" };
    expect((await api.submit("sha256:00", assertion)).status).toBe("invalid");
  });
});

describe("routes", () => {
  const id = `sha256:${"d".repeat(64)}`;

  it("lists every page in the node's WEB_PAGES, so a reload or a link opens it", () => {
    const api = readFileSync(new URL("../../node/src/agatha_node/api.py", import.meta.url), "utf8");
    const tuple = /^WEB_PAGES = \(\n([\s\S]*?)^\)/m.exec(api)?.[1] ?? "";
    const served = [...tuple.matchAll(/^\s*"([^"]+)",/gm)].map((m) => `/${m[1]}`);
    expect(served).toContain("/create");
    // Each page of the app is served by the node: `/create` was missed once (P15.25).
    for (const path of APP_PATHS) {
      expect(served, path).toContain(path);
    }
    for (const kind of ENTITY_KINDS) {
      expect(served.some((page) => page.startsWith(`/t/{team}/${kind}/`)), kind).toBe(true);
    }
    // And the node serves no page the app does not know.
    for (const page of served) {
      expect(isAppPath(page.replace(/\{[^}]+\}/g, "x")), page).toBe(true);
    }
  });

  it("serves each Settings section at its own path (P15.17)", () => {
    for (const section of SETTINGS_SECTIONS) {
      expect(route(settingsPath(section))).toEqual({ page: "settings" });
      expect(settingsSection(settingsPath(section))).toBe(section);
    }
    expect(settingsSection("/settings/nothing")).toBe("account");
  });

  it("redirects the Settings paths of P15.16 to their sections", () => {
    expect(redirectPath("/settings", "")).toBe("/settings/account");
    expect(redirectPath("/settings/", "")).toBe("/settings/account");
    expect(redirectPath("/settings", "?section=team")).toBe("/settings/members");
    expect(redirectPath("/settings", "?section=repos")).toBe("/settings/setup");
    expect(redirectPath("/settings", "?section=gates")).toBe("/settings/gates");
    expect(redirectPath("/settings", "?section=nothing")).toBe("/settings/account");
    expect(redirectPath("/settings/members", "")).toBeNull();
  });

  it("shows the admin sections to admins only, and Organizations only on a local node", () => {
    expect(visibleSections(false)).toEqual(["account", "integrations", "appearance"]);
    expect(visibleSections(false, true)).toEqual(["account", "integrations", "appearance"]);
    expect(visibleSections(true)).toEqual(["account", "members", "invitations", "gates", "organizations", "setup", "integrations", "appearance"]);
    expect(visibleSections(true, true)).toEqual(["account", "members", "invitations", "gates", "setup", "integrations", "appearance"]);
  });

  it("redirects the Settings paths of P15.17 to the sections of P15.21", () => {
    expect(redirectPath("/settings/team", "")).toBe("/settings/members");
    expect(redirectPath("/settings/connections", "")).toBe("/settings/setup");
    expect(redirectPath("/settings/repos", "")).toBe("/settings/setup");
    expect(redirectPath("/organizations", "")).toBe("/settings/organizations");
    for (const old of ["/settings/team", "/settings/connections", "/settings/repos", "/organizations"]) {
      expect(route(old)).toEqual({ page: "settings" });
    }
    expect(redirectPath("/board", "?view=queue")).toBeNull();
    expect(redirectPath("/", "")).toBeNull();
  });

  it("names the Work views of the sidebar", () => {
    expect(workView("")).toBe("board");
    expect(workView("?view=queue")).toBe("queue");
    expect(workView("?view=initiatives")).toBe("initiatives");
    expect(workView("?view=other")).toBe("board");
    expect(workPath("board")).toBe("/board");
    expect(workPath("queue")).toBe("/board?view=queue");
  });

  it("finds the page of a path, a decision or a task with its team and id", () => {
    expect(route("/")).toEqual({ page: "inbox" });
    expect(route("/sign")).toEqual({ page: "sign" });
    expect(route("/register")).toEqual({ page: "register" });
    expect(route("/settings")).toEqual({ page: "settings" });
    expect(route("/invite")).toEqual({ page: "invite" });
    expect(route("/board")).toEqual({ page: "board" });
    expect(route("/history")).toEqual({ page: "history" });
    expect(route("/toString")).toEqual({ page: "inbox" });
    expect(route(decisionPath("tm_acme", id))).toEqual({ page: "decision", team: "tm_acme", id });
    expect(route(`/t/tm_acme/decisions/${id}`)).toEqual({ page: "decision", team: "tm_acme", id });
    expect(route("/t/tm_acme/decisions/%E0%A4%A")).toEqual({ page: "inbox" });
    expect(route("/t/tm_acme/decisions/")).toEqual({ page: "inbox" });
    expect(route(taskPath("tm_acme", id))).toEqual({ page: "task", team: "tm_acme", id });
    expect(route(`/t/tm_acme/tasks/${id}`)).toEqual({ page: "task", team: "tm_acme", id });
    expect(route("/t/tm_acme/tasks/%E0%A4%A")).toEqual({ page: "inbox" });
    expect(route("/t/tm_acme/queues/x")).toEqual({ page: "inbox" });
    expect(route(initiativePath("tm_acme", id))).toEqual({ page: "initiative", team: "tm_acme", id });
    expect(route(`/t/tm_acme/initiatives/${id}`)).toEqual({ page: "initiative", team: "tm_acme", id });
    expect(route("/t/tm_acme/initiatives/%E0%A4%A")).toEqual({ page: "inbox" });
  });

  it("links a file or a symbol to its History, at any commit and line", () => {
    const file = { kind: "file", repo: "github.com/acme/api", path: "src/a b.py", commit: "c0", line: 3 };
    expect(historyAnchor(file)).toEqual({ kind: "file", repo: "github.com/acme/api", path: "src/a b.py" });
    const symbol = { kind: "symbol", repo: "github.com/acme/api", symbol: "scip-python python x 1 a/b().", commit: "c0" };
    expect(historyAnchor(symbol)).toEqual({ kind: "symbol", repo: "github.com/acme/api", symbol: symbol.symbol });
    for (const other of [
      { kind: "commit", repo: "github.com/acme/api", sha: "c0" },
      { kind: "file", path: "src/a.py", commit: "c0" },
      { kind: "file", repo: "github.com/acme/api", path: "" },
      { kind: "symbol", repo: "github.com/acme/api" },
      "src/a.py",
      null,
      [],
    ]) {
      expect(historyAnchor(other)).toBeNull();
    }
    const path = historyPath("tm_acme", { kind: "file", repo: "github.com/acme/api", path: "src/a b.py" });
    expect(path).toBe("/history?team=tm_acme&kind=file&repo=github.com%2Facme%2Fapi&path=src%2Fa+b.py");
    const url = new URL(path, "http://localhost");
    expect(route(url.pathname)).toEqual({ page: "history" });
    expect(historyQuery(url.search)).toEqual({
      team: "tm_acme",
      anchor: { kind: "file", repo: "github.com/acme/api", path: "src/a b.py" },
    });
    const bySymbol = new URL(historyPath("tm_acme", historyAnchor(symbol)!), "http://localhost");
    expect(historyQuery(bySymbol.search).anchor).toEqual(historyAnchor(symbol));
    expect(historyQuery("")).toEqual({ team: null, anchor: null });
    expect(historyQuery("?team=&kind=commit&repo=r&path=p")).toEqual({ team: null, anchor: null });
  });

  it("links the Sign page back only to a decision or a task of this app", () => {
    const path = decisionPath("tm_acme", id);
    expect(path).toBe(`/t/tm_acme/decisions/sha256%3A${"d".repeat(64)}`);
    expect(signPath("abcd1234")).toBe("/sign?draft=abcd1234");
    const url = new URL(signPath("abcd1234", path), "http://localhost");
    expect(url.searchParams.get("draft")).toBe("abcd1234");
    expect(backFrom(url.search)).toEqual({ page: "decision", path });
    const task = taskPath("tm_acme", id);
    expect(task).toBe(`/t/tm_acme/tasks/sha256%3A${"d".repeat(64)}`);
    expect(backFrom(new URL(signPath("abcd1234", task), "http://localhost").search)).toEqual({
      page: "task",
      path: task,
    });
    expect(backFrom("?back=https://example.com/t/x/tasks/y")).toBeNull();
    expect(backFrom("?draft=abcd1234")).toBeNull();
    expect(backFrom("?back=https://example.com/t/x/decisions/y")).toBeNull();
    expect(backFrom("?back=//example.com/t/x/decisions/y")).toBeNull();
    expect(backFrom(new URL(signPath("abcd1234", "/settings?section=team"), "http://localhost").search)).toEqual({
      page: "team",
      path: "/settings/members",
    });
    for (const section of ["members", "invitations", "gates"]) {
      expect(backFrom(new URL(signPath("abcd1234", `/settings/${section}`), "http://localhost").search)).toEqual({
        page: "team",
        path: `/settings/${section}`,
      });
    }
    expect(backFrom(new URL(signPath("abcd1234", "/settings/setup"), "http://localhost").search)).toEqual({
      page: "connections",
      path: "/settings/setup",
    });
    expect(backFrom("?back=/sign")).toBeNull();
    expect(backFrom(new URL(signPath("abcd1234", "/settings"), "http://localhost").search)).toEqual({
      page: "settings",
      path: "/settings/account",
    });
    expect(backFrom("?back=https://example.com/settings")).toBeNull();
    const initiative = initiativePath("tm_acme", id);
    expect(initiative).toBe(`/t/tm_acme/initiatives/sha256%3A${"d".repeat(64)}`);
    expect(backFrom(new URL(signPath("abcd1234", initiative), "http://localhost").search)).toEqual({
      page: "initiative",
      path: initiative,
    });
    expect(backFrom("?back=https://example.com/t/x/initiatives/y")).toBeNull();
    // A task opened from a Work view links back to it, its own parameters only (P15.19).
    const opened = new URL(taskFrom("tm_acme", id, "/board?owner=p_luis&q=retry"), "http://localhost");
    expect(opened.pathname).toBe(task);
    expect(workFrom(opened.search)).toEqual({ view: "board", path: "/board?owner=p_luis&q=retry" });
    expect(workFrom("?from=" + encodeURIComponent("/board?view=queue&next=https://example.com"))).toEqual({
      view: "queue",
      path: "/board?view=queue",
    });
    expect(workFrom("?from=https://example.com/board")).toBeNull();
    expect(workFrom("?from=//example.com/board")).toBeNull();
    expect(workFrom("?from=/settings")).toBeNull();
    expect(workFrom("")).toBeNull();
    expect(backFrom(new URL(signPath("abcd1234", "/board"), "http://localhost").search)).toEqual({
      page: "board",
      path: "/board",
    });
    // The Work view it came from stays (P15.18); anything else in the query does not.
    expect(backFrom(new URL(signPath("abcd1234", "/board?view=queue"), "http://localhost").search)).toEqual({
      page: "board",
      path: "/board?view=queue",
    });
    expect(backFrom("?back=%2Fboard%3Fview%3Devil%26x%3Dy")).toEqual({ page: "board", path: "/board" });
  });
});

describe("queue", () => {
  it("moves one task and keeps every other in its place", () => {
    const order = ["a", "b", "c", "d"];
    expect(moved(order, 3, 0)).toEqual(["d", "a", "b", "c"]);
    expect(moved(order, 0, 2)).toEqual(["b", "c", "a", "d"]);
    expect(moved(order, 1, 1)).toEqual(order);
    expect(moved(order, -1, 2)).toEqual(order);
    expect(moved(order, 2, 4)).toEqual(order);
    expect(order).toEqual(["a", "b", "c", "d"]);
  });
});

describe("gates", () => {
  it("links a file anchor to its line on GitHub, and nothing else", () => {
    const file = { kind: "file", repo: "github.com/acme/api", path: "src/a b.py", commit: "c0ffee1234", line: 12 };
    expect(anchorHref(file)).toBe("https://github.com/acme/api/blob/c0ffee1234/src/a%20b.py#L12");
    expect(anchorHref({ ...file, line: undefined })).toBe("https://github.com/acme/api/blob/c0ffee1234/src/a%20b.py");
    expect(anchorLabel(file)).toBe("src/a b.py:12 @c0ffee12");
    expect(anchorHref({ ...file, repo: "gitlab.com/acme/api" })).toBeNull();
    expect(anchorHref({ ...file, repo: "github.com/acme" })).toBeNull();
    expect(anchorHref({ ...file, repo: "github.com/../evil" })).toBeNull();
    expect(anchorHref({ ...file, line: 0 })).toBe("https://github.com/acme/api/blob/c0ffee1234/src/a%20b.py");
    expect(anchorHref({ kind: "symbol", repo: "github.com/acme/api", symbol: "pay().", commit: "c0" })).toBeNull();
    expect(anchorHref("src/pay.py")).toBeNull();
    expect(anchorLabel({ kind: "commit", repo: "github.com/acme/api", sha: "0123456789" })).toBe("commit github.com/acme/api @01234567");
  });

  it("says what each kind of violation found", () => {
    const t = translator("en");
    expect(violationText({ reason: "reference", from: "a.py", to: "b.py", references: 2 }, t)).toBe("a.py references b.py (2 references).");
    expect(violationText({ reason: "missing" }, t)).toBe("No evidence to evaluate.");
    expect(violationText({ reason: "threshold", found: 3 }, t)).toBe("The latest analysis found 3.");
    expect(violationText({ reason: "invalid_rule" }, t)).toBe("The rule cannot be evaluated: its kind or its fields are wrong.");
    expect(violationText({ reason: "custom" }, t)).toBe("Violation: custom.");
    expect(violationText("odd", t)).toBe('Violation: "odd".');
    expect(keyText("k_ci", { k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false } })).toBe("k_ci (n_ci · p_luis)");
    expect(keyText("k_gone", { k_gone: null })).toBe("k_gone");
    const revoked = { k_old: { person: "p_luis", node: "n_old", active: false, this_node: false } };
    expect(keyText("k_old", revoked, t)).toBe("k_old (n_old · p_luis · revoked)");
    expect(keyText("k_old", revoked)).toBe("k_old (n_old · p_luis)");
  });
});

describe("present", () => {
  it("shows the dependency, queue or task proposal a draft acts on", () => {
    const [dependency, queue, proposal, from, to] = ["4", "9", "7", "2", "3"].map((c) => `sha256:${c.repeat(64)}`);
    const draft = (type: string, data: Record<string, unknown>, context: Record<string, unknown>) =>
      rows(
        { id: null, short: "abababab", team: "tm_x", type, person: "p_luis", data, context, blocked_by: [], ready: true, created_ms: 0 },
        "whole project",
      );
    const ends = { from, to, from_title: "Refunds", to_title: "Charges", origin: "code", state: "confirmed" };
    expect(draft("dependency.withdrawn", { dependency }, { proposal_kind: "dependency", dependency: ends })).toEqual([
      { field: "dependency", value: "Refunds → Charges (44444444)" },
    ]);
    expect(draft("proposal.dismissed", { proposal: queue }, { proposal_kind: "queue_proposal", queue_person: "p_ana" })).toEqual([
      { field: "proposal", value: "p_ana (99999999)" },
    ]);
    expect(draft("proposal.dismissed", { proposal }, { proposal_kind: "task_proposal", proposal_title: "Runbook" })).toEqual([
      { field: "proposal", value: "Runbook (77777777)" },
    ]);
  });

  it("shows a gate configuration draft with its rules and evaluators", () => {
    const [rule, defined] = ["d", "4"].map((c) => `sha256:${c.repeat(64)}`);
    const shown = rows(
      {
        id: null,
        short: "abababab",
        team: "tm_x",
        type: "gate.configured",
        person: "p_luis",
        data: { point: "close", rules: [rule, defined], strict: true, evaluators: ["k_ci"] },
        context: {
          rules: {
            [rule!]: { rule: { kind: "layers" }, origin: "decision.proposed", in_force: true, subject: "Core stays independent" },
            [defined!]: { rule: { kind: "requires_evidence", evidence_kind: "ci", result: "success" }, origin: "rule.defined", in_force: true },
          },
          keys: { k_ci: { person: "p_luis", node: "n_ci" } },
        },
        blocked_by: [],
        ready: true,
        created_ms: 0,
      },
      "whole project",
    );
    expect(shown).toEqual([
      { field: "point", value: "close" },
      {
        field: "rules",
        value: "Core stays independent (dddddddd), requires_evidence evidence_kind=ci result=success (44444444)",
      },
      { field: "strict", value: "true" },
      { field: "evaluators", value: "k_ci (n_ci · p_luis)" },
    ]);
  });

  it("shows the gate a gate configuration replaces, and the rule a retirement names", () => {
    const [gate, defined] = ["9", "4"].map((c) => `sha256:${c.repeat(64)}`);
    const draft = { id: null, short: "abababab", team: "tm_x", person: "p_luis", blocked_by: [], ready: true, created_ms: 0 };
    const replacing = rows(
      {
        ...draft,
        type: "gate.configured",
        data: { point: "close", rules: [], strict: false, replaces: gate },
        context: { rules: {}, replaces: { point: "merge", rules: [defined] } },
      },
      "whole project",
    );
    expect(replacing).toContainEqual({ field: "replaces", value: "merge (99999999)" });
    const retiring = rows(
      {
        ...draft,
        type: "rule.retired",
        data: { rule: defined },
        context: {
          rule: {
            rule: { kind: "requires_evidence", evidence_kind: "ci", result: "success" },
            scope: "team",
            origin: "rule.defined",
            in_force: true,
          },
        },
      },
      "whole project",
    );
    expect(retiring).toEqual([{ field: "rule", value: "requires_evidence evidence_kind=ci result=success (44444444)" }]);
    // Without the node's context, the version alone.
    expect(rows({ ...draft, type: "rule.retired", data: { rule: defined }, context: {} }, "whole project")).toEqual([
      { field: "rule", value: "44444444" },
    ]);
  });

  it("shows the rules a proposal carries, its own or on its alternatives", () => {
    const draft = { id: null, short: "abababab", team: "tm_x", person: "p_luis", blocked_by: [], ready: true, created_ms: 0, context: {} };
    const rule = { kind: "must_not_depend", from: "core/**", to: "node/**" };
    const own = rows({ ...draft, type: "decision.proposed", data: { subject: "Core", alternatives: ["Yes", "No"], recommended: 0, rule } }, "whole project");
    expect(own).toContainEqual({ field: "rule", value: "must_not_depend from=core/** to=node/**" });
    const onAlternatives = rows(
      { ...draft, type: "decision.proposed", data: { subject: "Core", alternatives: [{ title: "Yes", rule }, "No"], recommended: 0 } },
      "whole project",
    );
    expect(onAlternatives).toContainEqual({ field: "alternatives", value: "Yes (must_not_depend from=core/** to=node/**), No" });
  });

  it("shows a decision draft with its subject and chosen alternative", () => {
    const id = `sha256:${"ab".repeat(32)}`;
    const shown = rows(
      {
        id,
        short: "abababab",
        team: "tm_x",
        type: "decision.signed",
        person: "p_luis",
        data: { proposal: id, choice: "a" },
        context: { subject: "Retries", alternatives: [{ id: "a", title: "Backoff" }] },
        blocked_by: [],
        ready: true,
        created_ms: 0,
      },
      "whole project",
    );
    expect(shown).toEqual([
      { field: "subject", value: "Retries" },
      { field: "proposal", value: "abababab" },
      { field: "choice", value: "a: Backoff" },
    ]);
    expect(shortId("plain")).toBe("plain");
  });

  it("shows a cancellation draft with the task's title", () => {
    const id = `sha256:${"ab".repeat(32)}`;
    const shown = rows(
      {
        id,
        short: "abababab",
        team: "tm_x",
        type: "task.cancelled",
        person: "p_luis",
        data: { task: id },
        context: { task_title: "Task view", task_state: "in_review" },
        blocked_by: [],
        ready: true,
        created_ms: 0,
      },
      "whole project",
    );
    expect(shown).toEqual([{ field: "task", value: "Task view (abababab)" }]);
  });

  it("shows each change of a task update, naming its decisions by subject", () => {
    const task = `sha256:${"ab".repeat(32)}`;
    const backoff = `sha256:${"d1".repeat(32)}`;
    const other = `sha256:${"e2".repeat(32)}`;
    const draft = (type: string, data: Record<string, unknown>) => ({
      id: task,
      short: "abababab",
      team: "tm_x",
      type,
      person: "p_luis",
      data,
      context: { task_title: "Retries", decision_subjects: { [backoff]: "Backoff" } },
      blocked_by: [],
      ready: true,
      created_ms: 0,
    });
    const changes = { title: "Retry policy", implements: [backoff, other] };
    expect(rows(draft("task.updated", { task, changes }), "whole project")).toEqual([
      { field: "task", value: "Retries (abababab)" },
      { field: "title", value: "Retry policy" },
      { field: "implements", value: "Backoff (d1d1d1d1), e2e2e2e2" },
    ]);
    // A brief alone changes nothing else; clearing `implements` says so.
    expect(rows(draft("task.updated", { task, changes: {} }), "whole project")).toEqual([
      { field: "task", value: "Retries (abababab)" },
    ]);
    expect(rows(draft("task.updated", { task, changes: { implements: [] } }), "whole project")[1]).toEqual({
      field: "implements",
      value: "—",
    });
    const created = rows(draft("task.created", { title: "Retries", implements: [backoff] }), "whole project");
    expect(created).toEqual([
      { field: "title", value: "Retries" },
      { field: "implements", value: "Backoff (d1d1d1d1)" },
    ]);
  });

  it("says what a task update changed, and names implementation states", () => {
    const t = translator("en");
    expect(taskChanges({ task: "x", changes: { title: "Retries", implements: ["a", "b"] } }, true, t)).toBe(
      "title “Retries” · decisions it implements: 2 · a new brief",
    );
    expect(taskChanges({ task: "x", changes: {} }, true, t)).toBe("a new brief");
    expect(taskChanges({ task: "x", changes: {} }, false, t)).toBe("");
    expect(["pending", "in_progress", "done", "later"].map((s) => implementationTitle(s, t))).toEqual([
      "Pending",
      "In progress",
      "Done",
      "later",
    ]);
    expect(implementationTitle("in_progress", translator("es"))).toBe("En curso");
  });

  it("names the tasks of a queue confirmation in order", () => {
    const [proposal, inbox, board] = ["9", "1", "2"].map((c) => `sha256:${c.repeat(64)}`);
    const shown = rows(
      {
        id: null,
        short: "abababab",
        team: "tm_x",
        type: "queue.confirmed",
        person: "p_luis",
        data: { proposal, tasks: [board, inbox] },
        context: { task_titles: { [inbox!]: "Inbox", [board!]: "Board" } },
        blocked_by: [],
        ready: true,
        created_ms: 0,
      },
      "whole project",
    );
    expect(shown).toEqual([
      { field: "proposal", value: "99999999" },
      { field: "tasks", value: "Board, Inbox" },
    ]);
  });

  it("shows a new proposal and the supersession that names it", () => {
    const [original, proposal] = ["d", "e"].map((c) => `sha256:${c.repeat(64)}`);
    const draft = {
      short: "eeeeeeee",
      team: "tm_x",
      person: "p_luis",
      blocked_by: [],
      ready: true,
      created_ms: 0,
    };
    const anchor = { kind: "file", repo: "github.com/acme/api", path: "src/pay.py", commit: "c0ffee1234" };
    const proposed = rows(
      {
        ...draft,
        id: proposal!,
        type: "decision.proposed",
        data: { subject: "Retries", alternatives: ["Backoff", "Queue"], recommended: 1, scope: "team", anchors: [anchor] },
        context: {},
      },
      "whole project",
    );
    expect(proposed).toEqual([
      { field: "subject", value: "Retries" },
      { field: "alternatives", value: "Backoff, Queue" },
      { field: "recommended", value: "1: Queue" },
      { field: "scope", value: "whole project" },
      { field: "anchors", value: "file github.com/acme/api src/pay.py @c0ffee12" },
    ]);
    const superseding = rows(
      {
        ...draft,
        id: null,
        type: "decision.superseded",
        data: { original, by: proposal },
        context: { subject: "Retries (old)", decision_state: "signed", by_subject: "Retries", by_draft: "eeeeeeee" },
      },
      "whole project",
    );
    expect(superseding).toEqual([
      { field: "subject", value: "Retries (old)" },
      { field: "original", value: "dddddddd" },
      { field: "by", value: "Retries (eeeeeeee)" },
    ]);
  });

  it("names whose key a revocation revokes", () => {
    const shown = rows(
      {
        id: null,
        short: "abababab",
        team: "tm_x",
        type: "key.revoked",
        person: "p_luis",
        data: { key: "k_ana_1234abcd" },
        context: { key_person: "p_ana", key_class: "presence", warnings: ["last_presence_key"] },
        blocked_by: [],
        ready: true,
        created_ms: 0,
      },
      "whole project",
    );
    expect(shown).toEqual([
      { field: "key", value: "k_ana_1234abcd" },
      { field: "person", value: "p_ana" },
    ]);
  });
});

describe("sign-in without dead ends", () => {
  it("names a passkey after its browser and system", () => {
    const mac = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36";
    expect(deviceName(mac)).toBe("Chrome · macOS");
    const iphone = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1";
    expect(deviceName(iphone)).toBe("Safari · iOS");
    expect(deviceName("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/141.0 Safari/537.36 Edg/141.0")).toBe("Edge · Windows");
    expect(deviceName("")).toBe("");
  });

  it("opens one passkey prompt at a time", async () => {
    let answer: (credential: Credential | null) => void = () => undefined;
    const get = vi.fn(() => new Promise<Credential | null>((resolve) => (answer = resolve)));
    const credentials = { create: async () => null, get };
    const options = { challenge: "AQ", rpId: "localhost", allowCredentials: [], userVerification: "required" as const, timeout: 1 };
    const first = signChallenge(credentials, options);
    await expect(signChallenge(credentials, options)).rejects.toBeInstanceOf(PasskeyBusy);
    expect(get).toHaveBeenCalledOnce();
    answer(null);
    await expect(first).rejects.toThrow("no signature was made");
    // Once the first one ends, cancelled or not, the next one opens.
    void signChallenge(credentials, options).catch(() => undefined);
    expect(get).toHaveBeenCalledTimes(2);
    answer(null);
  });

  it("waits for a prerendered page to be shown", async () => {
    let shown = false;
    const listeners: (() => void)[] = [];
    const doc = { prerendering: true, addEventListener: (_: string, listener: () => void) => listeners.push(listener) };
    const waiting = whenShown(doc as unknown as Document).then(() => (shown = true));
    await Promise.resolve();
    expect(shown).toBe(false);
    listeners.forEach((listener) => listener());
    await waiting;
    expect(shown).toBe(true);
    await expect(whenShown({ addEventListener: () => undefined } as unknown as Document)).resolves.toBeUndefined();
  });

  it("names the command that prints a new link for each page", () => {
    expect(linkCommand(route("/"))).toBe("agatha inbox");
    expect(linkCommand(route("/sign"))).toBe("agatha sign");
    expect(linkCommand(route("/settings"))).toBe("agatha settings");
    expect(linkCommand(route("/board"))).toBe("agatha open board");
    expect(linkCommand(route("/t/tm_acme/decisions/sha256%3Aab"))).toBe("agatha open sha256:ab --project tm_acme");
  });
});
