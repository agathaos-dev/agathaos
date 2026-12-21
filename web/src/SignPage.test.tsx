// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Api, type BatchResult, type DraftSummary } from "./api";
import { SignPage } from "./SignPage";
import { encode } from "./base64url";
import {
  BATCH_MAX,
  batchChallenge,
  challengeMatches,
  groups,
  invitations,
  selection,
  toggle,
  unselectable,
} from "./batch";
import { translator } from "./i18n";
import type { Credentials } from "./webauthn";

const id = (c: string) => `sha256:${c.repeat(64)}`;
const MS = 1792569600000;

function draft(team: string, type: string, c: string, data: Record<string, unknown> = {}): DraftSummary {
  return {
    id: id(c),
    short: c.repeat(8),
    phrase: `alpha${c} bravo${c} charlie${c} delta${c}`,
    team,
    type,
    person: "p_luis",
    data,
    context: {},
    blocked_by: [],
    ready: true,
    created_ms: MS,
  };
}

// As the node lists them: team creations first, then each team's drafts in the order they were made.
const CREATION: DraftSummary = {
  ...draft("tm_new", "team.created", "0", { name: "New" }),
  id: null,
  short: null,
  ready: false,
};
const INITIATIVE = draft("tm_acme", "initiative.created", "1", { title: "Phase 6", repos: [], priority: 1 });
const TASK_A = {
  ...draft("tm_acme", "task.created", "2", { initiative: id("1"), title: "Batch API" }),
  blocked_by: ["11111111"],
  content: { kind: "task.brief", text: "Sign several drafts\nwith one prompt." },
};
const TASK_B = {
  ...draft("tm_acme", "task.created", "3", { initiative: id("1"), title: "Sign page" }),
  blocked_by: ["22222222"],
};
const GRANT = draft("tm_beta", "role.granted", "4", { person: "p_ana", role: "dev", scope: "team" });
const AFTER_GRANT = {
  ...draft("tm_beta", "task.created", "5", { initiative: id("9"), title: "Later" }),
  blocked_by: ["44444444"],
};
const SIGNAL = draft("tm_gamma", "signal.handled", "6", { signal: id("8"), action: "Rotated" });
const DRAFTS = [CREATION, INITIATIVE, TASK_A, TASK_B, GRANT, AFTER_GRANT, SIGNAL];

describe("batch selection", () => {
  it("follows the chain: checking a draft checks the earlier ones, unchecking unchecks the later ones", () => {
    const three = toggle(DRAFTS, [], TASK_B, true);
    expect(three).toEqual([id("1"), id("2"), id("3")]);
    expect(selection(DRAFTS, three).map((d) => d.short)).toEqual(["11111111", "22222222", "33333333"]);
    expect(toggle(DRAFTS, three, TASK_A, false)).toEqual([id("1")]);
    expect(toggle(DRAFTS, three, INITIATIVE, false)).toEqual([]);
    expect(toggle(DRAFTS, [id("1")], TASK_A, true)).toEqual([id("1"), id("2")]);
    // A selection with a gap keeps only the drafts before the gap.
    expect(selection(DRAFTS, [id("1"), id("3")]).map((d) => d.id)).toEqual([id("1")]);
  });

  it("takes a draft that needs no earlier one alone, in any order", () => {
    // Two initiatives drafted one after the other: neither needs the other.
    const second = draft("tm_acme", "initiative.created", "b", { title: "B", repos: [], priority: 1 });
    const all = [INITIATIVE, TASK_A, second];
    expect(unselectable(all, second)).toBeNull();
    expect(toggle(all, [], second, true)).toEqual([second.id]);
    expect(selection(all, [second.id ?? ""]).map((d) => d.short)).toEqual(["bbbbbbbb"]);
    // Checking the task adds the initiative it needs, in the order they were made.
    expect(toggle(all, [second.id ?? ""], TASK_A, true)).toEqual([id("1"), id("2"), second.id]);
    // Unchecking the initiative unchecks the task that needs it, not the other one.
    expect(toggle(all, [id("1"), id("2"), second.id ?? ""], INITIATIVE, false)).toEqual([second.id]);
    // Discarded meanwhile: the task that needed the first initiative is gone with it.
    expect(selection([second], [id("1"), id("2"), second.id ?? ""]).map((d) => d.id)).toEqual([second.id]);
  });

  it("stays within one team", () => {
    const acme = toggle(DRAFTS, [], TASK_A, true);
    expect(toggle(DRAFTS, acme, SIGNAL, true)).toEqual([id("6")]);
    expect(toggle(DRAFTS, acme, SIGNAL, false)).toEqual(acme);
  });

  it("refuses drafts not ready, of an excluded type, after those, or past the bound", () => {
    expect(unselectable(DRAFTS, CREATION)).toEqual({ reason: "not_ready" });
    expect(unselectable(DRAFTS, GRANT)).toEqual({ reason: "excluded" });
    expect(unselectable(DRAFTS, AFTER_GRANT)).toEqual({ reason: "after", short: "44444444" });
    expect(unselectable(DRAFTS, TASK_B)).toBeNull();
    for (const excluded of ["person.added", "key.registered", "key.revoked", "role.revoked"]) {
      const alone = draft("tm_x", excluded, "7");
      expect(unselectable([alone], alone)).toEqual({ reason: "excluded" });
    }
    expect(toggle(DRAFTS, [], AFTER_GRANT, true)).toEqual([]);
    // A chain of drafts, each needing the one before it.
    const long = Array.from({ length: BATCH_MAX + 1 }, (_, i) => ({
      ...draft("tm_long", "task.updated", "a"),
      id: `sha256:${i.toString(16).padStart(64, "0")}`,
      short: i.toString(16).padStart(8, "0"),
      blocked_by: i === 0 ? [] : [(i - 1).toString(16).padStart(8, "0")],
    }));
    expect(unselectable(long, long[BATCH_MAX - 1] as DraftSummary)).toBeNull();
    expect(unselectable(long, long[BATCH_MAX] as DraftSummary)).toEqual({ reason: "too_many" });
    expect(toggle(long, [], long[BATCH_MAX - 1] as DraftSummary, true)).toHaveLength(BATCH_MAX);
  });
});

describe("batch challenge", () => {
  it("is core's batch_challenge of the sorted ids", async () => {
    // agatha_core.ids.batch_challenge(sorted([id("b"), id("a")])), base64url.
    const expected = "ToenK4urMazJSIP8J8ffAt-S-w6U4dTDXIqoYVNTQSU";
    expect(encode(await batchChallenge([id("b"), id("a")]))).toBe(expected);
    expect(await challengeMatches([id("a"), id("b")], expected)).toBe(true);
    expect(await challengeMatches([id("a"), id("c")], expected)).toBe(false);
    expect(await challengeMatches([id("a"), id("b")], "not base64url!")).toBe(false);
  });
});

// An email invitation as the node drafts it (decision e8b629c5): the person, then
// their roles, chained.
const INVITED = draft("tm_inv", "person.added", "7", { person: "p_dora", name: "Dora" });
const INVITED_ROLE = {
  ...draft("tm_inv", "role.granted", "8", { person: "p_dora", role: "decider", scope: "team" }),
  blocked_by: ["77777777"],
};
const INVITED_DEV = {
  ...draft("tm_inv", "role.granted", "9", { person: "p_dora", role: "dev", scope: "team" }),
  blocked_by: ["88888888"],
};

describe("invitations", () => {
  const here = "http://localhost:3000";

  it("are a team's first person.added and the roles of that person right after it", () => {
    expect(invitations([INVITED, INVITED_ROLE, INVITED_DEV, ...DRAFTS], here)).toEqual([
      [INVITED, INVITED_ROLE, INVITED_DEV],
    ]);
    const grouped = groups([INVITED, INVITED_ROLE, ...DRAFTS], here);
    expect(grouped.invitation).toEqual([[INVITED, INVITED_ROLE]]);
    expect(grouped.alone.map((d) => d.short)).toEqual([null, "44444444"]);
  });

  it("stop at another person's role, and need a role, the person first and no replica", () => {
    const other = draft("tm_inv", "role.granted", "9", { person: "p_ana", role: "dev", scope: "team" });
    expect(invitations([INVITED, INVITED_ROLE, other], here)).toEqual([[INVITED, INVITED_ROLE]]);
    expect(invitations([INVITED, other], here)).toEqual([]);
    expect(invitations([INVITED], here)).toEqual([]);
    const before = draft("tm_inv", "initiative.created", "a", { title: "X", repos: [], priority: 1 });
    expect(invitations([before, INVITED, INVITED_ROLE], here)).toEqual([]);
    const replica = { ...INVITED, data: { ...INVITED.data, replicates: { organization: "org_a", event: id("b") } } };
    expect(invitations([replica, INVITED_ROLE], here)).toEqual([]);
    const elsewhere = { ...INVITED, origins: ["https://app.example.com"] };
    expect(invitations([elsewhere, INVITED_ROLE], here)).toEqual([]);
  });
});

interface Call {
  method: string;
  path: string;
  body: unknown;
}

function fakeCredentials(): Credentials & { gets: CredentialRequestOptions[] } {
  const gets: CredentialRequestOptions[] = [];
  const response = {
    clientDataJSON: new Uint8Array([4]).buffer,
    authenticatorData: new Uint8Array([5]).buffer,
    signature: new Uint8Array([48, 69]).buffer,
  };
  const credential = { type: "public-key", id: "x", rawId: new Uint8Array([1, 2, 3]).buffer, response };
  return {
    gets,
    create: async () => null,
    get: async (options) => {
      gets.push(options);
      return credential as unknown as Credential;
    },
  };
}

// The node: lists DRAFTS, plans a batch and stores it. `signed` is the list whose
// challenge it returns (the ids asked for, unless a test makes it lie).
function show(
  options: { signed?: (ids: string[]) => string[]; results?: BatchResult["status"][]; drafts?: DraftSummary[] } = {},
) {
  const calls: Call[] = [];
  const listed = options.drafts ?? DRAFTS;
  let remaining = [...listed];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    if (path === "/api/drafts") {
      return Response.json({ node: "n_luis_mac", drafts: remaining });
    }
    if (/^\/api\/t\/[^/]+\/webauthn\/sign\/batch\/options$/.test(path)) {
      const ids: string[] = body.drafts;
      const challenge = await batchChallenge(options.signed?.(ids) ?? ids);
      const publicKey = {
        challenge: encode(challenge),
        rpId: "localhost",
        allowCredentials: [{ type: "public-key", id: "AQID" }],
        userVerification: "required",
        timeout: 1000,
      };
      const planned = listed.filter((d) => ids.includes(d.id ?? ""));
      return Response.json({ drafts: planned, batch: [...ids].sort(), publicKey });
    }
    if (/^\/api\/t\/[^/]+\/drafts\/batch\/signature$/.test(path)) {
      const ids: string[] = body.drafts;
      const statuses = options.results ?? ids.map(() => "valid" as const);
      const results = ids.map((d, i) => ({
        id: d,
        short: d.slice(7, 15),
        type: "task.created",
        status: statuses[i],
        reason: statuses[i] === "invalid" ? "webauthn_challenge" : "",
        detail: "",
        duplicate: false,
      }));
      remaining = remaining.filter((d) => !results.some((r) => r.id === d.id && r.status === "valid"));
      return Response.json({ team: "tm_acme", batch: [...ids].sort(), results }, { status: 201 });
    }
    if (path === "/api/webauthn/sign/options") {
      const publicKey = {
        challenge: "BwgJ",
        rpId: "localhost",
        allowCredentials: [],
        userVerification: "required",
        timeout: 1000,
      };
      return Response.json({ draft: DRAFTS.find((d) => d.id === body.draft), publicKey });
    }
    const single = /^\/api\/drafts\/([^/]+)\/signature$/.exec(path);
    if (single !== null) {
      const signed = decodeURIComponent(single[1] ?? "");
      remaining = remaining.filter((d) => d.id !== signed);
      const result = { id: signed, team: "tm_acme", status: "valid", reason: "", detail: "", duplicate: false };
      return Response.json(result, { status: 201 });
    }
    return Response.json({ detail: "unexpected" }, { status: 500 });
  });
  const credentials = fakeCredentials();
  render(<SignPage api={api} locale="en" t={translator("en")} credentials={credentials} />);
  return { calls, credentials };
}

function card(short: string): HTMLElement {
  const found = screen.getAllByTestId("draft").find((c) => c.dataset.short === short);
  if (found === undefined) {
    throw new Error(`no card ${short}`);
  }
  return found;
}

function box(short: string): HTMLInputElement {
  return within(card(short)).getByLabelText("Include in one signature") as HTMLInputElement;
}

describe("Sign page, several drafts with one passkey prompt", () => {
  afterEach(cleanup);

  it("approves an email invitation, the person and their role, with one passkey prompt", async () => {
    const { calls, credentials } = show({ drafts: [INVITED, INVITED_ROLE, ...DRAFTS.slice(1)] });
    await screen.findAllByTestId("draft");
    const group = screen.getByTestId("group-invitation");
    expect(group.dataset.person).toBe("p_dora");
    expect(within(group).getAllByTestId("draft").map((c) => c.dataset.short)).toEqual(["77777777", "88888888"]);
    expect(within(screen.getByTestId("group-alone")).getAllByTestId("draft").map((c) => c.dataset.short)).toEqual([
      "44444444",
    ]);
    fireEvent.click(within(group).getByRole("button", { name: "Approve the invitation" }));
    const items = within(screen.getByTestId("batch-review")).getAllByTestId("review-draft");
    expect(items.map((i) => i.dataset.type)).toEqual(["person.added", "role.granted"]);
    expect(credentials.gets).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Sign with one passkey prompt" }));
    const results = await screen.findAllByTestId("batch-result");
    expect(results.map((r) => r.dataset.status)).toEqual(["valid", "valid"]);
    expect(credentials.gets).toHaveLength(1);
    const challenge = credentials.gets[0]?.publicKey?.challenge as Uint8Array;
    expect(encode(challenge)).toBe(encode(await batchChallenge([id("7"), id("8")])));
    const batches = calls.filter((c) => c.path.endsWith("/drafts/batch/signature"));
    expect(batches.map((c) => c.path)).toEqual(["/api/t/tm_inv/drafts/batch/signature"]);
    expect((batches[0]?.body as { drafts: string[] }).drafts).toEqual([id("7"), id("8")]);
    expect(calls.some((c) => /^\/api\/drafts\/[^/]+\/signature$/.test(c.path))).toBe(false);
  });

  it("checks the chain and counts the prompt", async () => {
    show();
    await screen.findAllByTestId("draft");
    fireEvent.click(box("33333333"));
    expect([box("11111111").checked, box("22222222").checked, box("33333333").checked]).toEqual([true, true, true]);
    expect(screen.getByTestId("batch-count").textContent).toBe("3 drafts, one passkey prompt");
    fireEvent.click(box("22222222"));
    expect([box("11111111").checked, box("22222222").checked, box("33333333").checked]).toEqual([true, false, false]);
    expect(screen.getByTestId("batch-count").textContent).toBe("1 draft, one passkey prompt");
    fireEvent.click(box("66666666"));
    expect(box("11111111").checked).toBe(false);
    expect(box("66666666").checked).toBe(true);
  });

  it("groups the drafts by how they are signed and says what each one does", async () => {
    show();
    await screen.findAllByTestId("draft");
    expect(screen.getByTestId("origin").textContent).toBe(
      `This page signs with your passkeys for ${window.location.origin}.`,
    );
    // Two groups at most: here, and on another device (none here).
    expect(screen.getByTestId("group-here").querySelector(":scope > h2")?.textContent).toBe("Sign here");
    expect(screen.queryByTestId("group-other")).toBeNull();
    // P15.23: the words to compare in the card's header, the short id in its details.
    const first = card("11111111");
    expect(within(first).getByTestId("phrase").textContent).toBe("alpha1 bravo1 charlie1 delta1");
    expect(within(first).getByTestId("short-id").closest("details")?.hasAttribute("open")).toBe(false);
    const shorts = (group: string) =>
      within(screen.getByTestId(group))
        .getAllByTestId("draft")
        .map((c) => c.dataset.short || c.dataset.type);
    expect(shorts("group-together")).toEqual(["11111111", "22222222", "33333333", "55555555", "66666666"]);
    expect(shorts("group-alone")).toEqual(["team.created", "44444444"]);
    expect(screen.queryByTestId("group-other")).toBeNull();

    // One button per team that has two or more drafts one prompt can sign.
    const together = within(screen.getByTestId("group-together")).getAllByRole("button", { name: /together$/ });
    expect(together.map((b) => b.textContent)).toEqual(["Sign these 3 together"]);

    // Access changes and log creations: no box, one reason linked to the docs.
    const alone = screen.getByTestId("group-alone");
    expect(within(alone).queryAllByLabelText("Include in one signature")).toEqual([]);
    expect(within(alone).getByTestId("alone-why").textContent).toContain("signed one at a time");
    expect(within(alone).getByRole("link", { name: "Why" }).getAttribute("href")).toContain("spec/SPEC.md");
    expect(within(card("44444444")).getByTestId("what").textContent).toBe(
      "Gives p_ana the dev role in the whole project tm_beta.",
    );
    expect(within(card("11111111")).getByTestId("what").textContent).toBe("Starts the initiative «Phase 6».");
    expect(within(card("66666666")).getByTestId("what").textContent).toBe("Closes the signal 88888888: Rotated.");

    // A draft made after an access change waits for it, and says so.
    expect(box("55555555").disabled).toBe(true);
    expect(within(card("55555555")).getByTestId("unselectable").textContent).toContain("sign or discard 44444444 first: this draft needs it");
    fireEvent.click(box("55555555"));
    expect(screen.queryByTestId("batch-bar")).toBeNull();
  });

  it("signs a team's drafts together from one button, after the review", async () => {
    const { calls, credentials } = show();
    await screen.findAllByTestId("draft");
    fireEvent.click(screen.getByRole("button", { name: "Sign these 3 together" }));
    const items = within(screen.getByTestId("batch-review")).getAllByTestId("review-draft");
    expect(items.map((i) => i.dataset.short)).toEqual(["11111111", "22222222", "33333333"]);
    expect(items.map((i) => within(i).getByTestId("what").textContent)).toEqual([
      "Starts the initiative «Phase 6».",
      `Creates the task «Batch API» in ${id("1").slice(7, 15)}.`,
      `Creates the task «Sign page» in ${id("1").slice(7, 15)}.`,
    ]);
    expect(credentials.gets).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Sign with one passkey prompt" }));
    const results = await screen.findAllByTestId("batch-result");
    expect(results.map((r) => r.dataset.status)).toEqual(["valid", "valid", "valid"]);
    expect(credentials.gets).toHaveLength(1);
    expect(calls.filter((c) => c.path.endsWith("/drafts/batch/signature"))).toHaveLength(1);
    await waitFor(() => expect(screen.getByTestId("left").textContent).toBe("4 drafts left to sign."));
  });

  it("shows every selected draft in signing order before the one prompt, then a result per draft", async () => {
    const { calls, credentials } = show();
    await screen.findAllByTestId("draft");
    fireEvent.click(box("33333333"));
    fireEvent.click(screen.getByRole("button", { name: "Review and sign" }));

    const review = screen.getByTestId("batch-review");
    const items = within(review).getAllByTestId("review-draft");
    expect(items.map((i) => [i.dataset.type, i.dataset.short])).toEqual([
      ["initiative.created", "11111111"],
      ["task.created", "22222222"],
      ["task.created", "33333333"],
    ]);
    expect(items[0]?.textContent).toContain("Phase 6");
    expect(items[1]?.textContent).toContain("tm_acme");
    expect(items[1]?.textContent).toContain("Batch API");
    expect(within(items[1] as HTMLElement).getByTestId("content").textContent).toContain(
      "Sign several drafts\nwith one prompt.",
    );
    expect(within(items[2] as HTMLElement).queryByTestId("content")).toBeNull();
    expect(within(review).getByTestId("batch-count").textContent).toBe("3 drafts, one passkey prompt");
    expect(screen.queryAllByTestId("draft")).toEqual([]); // the review replaces the list
    expect(credentials.gets).toEqual([]);
    expect(calls.some((c) => c.path.includes("/batch/"))).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Sign with one passkey prompt" }));
    const results = await screen.findAllByTestId("batch-result");
    expect(results.map((r) => [r.dataset.short, r.dataset.status])).toEqual([
      ["11111111", "valid"],
      ["22222222", "valid"],
      ["33333333", "valid"],
    ]);
    expect(within(results[0] as HTMLElement).getByTestId("result-text").textContent).toBe(
      "Draft 11111111 signed and recorded.",
    );
    expect(results[0]?.textContent).toContain("Starts the initiative «Phase 6».");
    expect(credentials.gets).toHaveLength(1);
    const challenge = credentials.gets[0]?.publicKey?.challenge as Uint8Array;
    expect(encode(challenge)).toBe(encode(await batchChallenge([id("1"), id("2"), id("3")])));
    const submitted = calls.find((c) => c.path === "/api/t/tm_acme/drafts/batch/signature");
    expect(submitted?.body).toEqual({
      drafts: [id("1"), id("2"), id("3")],
      credential_id: "AQID",
      client: "BA",
      authenticator: "BQ",
      signature: "MEU",
    });
    await waitFor(() => expect(screen.queryAllByTestId("draft").map((c) => c.dataset.short)).not.toContain("11111111"));
  });

  it("says which drafts were not submitted after a refused one", async () => {
    show({ results: ["invalid", "not_submitted", "not_submitted"] });
    await screen.findAllByTestId("draft");
    fireEvent.click(box("33333333"));
    fireEvent.click(screen.getByRole("button", { name: "Review and sign" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign with one passkey prompt" }));
    const results = await screen.findAllByTestId("batch-result");
    expect(results.map((r) => within(r).getByTestId("result-text").textContent)).toEqual([
      "Agatha refused the signature of 11111111: webauthn_challenge.",
      "Draft 22222222 was not submitted, as an earlier draft was refused; it is still a draft.",
      "Draft 33333333 was not submitted, as an earlier draft was refused; it is still a draft.",
    ]);
  });

  it("signs one selected draft with the single scheme", async () => {
    const { calls, credentials } = show();
    await screen.findAllByTestId("draft");
    fireEvent.click(box("11111111"));
    fireEvent.click(screen.getByRole("button", { name: "Review and sign" }));
    expect(screen.getAllByTestId("review-draft")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Sign with one passkey prompt" }));
    const [result] = await screen.findAllByTestId("batch-result");
    expect(within(result as HTMLElement).getByTestId("result-text").textContent).toBe(
      "Draft 11111111 signed and recorded.",
    );
    expect(calls.map((c) => c.path).filter((p) => p !== "/api/drafts" && p !== "/api")).toEqual([
      "/api/webauthn/sign/options",
      `/api/drafts/${encodeURIComponent(id("1"))}/signature`,
    ]);
    expect(credentials.gets).toHaveLength(1);
  });

  it("asks for no passkey when the node's challenge is not that of the drafts shown", async () => {
    const { calls, credentials } = show({ signed: (ids) => [...ids, id("f")] });
    await screen.findAllByTestId("draft");
    fireEvent.click(box("22222222"));
    fireEvent.click(screen.getByRole("button", { name: "Review and sign" }));
    fireEvent.click(screen.getByRole("button", { name: "Sign with one passkey prompt" }));
    await waitFor(() => expect(screen.getByTestId("message").textContent).toContain("nothing was signed"));
    expect(credentials.gets).toEqual([]);
    expect(calls.filter((c) => c.path.endsWith("/drafts/batch/signature"))).toEqual([]);
    expect(calls.filter((c) => c.path.endsWith("/batch/options"))).toHaveLength(1);
  });
});

describe("Sign page, a list of proposals", () => {
  afterEach(cleanup);

  it("says how many dependencies a list confirms and lists each by its tasks", async () => {
    const [schema, api, charts] = [id("2"), id("3"), id("6")];
    const dependency = (n: string, from: string, fromTitle: string, to: string, toTitle: string) => ({
      id: id(n),
      kind: "dependency",
      from,
      to,
      from_title: fromTitle,
      to_title: toTitle,
      origin: "declared",
      state: "proposed",
    });
    const list: DraftSummary = {
      ...draft("tm_acme", "dependency.confirmed", "9", { proposals: [id("a"), id("b")] }),
      context: {
        proposal_kind: "dependency",
        listed: [dependency("a", api, "API", schema, "Schema"), dependency("b", charts, "Charts", schema, "Schema")],
      },
    };
    const node = new Api("tok", async () => Response.json({ node: "n_luis_mac", drafts: [list] }));
    render(<SignPage api={node} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    const shown = await screen.findByTestId("draft");
    expect(within(shown).getByTestId("what").textContent).toBe(
      "Confirms 2 proposed dependencies: each task waits for the task it depends on.",
    );
    expect(within(shown).getAllByTestId("listed-entry").map((li) => li.textContent)).toEqual([
      "API → Schema (aaaaaaaa)",
      "Charts → Schema (bbbbbbbb)",
    ]);
  });
});

describe("Sign page, a passkey registration", () => {
  afterEach(cleanup);

  it("shows the fingerprint to compare with the one the person's node printed", async () => {
    const registration: DraftSummary = {
      ...draft("tm_acme", "key.registered", "8", {
        key: "k_ana_0123abcd",
        key_class: "presence",
        person: "p_ana",
        public_key: "BAAA",
      }),
      context: {
        fingerprint: "3f2a 91c0 7be4 d215 aa01",
        fingerprint_phrase: "dance pistol vehicle cotton river fringe hockey edit",
      },
    };
    const api = new Api("tok", async () => Response.json({ node: "n_luis_mac", drafts: [registration] }));
    render(<SignPage api={api} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    const note = await screen.findByTestId("passkey-registration");
    expect(note.textContent).toContain("Sign this only if this passkey was created just now for p_ana");
    expect(note.textContent).toContain("compare them out loud with the ones p_ana's node printed");
    expect(within(note).getByTestId("fingerprint-phrase").textContent).toBe(
      "dance pistol vehicle cotton river fringe hockey edit",
    );
    expect(within(within(note).getByTestId("technical")).getByTestId("fingerprint").textContent).toBe(
      "3f2a 91c0 7be4 d215 aa01",
    );
  });
});

// A node listing `listed`; each single signature answers `status` and removes the
// draft unless it is invalid.
function node(listed: DraftSummary[], status: "valid" | "pending" | "invalid" = "valid") {
  let remaining = [...listed];
  return new Api("tok", async (path, init) => {
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    if (path === "/api/drafts") {
      return Response.json({ node: "n_luis_mac", drafts: remaining });
    }
    if (path === "/api/webauthn/sign/options") {
      const publicKey = { challenge: "BwgJ", rpId: "localhost", allowCredentials: [], userVerification: "required" };
      return Response.json({ draft: listed.find((d) => d.id === body.draft), publicKey });
    }
    const single = /^\/api\/drafts\/([^/]+)\/signature$/.exec(path);
    if (single !== null) {
      const signed = decodeURIComponent(single[1] ?? "");
      if (status !== "invalid") {
        remaining = remaining.filter((d) => d.id !== signed);
      }
      const reason = status === "invalid" ? "role_missing" : "";
      return Response.json({ id: signed, team: "tm_acme", status, reason, detail: "", duplicate: false }, { status: 201 });
    }
    return Response.json({ detail: "unexpected" }, { status: 500 });
  });
}

describe("Sign page, after a signature", () => {
  afterEach(cleanup);

  it("shows the result of each draft signed and what is left", async () => {
    render(<SignPage api={node(DRAFTS)} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    await screen.findAllByTestId("draft");
    fireEvent.click(within(card("44444444")).getByRole("button", { name: "Sign" }));
    const [result] = await screen.findAllByTestId("batch-result");
    expect(result?.dataset.status).toBe("valid");
    expect(result?.textContent).toBe(
      "Draft 44444444 signed and recorded. Gives p_ana the dev role in the whole project tm_beta.",
    );
    await waitFor(() => expect(screen.getByTestId("left").textContent).toBe("6 drafts left to sign."));

    // A second signature adds its result under the first.
    fireEvent.click(within(card("66666666")).getByRole("button", { name: "Sign" }));
    await waitFor(() => expect(screen.getAllByTestId("batch-result")).toHaveLength(2));
    expect(screen.getAllByTestId("batch-result").map((r) => r.dataset.short)).toEqual(["44444444", "66666666"]);
    await waitFor(() => expect(screen.getByTestId("left").textContent).toBe("5 drafts left to sign."));
  });

  it("says why a signature was refused and keeps the draft", async () => {
    render(<SignPage api={node([GRANT], "invalid")} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    await screen.findAllByTestId("draft");
    fireEvent.click(screen.getByRole("button", { name: "Sign" }));
    const [result] = await screen.findAllByTestId("batch-result");
    expect(result?.dataset.status).toBe("invalid");
    expect(within(result as HTMLElement).getByTestId("result-text").textContent).toBe(
      "Agatha refused the signature of 44444444: role_missing.",
    );
    await waitFor(() => expect(screen.getByTestId("left").textContent).toBe("1 draft left to sign."));
  });

  it("ends with the empty state when nothing is left", async () => {
    render(<SignPage api={node([SIGNAL])} locale="es" t={translator("es")} credentials={fakeCredentials()} />);
    await screen.findAllByTestId("draft");
    fireEvent.click(screen.getByRole("button", { name: "Firmar" }));
    await screen.findByTestId("empty");
    expect(screen.getByTestId("empty").textContent).toBe("Nada pendiente. Agatha sigue atenta.");
    // The next step (P15.24): drafts come from acting somewhere, the Inbox first.
    const next = screen.getByTestId("empty-next");
    expect(next.textContent).toBe(
      "Un borrador aparece aquí cuando actúas sobre una tarea, una decisión o Ajustes, o sobre un elemento de tu Bandeja de entrada.",
    );
    // The sidebar already links to the Inbox: no second link here.
    expect(within(next).queryByRole("link")).toBeNull();
    expect(screen.getByTestId("batch-result").dataset.status).toBe("valid");
    expect(screen.queryByTestId("left")).toBeNull();
  });
});

describe("Sign page, without waiting on the node (performance task d96698db)", () => {
  afterEach(cleanup);

  it("removes a signed draft at once, before the node lists the drafts again", async () => {
    let listed = 0;
    const api = new Api("tok", async (path, init) => {
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
      if (path === "/api/drafts") {
        listed += 1;
        // The list after the signature never answers.
        return listed === 1 ? Response.json({ drafts: [GRANT, SIGNAL] }) : new Promise<Response>(() => undefined);
      }
      if (path === "/api/webauthn/sign/options") {
        const publicKey = { challenge: "BwgJ", rpId: "localhost", allowCredentials: [], userVerification: "required" };
        return Response.json({ draft: GRANT, publicKey, body });
      }
      if (path.endsWith("/signature")) {
        return Response.json({ id: GRANT.id, team: "tm_beta", status: "valid", reason: "", detail: "", duplicate: false }, { status: 201 });
      }
      return Response.json({ detail: "unexpected" }, { status: 500 });
    });
    render(<SignPage api={api} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    await screen.findAllByTestId("draft");
    fireEvent.click(within(card("44444444")).getByRole("button", { name: "Sign" }));
    await screen.findByTestId("batch-result");
    await waitFor(() => expect(screen.getAllByTestId("draft").map((d) => d.dataset.short)).toEqual(["66666666"]));
  });

  it("never says nothing is left while the drafts a signature made are read", async () => {
    // Signing a project's creation makes its founder's role draft on the node.
    let listed = 0;
    let answerSecond: () => void = () => undefined;
    const api = new Api("tok", async (path) => {
      if (path === "/api/drafts") {
        listed += 1;
        if (listed === 1) {
          return Response.json({ drafts: [SIGNAL] });
        }
        return new Promise<Response>((resolve) => (answerSecond = () => resolve(Response.json({ drafts: [GRANT] }))));
      }
      if (path === "/api/webauthn/sign/options") {
        const publicKey = { challenge: "BwgJ", rpId: "localhost", allowCredentials: [], userVerification: "required" };
        return Response.json({ draft: SIGNAL, publicKey });
      }
      if (path.endsWith("/signature")) {
        return Response.json({ id: SIGNAL.id, team: "tm_gamma", status: "valid", reason: "", detail: "", duplicate: false }, { status: 201 });
      }
      return Response.json({ detail: "unexpected" }, { status: 500 });
    });
    render(<SignPage api={api} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    await screen.findAllByTestId("draft");
    fireEvent.click(screen.getByRole("button", { name: "Sign" }));
    await screen.findByTestId("batch-result");
    await waitFor(() => expect(screen.queryAllByTestId("draft")).toHaveLength(0));
    await waitFor(() => expect(listed).toBe(2));
    expect(screen.queryByTestId("empty")).toBeNull();
    answerSecond();
    expect((await screen.findAllByTestId("draft")).map((d) => d.dataset.short)).toEqual(["44444444"]);
    expect(screen.queryByTestId("empty")).toBeNull();
  });

  it("says it is checking a first passkey instead of showing Sign and taking it away", async () => {
    let answer: (status: object) => void = () => undefined;
    const api = new Api("tok", async (path) => {
      if (path === "/api") {
        return Response.json({ node: "n", version: "0", teams: ["tm_gamma"], persons: { tm_gamma: "p_luis" }, web: true, hosted: "https://agatha.example" });
      }
      if (path === "/api/drafts") {
        return Response.json({ drafts: [SIGNAL] });
      }
      if (path === "/api/t/tm_gamma/passkey") {
        return new Promise<Response>((resolve) => (answer = (status) => resolve(Response.json(status))));
      }
      return Response.json({ detail: "unexpected" }, { status: 500 });
    });
    render(<SignPage api={api} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    const checking = await screen.findByRole("button", { name: "Checking…" });
    expect((checking as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Sign" })).toBeNull();
    answer({ state: "active", approver: null, draft: null });
    expect(await screen.findByRole("button", { name: "Sign" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Checking…" })).toBeNull();
  });
});

describe("Sign page, drafts of another origin", () => {
  afterEach(cleanup);

  it("sends a draft kept by the person's account to sign it there, not to a dead end", async () => {
    const account = "https://app.example.com";
    const kept = { ...SIGNAL, kept_by: account, origins: [account] };
    render(<SignPage api={node([kept])} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    await screen.findAllByTestId("draft");
    expect(screen.queryByTestId("group-here")).toBeNull();
    const card = within(screen.getByTestId("group-other")).getByTestId("draft");
    expect(within(card).getByTestId("account").textContent).toContain(
      `Your account at ${account} keeps this draft: sign it there, on any device signed in to it.`,
    );
    expect(within(card).getByRole("link", { name: "Sign it there" }).getAttribute("href")).toBe(
      `${account}/sign?draft=66666666`,
    );
    expect(within(card).queryByRole("button", { name: "Sign" })).toBeNull();
  });

  it("signs here a draft kept by an account at this page's own origin", async () => {
    const kept = { ...SIGNAL, kept_by: window.location.origin, origins: [window.location.origin] };
    render(<SignPage api={node([kept])} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    await screen.findAllByTestId("draft");
    expect(screen.queryByTestId("group-other")).toBeNull();
    expect(within(screen.getByTestId("group-together")).getByTestId("draft").dataset.short).toBe("66666666");
  });

  it("says where to sign a draft whose passkeys sign at another address", async () => {
    const there = "https://agatha.example.com";
    const remote = { ...draft("tm_example", "role.granted", "9", { person: "p_agatha_server", role: "observer", scope: "team" }), origins: [there] };
    // A team with several origins is signed at any of them (SPEC section 3).
    const local = { ...SIGNAL, origins: ["http://localhost:7340", window.location.origin] };
    render(<SignPage api={node([remote, local])} locale="en" t={translator("en")} credentials={fakeCredentials()} />);
    await screen.findAllByTestId("draft");
    const elsewhere = screen.getByTestId("group-other");
    expect(elsewhere.querySelector(":scope > h2")?.textContent).toBe("Sign on another device");
    const remoteCard = within(elsewhere).getByTestId("draft");
    expect(remoteCard.dataset.short).toBe("99999999");
    expect(within(remoteCard).getByTestId("what").textContent).toBe(
      "Gives p_agatha_server the observer role in the whole project tm_example.",
    );
    expect(within(remoteCard).getByTestId("elsewhere").textContent).toContain(`sign at ${there}, not on this page`);
    expect(within(remoteCard).getByRole("link", { name: "Sign it there" }).getAttribute("href")).toBe(
      `${there}/sign?draft=99999999`,
    );
    expect(within(remoteCard).queryByRole("button", { name: "Sign" })).toBeNull();
    expect(within(screen.getByTestId("group-together")).getByTestId("draft").dataset.short).toBe("66666666");
  });
});
