// @vitest-environment happy-dom
// "Return to this decision" (task "Decision graph (4/4)"; decisions 2b48a131 and
// 1b7ac920): on the Decisions map's panel and on the decision's page. The plans are
// the node's (`fixtures/decision-return-plan.json`, `agatha_node.returns.plan` of the
// Map log, checked by node/tests/test_web_return_fixture.py); the drafts the fake
// node makes follow `POST /api/t/{team}/decisions/{id}/return` (record 0196).
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Api, type DecisionGraphView, type DecisionView, type DraftSummary, type MembersView, type ReturnPlanView } from "./api";
import { batchChallenge } from "./batch";
import { encode } from "./base64url";
import { DecisionPage } from "./DecisionPage";
import { DecisionsPage } from "./DecisionsPage";
import FIXTURE from "./fixtures/decision-graph.json";
import PLAN_FIXTURE from "./fixtures/decision-return-plan.json";
import { type Locale, translator } from "./i18n";
import { decisionPath, taskPath } from "./routes";
import type { Credentials } from "./webauthn";

const TEAM = "tm_test";
const VIEW = FIXTURE as DecisionGraphView;
const PLANS = PLAN_FIXTURE as Record<string, ReturnPlanView>;
const idOf = (subject: string) => VIEW.decisions.find((d) => d.subject === subject)?.id ?? "";
const PICK = idOf("Pick");
const STORE2 = idOf("Store v2");
const SIDEBAR = idOf("Sidebar");
const short = (id: string) => id.slice(7, 15);
const INITIATIVE = PLANS[STORE2]?.initiative ?? "";
const OTHER = "sha256:" + "5".repeat(64);
const id = (c: string) => `sha256:${c.repeat(64)}`;
const PROPOSED = id("1");
const SIGNED = id("2");
const TASK = id("3");
const MS = 1792569600000;

interface Call {
  method: string;
  path: string;
  body: unknown;
}

interface Node {
  // The person's roles in the team scope ("team") or an initiative.
  roles?: { scope: string; role: string }[];
  // The initiatives the board offers, and whether core lets the person create a task in each.
  initiatives?: { id: string; title: string; create: boolean }[];
  // The node's answer to the batch's signature; every draft valid by default.
  results?: ("valid" | "invalid")[];
  // Makes the node's drafts differ from the plan shown (the log moved meanwhile).
  moved?: boolean;
  // Makes the node's challenge another batch's.
  lying?: boolean;
}

const ALLOWED: Node = {
  roles: [
    { scope: "team", role: "decider" },
    { scope: "team", role: "dev" },
  ],
  initiatives: [
    { id: INITIATIVE, title: "I", create: true },
    { id: OTHER, title: "Closed", create: false },
  ],
};

function members(node: Node): MembersView {
  const roles = (node.roles ?? []).map((r) => ({ ...r, title: null, warnings: [] }));
  return {
    team: TEAM,
    kind: "team",
    name: "Globex",
    person: "p_luis",
    node: "n_luis",
    actions: [],
    roles: [],
    role_scopes: [],
    members: [{ person: "p_luis", name: "Luis", added_by: "p_luis", roles, keys: [], actions: [] }],
    drafts: [],
  };
}

function board(node: Node) {
  return {
    at: null,
    initiatives: (node.initiatives ?? []).map((i) => ({
      id: i.id,
      title: i.title,
      state: "in_progress",
      priority: 1,
      repos: [],
      tasks: [],
      actions: i.create ? ["task.created"] : [],
    })),
  };
}

function draft(draftId: string, type: string, data: Record<string, unknown>, blocked: string[] = []): DraftSummary {
  return { id: draftId, short: short(draftId), team: TEAM, type, person: "p_luis", data, context: {}, blocked_by: blocked, ready: true, created_ms: MS };
}

// The three drafts of `POST .../return` (agatha_node.returns.draft), in signing order.
function drafted(plan: ReturnPlanView, initiative: string, moved: boolean) {
  const merges = moved ? plan.merges.slice(1) : plan.merges;
  const anchors = merges.flatMap((m) => [
    { kind: "commit", repo: m.repo, sha: m.merge_commit },
    { kind: "pr", repo: m.repo, number: m.number },
  ]);
  const proposed = draft(PROPOSED, "decision.proposed", {
    subject: plan.title,
    alternatives: [`Revert the ${merges.length} merges after the point of decision ${short(plan.decision)}`],
    recommended: 0,
    scope: "team",
    returns_to: plan.decision,
    anchors,
  });
  const signed = draft(SIGNED, "decision.signed", { proposal: PROPOSED, choice: 0 }, [short(PROPOSED)]);
  const task = draft(TASK, "task.created", { initiative, title: plan.title, implements: [PROPOSED] }, [short(PROPOSED)]);
  return { decision: plan.decision, initiative, drafts: [proposed, signed, { ...task, content: { kind: "brief", text: plan.plan } }], batch: [PROPOSED, SIGNED, TASK] };
}

function fakeNode(node: Node, calls: Call[], extra: (method: string, path: string) => Response | null = () => null): Api {
  return new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    const answered = extra(method, path);
    if (answered !== null) {
      return answered;
    }
    if (path === "/api") {
      return Response.json({ node: "n_server", version: "0", teams: [TEAM], kinds: { [TEAM]: "project" }, persons: {}, web: true });
    }
    if (path === `/api/t/${TEAM}/members`) {
      return Response.json(members(node));
    }
    if (path === `/api/t/${TEAM}/board`) {
      return Response.json(board(node));
    }
    if (path === `/api/t/${TEAM}/decision-graph`) {
      return Response.json(VIEW);
    }
    const after = /^\/api\/t\/tm_test\/decisions\/([^/]+)\/after$/.exec(path);
    if (after !== null) {
      return Response.json({ detail: "no point" }, { status: 409 });
    }
    const plan = /^\/api\/t\/tm_test\/decisions\/([^/]+)\/return-plan$/.exec(path);
    if (plan !== null && method === "GET") {
      const shown = PLANS[decodeURIComponent(plan[1] ?? "")];
      return shown === undefined
        ? Response.json({ detail: "nothing was merged after the point", reason: "nothing_after" }, { status: 409 })
        : Response.json(shown);
    }
    const back = /^\/api\/t\/tm_test\/decisions\/([^/]+)\/return$/.exec(path);
    if (back !== null && method === "POST") {
      const shown = PLANS[decodeURIComponent(back[1] ?? "")] as ReturnPlanView;
      return Response.json(drafted(shown, body.initiative ?? shown.initiative, node.moved === true), { status: 201 });
    }
    if (path === `/api/t/${TEAM}/webauthn/sign/batch/options`) {
      const ids: string[] = body.drafts;
      const challenge = await batchChallenge(node.lying === true ? [...ids, id("f")] : ids);
      const publicKey = { challenge: encode(challenge), rpId: "localhost", allowCredentials: [], userVerification: "required", timeout: 1000 };
      return Response.json({ drafts: [], batch: [...ids].sort(), publicKey });
    }
    if (path === `/api/t/${TEAM}/drafts/batch/signature`) {
      const ids: string[] = body.drafts;
      const statuses = node.results ?? ids.map(() => "valid" as const);
      const results = ids.map((d, i) => ({
        id: d,
        short: short(d),
        type: "decision.proposed",
        status: statuses[i],
        reason: statuses[i] === "invalid" ? "authority" : "",
        detail: "",
        duplicate: false,
      }));
      return Response.json({ team: TEAM, batch: [...ids].sort(), results }, { status: 201 });
    }
    if (method === "DELETE" && path.startsWith("/api/drafts/")) {
      return new Response(null, { status: 204 });
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
}

function passkey(refuse = false): Credentials & { gets: CredentialRequestOptions[] } {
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
      if (refuse) {
        throw new DOMException("The operation either timed out or was not allowed.", "NotAllowedError");
      }
      return credential as unknown as Credential;
    },
  };
}

function onMap(decision: string, node: Node = ALLOWED, options: { refuse?: boolean; locale?: Locale } = {}) {
  const calls: Call[] = [];
  const credentials = passkey(options.refuse);
  const locale = options.locale ?? "en";
  const api = fakeNode(node, calls);
  render(
    <DecisionsPage
      api={api}
      locale={locale}
      t={translator(locale)}
      search={`?project=${TEAM}&decision=${encodeURIComponent(decision)}`}
      replace={() => undefined}
      credentials={credentials}
    />,
  );
  return { calls, credentials };
}

const section = () => screen.findByTestId("return-section");
const opener = () => screen.findByRole("button", { name: "Return to this decision" });
const dialog = () => screen.getByRole("alertdialog");
const signButton = () => within(dialog()).getByRole("button", { name: "Sign with passkey" }) as HTMLButtonElement;
const typed = (text: string) => fireEvent.change(within(dialog()).getByRole("textbox", { name: /^Type .* to confirm$/ }), { target: { value: text } });
const picked = (initiative: string) =>
  fireEvent.change(within(dialog()).getByRole("combobox", { name: "Initiative of the return task" }), { target: { value: initiative } });
const asked = (calls: Call[], method: string, ending: string) => calls.filter((c) => c.method === method && c.path.endsWith(ending));

async function openDialog() {
  fireEvent.click(await opener());
  await screen.findByRole("alertdialog");
}

afterEach(() => {
  cleanup();
});

describe("return to a decision: who sees it", () => {
  it("is hidden without decider in the team, and without dev where a task can go", async () => {
    onMap(PICK, { ...ALLOWED, roles: [{ scope: "team", role: "dev" }] });
    expect(await screen.findByText(/needs the decider role in the project/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Return to this decision" })).toBeNull();
    cleanup();
    // decider, but core lets this person create a task in no initiative (no dev)
    const { calls } = onMap(PICK, { ...ALLOWED, initiatives: [{ id: OTHER, title: "Closed", create: false }] });
    expect(await screen.findByText(/needs the decider role in the project/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Return to this decision" })).toBeNull();
    expect(asked(calls, "GET", "/return-plan")).toEqual([]);
  });

  it("says why there is nothing to return to: no point, or nothing after it", async () => {
    const { calls } = onMap(idOf("Rejected"));
    await waitFor(async () => expect((await section()).textContent).toContain("Nothing to return to: this decision has no point"));
    expect(asked(calls, "GET", "/return-plan")).toEqual([]);
    cleanup();
    onMap(SIDEBAR);
    const why = await screen.findByTestId("return-why");
    expect(why.textContent).toBe("Nothing to return to: nothing that can be reverted was merged after its point.");
    expect(screen.queryByRole("button", { name: "Return to this decision" })).toBeNull();
  });

  it("offers it, as a destructive action, when the plan lists merges", async () => {
    onMap(PICK);
    const button = await opener();
    expect(button.className).toBe("danger");
    expect(screen.getByTestId("return-summary").textContent).toBe("A return would revert 5 merges after its point.");
  });
});

describe("return to a decision: the dialog", () => {
  it("lists what will be undone and says what merging the PR does", async () => {
    onMap(PICK);
    await openDialog();
    const shown = dialog();
    const plan = PLANS[PICK] as ReturnPlanView;
    expect(shown.getAttribute("aria-modal")).toBe("true");
    expect(within(shown).getByRole("heading", { level: 2 }).textContent).toBe(`Return to decision ${short(PICK)}: Pick`);
    // The destructive warning describes the dialog: announced with it.
    const warning = document.getElementById(shown.getAttribute("aria-describedby") ?? "") as HTMLElement;
    expect(warning.textContent).toContain("Merging that pull request removes their code from the default branch.");
    expect(warning.textContent).toContain("History is not rewritten");
    // The merges, newest first, as links with their merge commits, and their count.
    expect(within(shown).getByTestId("return-merges-title").textContent).toBe("Merges to revert, newest first (5)");
    const merges = within(shown).getAllByTestId("return-merge");
    expect(merges.map((li) => within(li).getByRole("link").textContent)).toEqual(plan.merges.map((m) => `${m.repo}#${m.number}`));
    expect(within(merges[0] as HTMLElement).getByRole("link").getAttribute("href")).toBe("https://github.com/org/web/pull/10");
    expect(merges.map((li) => li.querySelector("code")?.getAttribute("title"))).toEqual(plan.merges.map((m) => m.merge_commit));
    // The decisions and tasks whose work is undone, linked to their pages.
    const decisions = within(within(shown).getByTestId("return-decisions")).getAllByRole("link");
    expect(decisions.map((a) => a.textContent)).toEqual(["Sidebar", "Theme", "Store v2", "Store", "Cache"]);
    expect(decisions[2]?.getAttribute("href")).toBe(decisionPath(TEAM, STORE2));
    const tasks = within(within(shown).getByTestId("return-tasks")).getAllByRole("link");
    expect(tasks.map((a) => a.textContent)).toEqual(["W", "G", "C", "E"]);
    expect(tasks[0]?.getAttribute("href")).toMatch(/^\/t\/tm_test\/tasks\//);
    // The merge without a merge commit, apart, with why.
    const unrevertable = within(shown).getByTestId("return-unrevertable");
    expect(unrevertable.textContent).toContain("#8");
    expect(unrevertable.textContent).toContain("merged without a merge commit, so there is no commit to revert");
  });

  it("keeps Sign disabled until the short id is typed and an initiative picked", async () => {
    onMap(PICK);
    await openDialog();
    // Pick has no task: the return's task needs an initiative, picked among those
    // where core lets this person create one.
    const select = within(dialog()).getByRole("combobox", { name: "Initiative of the return task" }) as HTMLSelectElement;
    expect(select.required).toBe(true);
    expect(select.value).toBe("");
    expect([...select.options].map((o) => o.textContent)).toEqual(["Pick an initiative", "I"]);
    expect(signButton().disabled).toBe(true);
    typed(short(PICK).slice(0, 7));
    expect(signButton().disabled).toBe(true);
    typed(short(STORE2));
    expect(signButton().disabled).toBe(true);
    typed(` ${short(PICK).toUpperCase()} `);
    expect(signButton().disabled).toBe(true);
    picked(INITIATIVE);
    expect(signButton().disabled).toBe(false);
    typed("");
    expect(signButton().disabled).toBe(true);
  });

  it("defaults the initiative to the decision's own", async () => {
    onMap(STORE2);
    await openDialog();
    const select = within(dialog()).getByRole("combobox", { name: "Initiative of the return task" }) as HTMLSelectElement;
    expect(select.value).toBe(INITIATIVE);
    typed(short(STORE2));
    expect(signButton().disabled).toBe(false);
  });

  it("signs the three drafts with one batch request and links to the return task", async () => {
    const { calls, credentials } = onMap(PICK);
    await openDialog();
    typed(short(PICK));
    picked(INITIATIVE);
    fireEvent.click(signButton());
    const done = await screen.findByTestId("return-done");
    expect(asked(calls, "POST", `/decisions/${encodeURIComponent(PICK)}/return`).map((c) => c.body)).toEqual([{ initiative: INITIATIVE }]);
    expect(asked(calls, "POST", "/webauthn/sign/batch/options").map((c) => c.body)).toEqual([{ drafts: [PROPOSED, SIGNED, TASK] }]);
    expect(credentials.gets).toHaveLength(1);
    const signed = asked(calls, "POST", "/drafts/batch/signature");
    expect(signed).toHaveLength(1);
    expect((signed[0]?.body as { drafts: string[] }).drafts).toEqual([PROPOSED, SIGNED, TASK]);
    expect(asked(calls, "DELETE", "")).toEqual([]);
    const link = within(done).getByRole("link", { name: "Open the return task" });
    expect(link.getAttribute("href")).toBe(taskPath(TEAM, TASK));
    // The map reads the graph again, to show the return.
    await waitFor(() => expect(asked(calls, "GET", "/decision-graph").length).toBeGreaterThan(1));
  });

  it("discards the drafts when the passkey prompt is cancelled", async () => {
    const { calls, credentials } = onMap(STORE2, ALLOWED, { refuse: true });
    await openDialog();
    typed(short(STORE2));
    fireEvent.click(signButton());
    await waitFor(() => expect(asked(calls, "DELETE", `/api/drafts/${encodeURIComponent(PROPOSED)}`)).toHaveLength(1));
    expect(credentials.gets).toHaveLength(1);
    expect(asked(calls, "POST", "/drafts/batch/signature")).toEqual([]);
    const alert = await within(dialog()).findByRole("alert");
    expect(alert.textContent).toContain("Nothing was signed, and the drafts of the return were discarded.");
    // The dialog stays, to try again.
    expect(signButton().disabled).toBe(false);
  });

  it("discards the drafts and asks for no passkey when the challenge is another batch's", async () => {
    const { calls, credentials } = onMap(STORE2, { ...ALLOWED, lying: true });
    await openDialog();
    typed(short(STORE2));
    fireEvent.click(signButton());
    await waitFor(() => expect(asked(calls, "DELETE", `/api/drafts/${encodeURIComponent(PROPOSED)}`)).toHaveLength(1));
    expect(credentials.gets).toEqual([]);
  });

  it("discards the drafts and asks for no passkey when they differ from the plan shown", async () => {
    const { calls, credentials } = onMap(STORE2, { ...ALLOWED, moved: true });
    await openDialog();
    typed(short(STORE2));
    fireEvent.click(signButton());
    const alert = await within(dialog()).findByRole("alert");
    expect(alert.textContent).toContain("What a return would undo changed while this dialog was open.");
    expect(asked(calls, "DELETE", `/api/drafts/${encodeURIComponent(PROPOSED)}`)).toHaveLength(1);
    expect(asked(calls, "POST", "/webauthn/sign/batch/options")).toEqual([]);
    expect(credentials.gets).toEqual([]);
  });

  it("discards what was not signed when the node refuses the batch", async () => {
    const { calls } = onMap(STORE2, { ...ALLOWED, results: ["invalid", "invalid", "invalid"] });
    await openDialog();
    typed(short(STORE2));
    fireEvent.click(signButton());
    const alert = await within(dialog()).findByRole("alert");
    expect(alert.textContent).toContain(`Draft ${short(PROPOSED)} was not signed: authority.`);
    expect(asked(calls, "DELETE", `/api/drafts/${encodeURIComponent(PROPOSED)}`)).toHaveLength(1);
    expect(screen.queryByTestId("return-done")).toBeNull();
  });
});

describe("return to a decision: keyboard and screen readers", () => {
  it("traps the focus in the dialog, and Escape cancels it back to the button", async () => {
    const { calls } = onMap(PICK);
    const button = await opener();
    act(() => button.focus());
    fireEvent.click(button);
    const shown = await screen.findByRole("alertdialog");
    // The focus starts on the dialog's title, inside the dialog.
    expect(shown.contains(document.activeElement)).toBe(true);
    const cancel = within(shown).getByRole("button", { name: "Cancel" });
    const first = within(shown).getAllByRole("link")[0] as HTMLElement;
    // Sign is disabled: Cancel is the last control, and Tab wraps to the first.
    act(() => cancel.focus());
    fireEvent.keyDown(cancel, { key: "Tab" });
    expect(document.activeElement).toBe(first);
    fireEvent.keyDown(first, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(cancel);
    fireEvent.keyDown(shown, { key: "Escape" });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    expect(document.activeElement).toBe(button);
    // Escape closed the dialog only, not the panel around it.
    expect(screen.getByTestId("dmap-panel")).toBeTruthy();
    // Nothing was drafted, so nothing to discard.
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
  });

  it("closes with Cancel too", async () => {
    onMap(PICK);
    await openDialog();
    fireEvent.click(within(dialog()).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("speaks Spanish and Portuguese", async () => {
    onMap(STORE2, ALLOWED, { locale: "es" });
    fireEvent.click(await screen.findByRole("button", { name: "Volver a esta decisión" }));
    const shown = await screen.findByRole("alertdialog");
    expect(within(shown).getByRole("button", { name: "Firmar con passkey" })).toBeTruthy();
    cleanup();
    onMap(STORE2, ALLOWED, { locale: "pt-BR" });
    fireEvent.click(await screen.findByRole("button", { name: "Voltar a esta decisão" }));
    const mostrado = await screen.findByRole("alertdialog");
    expect(within(mostrado).getByRole("button", { name: "Assinar com passkey" })).toBeTruthy();
  });
});

describe("return to a decision on its page", () => {
  const signedView = (decision: string, subject: string): DecisionView => ({
    id: decision,
    decision: {
      subject,
      scope: "team",
      alternatives: ["yes", "no"],
      recommended: 0,
      proposed_by: { kind: "agent", person: "p_luis", tool: "claude-code" },
      history: [SIGNED],
      supersedes: {},
      replaces: [],
      state: "signed",
      choice: 0,
    },
    scope_title: null,
    proposed: { actor: { kind: "agent", person: "p_luis", tool: "claude-code" }, ms: MS },
    anchors: [],
    rule: null,
    rationale: { state: "none" },
    implemented_by: [],
    rule_version: null,
    steps: [],
    chain: [{ id: decision, subject, state: "signed", scope: "team", alternatives: ["yes", "no"], replaces: [] }],
    gates: {},
    keys: {},
    targets: {},
    tasks: [],
    person: "p_luis",
    actions: ["decision.superseded"],
    replacements: [],
    drafts: [],
  });

  function onPage(decision: string, subject: string, node: Node = ALLOWED) {
    const calls: Call[] = [];
    const credentials = passkey();
    const api = fakeNode(node, calls, (method, path) =>
      method === "GET" && path === `/api/t/${TEAM}/decisions/${encodeURIComponent(decision)}` ? Response.json(signedView(decision, subject)) : null,
    );
    render(<DecisionPage api={api} team={TEAM} id={decision} locale="en" t={translator("en")} navigate={() => undefined} credentials={credentials} />);
    return { calls, credentials };
  }

  it("offers the same dialog and signs it the same way", async () => {
    const { calls, credentials } = onPage(STORE2, "Store v2");
    await openDialog();
    typed(short(STORE2));
    fireEvent.click(signButton());
    const done = await screen.findByTestId("return-done");
    expect(credentials.gets).toHaveLength(1);
    expect(asked(calls, "POST", "/drafts/batch/signature")).toHaveLength(1);
    expect(within(done).getByRole("link", { name: "Open the return task" }).getAttribute("href")).toBe(taskPath(TEAM, TASK));
  });

  it("says why when there is nothing after its point, and hides it without the roles", async () => {
    onPage(SIDEBAR, "Sidebar");
    expect((await screen.findByTestId("return-why")).textContent).toContain("nothing that can be reverted was merged after its point");
    cleanup();
    onPage(STORE2, "Store v2", { ...ALLOWED, roles: [] });
    expect(await screen.findByText(/needs the decider role in the project/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Return to this decision" })).toBeNull();
  });
});
