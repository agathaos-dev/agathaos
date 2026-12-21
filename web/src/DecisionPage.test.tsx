// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type ChainDecision, type DecisionStep, type DecisionView, type DraftSummary, type GateEvaluation } from "./api";
import { DecisionPage } from "./DecisionPage";
import { translator } from "./i18n";
import { PEOPLE, membersView, visibleText } from "./testing/technical";

const TEAM = "tm_acme";
const id = (c: string) => `sha256:${c.repeat(64)}`;
const DECISION = id("d");
const SIGNED = id("a");
const FIRST = id("b");
const SECOND = id("c");
const OLDER = id("0");
const NEWER = id("7");
const GATE = id("9");
const EVALUATION = id("e");
const FILE = { kind: "file", repo: "github.com/acme/api", path: "src/pay.py", commit: "c0ffee1234" };
// A structural violation as agatha-scan reports it (decision 0080).
const VIOLATION = {
  rule: DECISION,
  kind: "must_not_depend",
  reason: "reference",
  from: "src/payments/pay.py",
  to: "src/inventory/stock.py",
  references: 2,
  anchors: [
    { kind: "file", repo: "github.com/acme/api", path: "src/payments/pay.py", commit: "c0ffee1234", line: 12 },
    { kind: "symbol", repo: "github.com/acme/api", symbol: "inventory/stock().", commit: "c0ffee1234" },
  ],
};
const EVALUATED = (target: string): GateEvaluation => ({
  id: EVALUATION,
  gate: GATE,
  target: target.startsWith("pr:") ? { kind: "pr", repo: "github.com/acme/api", number: 7 } : target,
  target_key: target,
  commit: "c0ffee1234",
  scanner_version: "0.1.0",
  index_hash: `sha256:${"4".repeat(64)}`,
  rule_versions: [DECISION],
  result: "failed",
  violations: [VIOLATION],
  other_violations: 1,
  actor: { kind: "system", node: "n_ci", source: "agatha-scan" },
  key: "k_ci",
  trusted: true,
  ms: 1792569600000,
});
const MS = 1792569600000;
const LUIS = { kind: "person", person: "p_luis" };
const pathOf = (decision: string) => `/t/${TEAM}/decisions/${encodeURIComponent(decision)}`;
const PATH = pathOf(DECISION);
const ALTERNATIVES = [
  { id: "a", title: "Files" },
  { id: "b", title: "SQLite" },
  { id: "c", title: "Postgres" },
];
// Rules on alternatives: the rule in force is the signed alternative's, none for SQLite.
const FILES_RULE = { kind: "must_not_depend", from: "src/drafts/**", to: "src/db/**" };
const POSTGRES_RULE = { kind: "layers", layers: ["web/**", "server/**"] };
const RULED = [
  { id: "a", title: "Files", rule: FILES_RULE },
  { id: "b", title: "SQLite" },
  { id: "c", title: "Postgres", rule: POSTGRES_RULE },
];

const PROPOSED: DecisionView = {
  id: DECISION,
  decision: {
    subject: "Where drafts live",
    scope: "team",
    alternatives: ALTERNATIVES,
    recommended: "a",
    proposed_by: { kind: "agent", person: "p_luis", tool: "claude-code" },
    history: [],
    supersedes: {},
    replaces: [],
    state: "proposed",
  },
  scope_title: null,
  proposed: { actor: { kind: "agent", person: "p_luis", tool: "claude-code" }, ms: MS },
  anchors: [FILE],
  rule: null,
  rationale: { state: "none" },
  implemented_by: [],
  rule_version: null,
  steps: [],
  chain: [link(DECISION, "Where drafts live", "proposed")],
  gates: {},
  keys: {},
  targets: {},
  tasks: [],
  person: "p_luis",
  actions: ["decision.signed", "decision.rejected"],
  replacements: [],
  drafts: [],
};

function link(decision: string, subject: string, state: string, fields: Partial<ChainDecision> = {}): ChainDecision {
  return { id: decision, subject, state, scope: "team", alternatives: ALTERNATIVES, replaces: [], ...fields };
}

function step(fields: Partial<DecisionStep> & Pick<DecisionStep, "id" | "type">): DecisionStep {
  return { actor: LUIS, ms: MS, supersedes: [], superseded_by: [], ...fields };
}

function decision(fields: Partial<DecisionView["decision"]>, view: Partial<DecisionView> = {}): DecisionView {
  return { ...PROPOSED, ...view, decision: { ...PROPOSED.decision, ...fields } };
}

const SIGNED_VIEW = decision(
  { state: "signed", choice: "a", history: [SIGNED] },
  {
    steps: [step({ id: SIGNED, type: "decision.signed", choice: "a" })],
    chain: [link(DECISION, "Where drafts live", "signed", { choice: "a" })],
    actions: ["decision.superseded"],
  },
);

// The middle decision of a chain of three: OLDER -> DECISION -> NEWER, NEWER in force.
const CHAIN_VIEW = decision(
  {
    state: "superseded",
    choice: "b",
    history: [SIGNED, FIRST],
    supersedes: { [FIRST]: [SIGNED] },
    superseded_by: NEWER,
    replaces: [OLDER],
  },
  {
    steps: [
      step({ id: SIGNED, type: "decision.signed", choice: "b", superseded_by: [FIRST] }),
      step({
        id: FIRST,
        type: "decision.superseded",
        actor: { kind: "person", person: "p_ana" },
        by: NEWER,
        by_subject: "Where drafts live, hosted",
        supersedes: [SIGNED],
      }),
    ],
    chain: [
      link(OLDER, "Where drafts live, one node", "superseded", { choice: "a", superseded_by: DECISION }),
      link(DECISION, "Where drafts live", "superseded", { choice: "b", superseded_by: NEWER, replaces: [OLDER] }),
      link(NEWER, "Where drafts live, hosted", "signed", { choice: "c", replaces: [DECISION] }),
    ],
    actions: [],
  },
);

function draftOf(type: string, data: Record<string, unknown>): DraftSummary {
  return {
    id: id("f"),
    short: "ffffffff",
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

function show(view: DecisionView | Response, locale: "en" | "es" | "pt-BR" = "en") {
  const calls: Call[] = [];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    if (path === `/api/t/${TEAM}/decisions/${encodeURIComponent(DECISION)}` && method === "GET") {
      return view instanceof Response ? view : Response.json(view);
    }
    if (path === `/api/t/${TEAM}/members` && method === "GET") {
      return Response.json(membersView(TEAM, PEOPLE));
    }
    if (path === `/api/t/${TEAM}/drafts` && method === "POST") {
      return Response.json({ draft: draftOf(body.type, body.data) }, { status: 201 });
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  const navigate = vi.fn<(url: string) => void>();
  render(<DecisionPage api={api} team={TEAM} id={DECISION} locale={locale} t={translator(locale)} navigate={navigate} />);
  return { calls, navigate };
}

function posted(calls: Call[]): unknown[] {
  return calls.filter((c) => c.method === "POST").map((c) => c.body);
}

// The alternatives, once the people are named (every fixture names Luis).
async function alternativesShown(): Promise<HTMLElement[]> {
  const shown = await screen.findAllByTestId("alternative");
  await screen.findAllByText(/Luis/);
  return shown;
}

// The Sign page the view sent the person to, and the way back it carries.
function signedAt(navigate: ReturnType<typeof vi.fn>): { draft: string | null; back: string | null } {
  const [url] = navigate.mock.calls[0] as [string];
  const params = new URL(url, "http://localhost").searchParams;
  expect(url.startsWith("/sign?")).toBe(true);
  return { draft: params.get("draft"), back: params.get("back") };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("decision view", () => {
  it("titles a long decision with its short title, gives the full subject under it, and links to the map", async () => {
    const subject =
      "Spec question 0013: conflicts in the inbox — what resolves a queue conflict, who sees it, role conflicts that never close, one item per pair";
    show({ ...PROPOSED, decision: { ...PROPOSED.decision, subject } });
    expect(await screen.findByRole("heading", { level: 1, name: "Spec question 0013: conflicts in the inbox" })).toBeTruthy();
    expect(screen.getByTestId("decision-subject").textContent).toBe(subject);
    const map = screen.getByRole("link", { name: "Show on the Decisions map" });
    expect(map.getAttribute("href")).toBe(`/decisions?project=${TEAM}&decision=${encodeURIComponent(DECISION)}`);
    cleanup();
    // A short subject is its own title, once.
    show(PROPOSED, "es");
    expect(await screen.findByRole("heading", { level: 1, name: "Where drafts live" })).toBeTruthy();
    expect(screen.queryByTestId("decision-subject")).toBeNull();
    expect(screen.getByRole("link", { name: "Ver en el mapa de decisiones" })).toBeTruthy();
    cleanup();
    // Another decision of its chain: its short title, the full subject on hover.
    const long = "Where drafts live, hosted: drafts follow the person to every node of the organization, through the server";
    show({ ...CHAIN_VIEW, chain: CHAIN_VIEW.chain.map((d) => (d.id === NEWER ? { ...d, subject: long } : d)) });
    const chain = await screen.findAllByTestId("chain-decision");
    const newer = within(chain[2]!).getByRole("link", { name: "Where drafts live, hosted: drafts follow the person to…" });
    expect([newer.getAttribute("href"), newer.getAttribute("title")]).toEqual([pathOf(NEWER), long]);
  });

  it("shows a proposed decision with its alternatives, anchors and history", async () => {
    show(PROPOSED);
    expect(await screen.findByRole("heading", { level: 1, name: "Where drafts live" })).toBeTruthy();
    expect(screen.getByTestId("state").textContent).toBe("Proposed");
    const [files, sqlite] = await alternativesShown();
    expect(within(files!).getByText("Files")).toBeTruthy();
    expect(within(files!).getByText("recommended")).toBeTruthy();
    expect(within(sqlite!).queryByText("recommended")).toBeNull();
    expect(screen.queryByText("in force")).toBeNull();
    expect(screen.getByText("whole project")).toBeTruthy();
    expect(screen.getAllByText("claude-code for Luis").length).toBeGreaterThan(0);
    // A file anchor links to its History, at any commit.
    const anchor = within(screen.getByTestId("anchors")).getByRole("link", {
      name: "file github.com/acme/api src/pay.py @c0ffee12",
    });
    expect(anchor.getAttribute("href")).toBe(`/history?team=${TEAM}&kind=file&repo=github.com%2Facme%2Fapi&path=src%2Fpay.py`);
    expect(anchor.getAttribute("title")).toBe("See the history of this file or symbol");
    expect(screen.getByText("No rule.")).toBeTruthy();
    expect(screen.getByText("No gate evaluates this decision.")).toBeTruthy();
    const [proposed] = screen.getAllByTestId("step");
    expect(proposed!.dataset.type).toBe("decision.proposed");
    expect(within(proposed!).getByText("Proposed by claude-code for Luis.")).toBeTruthy();
  });

  it("signs an alternative through a draft and the Sign page, with a way back", async () => {
    const { calls, navigate } = show(PROPOSED);
    await alternativesShown();
    expect(screen.getByRole("button", { name: "Sign: Files (recommended)" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Sign: SQLite" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(signedAt(navigate)).toEqual({ draft: "ffffffff", back: PATH });
    expect(posted(calls)).toEqual([{ type: "decision.signed", data: { proposal: DECISION, choice: "b" } }]);
  });

  it("rejects only after confirming", async () => {
    const confirm = vi.fn<(message?: string) => boolean>().mockReturnValueOnce(false).mockReturnValueOnce(true);
    window.confirm = confirm; // happy-dom has no dialogs
    const { calls, navigate } = show(PROPOSED);
    await alternativesShown();
    const reject = screen.getByRole("button", { name: "Reject" });
    fireEvent.click(reject);
    expect(confirm).toHaveBeenCalledWith("Reject the decision “Where drafts live”?");
    expect(posted(calls)).toEqual([]);
    fireEvent.click(reject);
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([{ type: "decision.rejected", data: { proposal: DECISION } }]);
  });

  it("marks the alternative in force and supersedes it with a new decision", async () => {
    const { calls, navigate } = show(SIGNED_VIEW);
    const [files] = await alternativesShown();
    expect(screen.getByTestId("state").textContent).toBe("Signed");
    expect(within(files!).getByText("in force")).toBeTruthy();
    expect(screen.queryByTestId("chain-decision")).toBeNull(); // a chain of one
    const [signed] = screen.getAllByTestId("step").slice(1);
    expect(signed!.dataset.type).toBe("decision.signed");
    expect(within(signed!).getByText("Signed by Luis.")).toBeTruthy();
    expect(within(signed!).getByText("Files")).toBeTruthy();
    // The new decision starts as this one: its subject, alternatives and recommendation.
    const form = within(screen.getByTestId("supersede-new"));
    const subject = form.getByLabelText("Subject") as HTMLInputElement;
    const lines = form.getByLabelText("Alternatives, one per line") as HTMLTextAreaElement;
    const recommended = form.getByLabelText("Recommended") as HTMLSelectElement;
    expect([subject.value, lines.value, recommended.value]).toEqual(["Where drafts live", "Files\nSQLite\nPostgres", "0"]);
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Propose and supersede"]);
    fireEvent.change(subject, { target: { value: "Where drafts live, with several nodes" } });
    fireEvent.change(lines, { target: { value: "Files\n\nSQLite\n" } });
    fireEvent.change(recommended, { target: { value: "1" } });
    fireEvent.click(form.getByRole("button", { name: "Propose and supersede" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    // Two drafts: the proposal, then the supersession that names it; the Sign page leads to it.
    expect(posted(calls)).toEqual([
      {
        type: "decision.proposed",
        data: {
          subject: "Where drafts live, with several nodes",
          alternatives: ["Files", "SQLite"],
          recommended: 1,
          scope: "team",
          anchors: [FILE],
        },
      },
      { type: "decision.superseded", data: { original: DECISION, by: id("f") } },
    ]);
    expect(signedAt(navigate)).toEqual({ draft: "ffffffff", back: pathOf(id("f")) });
  });

  it("supersedes it with a decision already proposed", async () => {
    const proposed = {
      id: NEWER,
      subject: "Where drafts live, hosted",
      state: "proposed",
      proposed_by: { kind: "agent", person: "p_ana", tool: "codex" },
      ms: MS,
    };
    const { calls, navigate } = show({ ...SIGNED_VIEW, replacements: [proposed] });
    await alternativesShown();
    const existing = within(screen.getByTestId("supersede-existing"));
    fireEvent.click(existing.getByRole("button", { name: "Supersede with: Where drafts live, hosted" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([{ type: "decision.superseded", data: { original: DECISION, by: NEWER } }]);
    expect(signedAt(navigate)).toEqual({ draft: "ffffffff", back: pathOf(NEWER) });
  });

  it("shows the chain of decisions, each linked, with the one in force marked", async () => {
    show(CHAIN_VIEW);
    const alternatives = await alternativesShown();
    expect(screen.getByTestId("state").textContent).toBe("Superseded");
    // Its own choice is kept, no longer in force.
    expect(alternatives.map((a) => within(a).queryByText("chosen") !== null)).toEqual([false, true, false]);
    expect(within(alternatives[1]!).queryByText("in force")).toBeNull();
    const chain = screen.getAllByTestId("chain-decision");
    expect(chain.map((d) => [d.dataset.state, d.dataset.current ?? null])).toEqual([
      ["superseded", null],
      ["superseded", "true"],
      ["signed", null],
    ]);
    expect(chain.map((d) => within(d).queryByText("in force") !== null)).toEqual([false, false, true]);
    expect(within(chain[0]!).getByRole("link", { name: "Where drafts live, one node" }).getAttribute("href")).toBe(
      pathOf(OLDER),
    );
    expect(within(chain[1]!).queryByRole("link")).toBeNull();
    expect(within(chain[1]!).getByText(/this decision/)).toBeTruthy();
    expect(within(chain[2]!).getByRole("link", { name: "Where drafts live, hosted" }).getAttribute("href")).toBe(
      pathOf(NEWER),
    );
    expect(within(chain[2]!).getByText("Postgres")).toBeTruthy();
    const note = screen.getByTestId("superseded");
    expect(note.textContent).toContain("Superseded: the decision in its place is");
    expect(within(note).getByRole("link").getAttribute("href")).toBe(pathOf(NEWER));
    // The supersession step names the new decision and links the steps it follows.
    const [signed, superseding] = screen.getAllByTestId("step").slice(1);
    expect(superseding!.dataset.type).toBe("decision.superseded");
    expect(within(superseding!).getByText("Superseded by Ana.")).toBeTruthy();
    const by = within(superseding!).getByTestId("by");
    expect(within(by).getByRole("link", { name: "Where drafts live, hosted" }).getAttribute("href")).toBe(
      pathOf(NEWER),
    );
    const href = (scope: HTMLElement, testId: string) =>
      within(scope)
        .queryAllByTestId(testId)
        .flatMap((group) => within(group).getAllByRole("link").map((a) => a.getAttribute("href")));
    expect(href(signed!, "superseded-by")).toEqual(["#step-bbbbbbbb"]);
    expect(href(superseding!, "supersedes")).toEqual(["#step-aaaaaaaa"]);
    // The steps it links read by their titles, not their ids.
    expect(within(within(signed!).getByTestId("superseded-by")).getByRole("link").textContent).toBe("Superseded");
    expect(within(within(superseding!).getByTestId("supersedes")).getByRole("link").textContent).toBe("Signed");
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.queryByText("Only deciders of this decision's scope can act on it.")).toBeNull();
  });

  it("says a decision stays in force until its replacement is signed, and what a proposal replaces", async () => {
    const replacement = link(NEWER, "Where drafts live, hosted", "proposed", { replaces: [DECISION] });
    show({
      ...SIGNED_VIEW,
      decision: { ...SIGNED_VIEW.decision, pending_by: NEWER },
      chain: [link(DECISION, "Where drafts live", "signed", { choice: "a", pending_by: NEWER }), replacement],
    });
    await alternativesShown();
    const pending = screen.getByTestId("pending");
    expect(pending.textContent).toContain("In force until the decision that replaces it is signed:");
    expect(within(pending).getByRole("link", { name: "Where drafts live, hosted" })).toBeTruthy();
    const chain = screen.getAllByTestId("chain-decision");
    expect(chain.map((d) => within(d).queryByText("in force") !== null)).toEqual([true, false]);
    expect(within(chain[1]!).getByText("Proposed")).toBeTruthy();
    cleanup();
    show(decision({ replaces: [OLDER] }, { chain: [link(OLDER, "Where drafts live, one node", "signed"), PROPOSED.chain[0]!] }));
    await alternativesShown();
    const replaces = screen.getByTestId("replaces");
    expect(replaces.textContent).toContain("Once signed, this decision replaces:");
    expect(within(replaces).getByRole("link").getAttribute("href")).toBe(pathOf(OLDER));
    expect(screen.getByRole("button", { name: "Sign: Files (recommended)" })).toBeTruthy();
  });

  it("points to the waiting draft instead of offering actions", async () => {
    const waiting = { ...SIGNED_VIEW, drafts: [{ id: id("f"), short: "ffffffff", type: "decision.superseded" }] };
    show(waiting);
    await alternativesShown();
    expect(screen.getByText("Draft ffffffff waits for your signature.")).toBeTruthy();
    const link = screen.getByRole("link", { name: "Sign it" }).getAttribute("href") ?? "";
    const params = new URL(link, "http://localhost").searchParams;
    expect([params.get("draft"), params.get("back")]).toEqual(["ffffffff", PATH]);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("offers nothing to a person who is not a decider of its scope", async () => {
    show({ ...PROPOSED, actions: [] });
    await alternativesShown();
    expect(screen.getByText("Only deciders of this decision's scope can act on it.")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("resolves a conflicted decision with a supersession by a new decision", async () => {
    const { calls, navigate } = show(
      decision(
        { state: "conflicted", history: [SIGNED, FIRST] },
        { actions: ["decision.superseded"], resolution: "decision.superseded" },
      ),
    );
    await alternativesShown();
    expect(screen.getByTestId("state").textContent).toBe("Conflicted");
    expect(screen.getByTestId("conflicted").textContent).toContain("signed concurrently");
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Propose and supersede"]);
    fireEvent.click(screen.getByRole("button", { name: "Propose and supersede" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls).map((c) => (c as { type: string }).type)).toEqual(["decision.proposed", "decision.superseded"]);
  });

  it("says who can resolve a conflicted decision, and when nothing can", async () => {
    show(decision({ state: "conflicted", history: [SIGNED, FIRST] }, { actions: [], resolution: "decision.superseded" }));
    await alternativesShown();
    expect(screen.getByTestId("conflicted").textContent).toContain("signed concurrently");
    expect(screen.getByText("Only deciders of this decision's scope can act on it.")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    cleanup();
    show(decision({ state: "conflicted", history: [SIGNED, FIRST] }, { actions: [], resolution: null }));
    await alternativesShown();
    expect(screen.getByTestId("conflicted").textContent).toContain("rejections only");
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("says that a rejected decision stays closed", async () => {
    show(decision({ state: "rejected", history: [SIGNED] }, { actions: [] }));
    await alternativesShown();
    expect(screen.getByTestId("state").textContent).toBe("Rejected");
    expect(screen.queryByText("Only deciders of this decision's scope can act on it.")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows the rule and the results of the gates that evaluate it", async () => {
    const rule = { kind: "must_not_depend", from: "src/payments/**", to: "src/inventory/**" };
    const gates = {
      [GATE]: {
        point: "merge",
        strict: true,
        rules: [DECISION],
        results: { "pr:github.com/acme/api#7": { result: "failed", evaluation: EVALUATION } },
        evaluations: [],
        disputes: [],
      },
    };
    show({ ...SIGNED_VIEW, rule, gates, scope_title: "Phase 4", decision: { ...SIGNED_VIEW.decision, scope: id("1") } });
    await alternativesShown();
    // The rule says what it does; its code waits in Technical details.
    expect(screen.getByText("Signing it puts a rule in force, which gates check on every change.")).toBeTruthy();
    expect(within(screen.getByTestId("rule")).getByTestId("technical").textContent).toContain(
      "must_not_depend from=src/payments/** to=src/inventory/**",
    );
    expect(screen.getByText("Phase 4")).toBeTruthy();
    const [gate] = screen.getAllByTestId("gate");
    expect(within(gate!).getByText("merge gate · strict")).toBeTruthy();
    expect(within(gate!).getByTestId("gate-result").textContent).toBe("github.com/acme/api#7: failed");
  });

  it("links the tasks of its initiative and the tasks its gates evaluated to their views", async () => {
    const task = id("2");
    const gates = {
      [GATE]: {
        point: "close",
        strict: false,
        rules: [DECISION],
        results: { [task]: { result: "passed", evaluation: EVALUATION } },
        evaluations: [],
        disputes: [],
      },
    };
    show({ ...SIGNED_VIEW, gates, tasks: [{ id: task, title: "Task view", state: "in_review" }] });
    await alternativesShown();
    const taskHref = `/t/${TEAM}/tasks/sha256%3A${"2".repeat(64)}`;
    const listed = within(screen.getByTestId("tasks"));
    expect(screen.getByRole("heading", { name: "Tasks in its scope" })).toBeTruthy();
    expect(listed.getByRole("link", { name: "Task view" }).getAttribute("href")).toBe(taskHref);
    expect(listed.getByText("In review")).toBeTruthy();
    const [gate] = screen.getAllByTestId("gate");
    expect(within(gate!).getByRole("link", { name: "a task" }).getAttribute("href")).toBe(taskHref);
    cleanup();
    show(SIGNED_VIEW);
    await alternativesShown();
    expect(screen.queryByTestId("tasks")).toBeNull();
  });

  it("shows the base a merge gate's evaluation compared the head with", async () => {
    const pr = "pr:github.com/acme/api#7";
    show({
      ...SIGNED_VIEW,
      gates: {
        [GATE]: {
          point: "merge",
          strict: false,
          rules: [DECISION],
          results: { [pr]: { result: "failed", evaluation: EVALUATION } },
          evaluations: [{ ...EVALUATED(pr), base: "ba5e000011112222" }],
          disputes: [],
        },
      },
    });
    await alternativesShown();
    const row = within(screen.getByTestId("evaluation"));
    expect(visibleText(screen.getByTestId("evaluation"))).not.toContain("ba5e0000");
    expect(within(row.getByTestId("technical")).getByText("ba5e000011112222")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Latest evaluations that enforced this rule" })).toBeTruthy();
  });

  it("shows the rule's version in force and the latest evaluations with violations linked to file and line", async () => {
    const task = id("2");
    const rule = { kind: "must_not_depend", from: "src/payments/**", to: "src/inventory/**" };
    show({
      ...SIGNED_VIEW,
      rule,
      rule_version: { version: DECISION, rule, origin: "decision.proposed", scope: "team", in_force: true },
      gates: {
        [GATE]: {
          point: "close",
          strict: true,
          rules: [DECISION],
          evaluators: ["k_ci"],
          results: { [task]: { result: "failed", evaluation: EVALUATION } },
          evaluations: [EVALUATED(task)],
          disputes: [],
        },
      },
      keys: { k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false } },
      targets: { [task]: "Pay without stock" },
    });
    await alternativesShown();
    const shown = within(screen.getByTestId("rule"));
    expect(within(shown.getByTestId("technical")).getByText(DECISION)).toBeTruthy(); // its version
    expect(shown.getByTestId("rule-in-force").textContent).toBe("in force");
    const gate = within(screen.getByTestId("gate"));
    expect(gate.getByText("close gate · strict")).toBeTruthy();
    expect(gate.getByTestId("evaluators").textContent).toBe("Trusted evaluators: the key of n_ci (Luis).");
    expect(gate.getByTestId("gate-result").textContent).toBe("Pay without stock: failed");
    const [evaluation] = gate.getAllByTestId("evaluation");
    const row = within(evaluation!);
    expect(row.getByRole("link", { name: "Pay without stock" }).getAttribute("href")).toBe(`/t/${TEAM}/tasks/${encodeURIComponent(task)}`);
    expect(within(row.getByTestId("technical")).getByText("c0ffee1234")).toBeTruthy();
    expect(within(row.getByTestId("technical")).queryByText("Base commit")).toBeNull(); // a close gate has no base
    expect(row.getByText("Signed by the key of n_ci (Luis)")).toBeTruthy();
    expect(row.getByText("trusted evaluator")).toBeTruthy();
    const violation = within(row.getByTestId("violation"));
    expect(violation.getByText("must_not_depend")).toBeTruthy();
    expect(violation.getByText(/src\/payments\/pay\.py references src\/inventory\/stock\.py \(2 references\)/)).toBeTruthy();
    const [file, symbol] = violation.getAllByTestId("violation-anchor");
    const link = within(file!).getByRole("link", { name: "src/payments/pay.py:12 @c0ffee12" });
    expect(link.getAttribute("href")).toBe("https://github.com/acme/api/blob/c0ffee1234/src/payments/pay.py#L12");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(within(symbol!).queryByRole("link")).toBeNull();
    expect(symbol!.textContent).toBe("symbol github.com/acme/api inventory/stock(). @c0ffee12");
    expect(row.getByText("And 1 violations of other rules of this gate.")).toBeTruthy();
  });

  it("says when the rule is not in force and when an evaluation did not count", async () => {
    const rule = { kind: "layers", layers: ["web/**", "node/**", "core/**"] };
    const forged = { ...EVALUATED("pr:github.com/acme/api#7"), key: "k_dev", trusted: false, invalid: "untrusted_evaluator", violations: [], other_violations: 0 };
    show({
      ...PROPOSED,
      rule,
      rule_version: { version: DECISION, rule, in_force: false },
      gates: {
        [GATE]: { point: "merge", strict: true, rules: [DECISION], evaluators: [], results: {}, evaluations: [forged], disputes: [] },
      },
    });
    await alternativesShown();
    expect(screen.getByText('layers layers=["web/**","node/**","core/**"]')).toBeTruthy();
    expect(screen.getByTestId("rule-not-in-force").textContent).toBe("Not in force: the decision is proposed.");
    expect(screen.getByTestId("evaluators").textContent).toBe("No trusted evaluator: its disputes stay open.");
    const row = within(screen.getByTestId("evaluation"));
    expect(row.getByText("github.com/acme/api#7")).toBeTruthy();
    expect(row.getByText("not a trusted evaluator")).toBeTruthy();
    expect(row.getByText("Not counted: untrusted_evaluator.")).toBeTruthy();
    expect(screen.getByTestId("evaluation").className).toContain("invalid");
  });

  it("shows a dispute with both evaluations and what closes it", async () => {
    const task = id("2");
    const passed = { ...EVALUATED(task), id: id("5"), result: "passed", violations: [], other_violations: 0 };
    const failed = EVALUATED(task);
    const dispute = { gate: GATE, target: task, events: [passed, failed], signals: [{ id: id("6"), state: "raised" }] };
    const gate = { point: "close", strict: false, rules: [DECISION], results: { [task]: { result: "disputed", evaluation: EVALUATION } }, evaluations: [failed, passed] };
    const keys = { k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false } };
    show({ ...SIGNED_VIEW, gates: { [GATE]: { ...gate, evaluators: ["k_ci"], disputes: [dispute] } }, keys, targets: { [task]: "Pay" } });
    await alternativesShown();
    let shown = within(screen.getByTestId("dispute"));
    expect(shown.getByText("Evaluations of the same inputs disagree on")).toBeTruthy();
    expect(shown.getAllByTestId("evaluation").map((e) => e.dataset.result)).toEqual(["passed", "failed"]);
    expect(shown.getByTestId("dispute-closing").textContent).toBe(
      "Open. A later evaluation of this gate and target, signed after these by one of its trusted evaluators (the key of n_ci (Luis)), closes it.",
    );
    expect(shown.getByTestId("dispute-signal").textContent).toBe("A signal was raised to the deciders.");
    expect(within(screen.getByTestId("gate-result")).getByText(/disputed/)).toBeTruthy();
    cleanup();
    show({ ...SIGNED_VIEW, gates: { [GATE]: { ...gate, disputes: [dispute] } }, keys, targets: {} });
    await alternativesShown();
    expect(screen.getByTestId("dispute-closing").textContent).toBe(
      "Open. This gate lists no trusted evaluator, so no evaluation closes it.",
    );
    cleanup();
    const closing = { ...failed, id: id("8"), commit: "c3" };
    show({ ...SIGNED_VIEW, gates: { [GATE]: { ...gate, evaluators: ["k_ci"], disputes: [{ ...dispute, resolved_by: closing }] } }, keys, targets: {} });
    await alternativesShown();
    shown = within(screen.getByTestId("dispute"));
    expect(screen.getByTestId("dispute").dataset.resolved).toBe("true");
    expect(shown.getByTestId("dispute-closing").textContent).toBe(
      "Closed by a later evaluation, signed by the trusted evaluator the key of n_ci (Luis).",
    );
  });

  it("translates rules, evaluations and disputes", async () => {
    const task = id("2");
    const dispute = { gate: GATE, target: task, events: [EVALUATED(task)], signals: [] };
    show(
      {
        ...SIGNED_VIEW,
        rule: { kind: "layers" },
        rule_version: { version: DECISION, in_force: true },
        gates: {
          [GATE]: { point: "close", strict: true, rules: [DECISION], evaluators: ["k_ci"], results: {}, evaluations: [EVALUATED(task)], disputes: [dispute] },
        },
        keys: {},
        targets: {},
      },
      "es",
    );
    await alternativesShown();
    expect(screen.getByText("Firmarla pone en vigor una regla, que los controles revisan en cada cambio.")).toBeTruthy();
    expect(screen.getByTestId("evaluators").textContent).toBe("Evaluadores de confianza: una clave sin nombre.");
    expect(screen.getAllByText("evaluador de confianza").length).toBe(2);
    expect(screen.getByRole("heading", { name: "Últimas evaluaciones que aplicaron esta regla" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Disputas" })).toBeTruthy();
    expect(screen.getAllByText(/referencia a src\/inventory\/stock\.py/).length).toBe(2);
    expect(screen.getAllByText("fallido").length).toBeGreaterThan(0);
  });

  it("translates states, steps and actions", async () => {
    show(SIGNED_VIEW, "es");
    await alternativesShown();
    expect(screen.getByTestId("state").textContent).toBe("Firmada");
    expect(screen.getByRole("button", { name: "Proponer y reemplazar" })).toBeTruthy();
    expect(screen.getByLabelText("Alternativas, una por línea")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Alternativas" })).toBeTruthy();
    cleanup();
    show(decision({ alternatives: RULED }), "es");
    const ruled = await alternativesShown();
    expect(within(ruled[0]!).getByText("Firmarla pone una regla en vigor.")).toBeTruthy();
    expect(within(ruled[1]!).getByText("Sin regla")).toBeTruthy();
    expect(screen.getByTestId("rules-on-alternatives").textContent).toContain("la regla en vigor es la de la alternativa firmada");
    cleanup();
    show(CHAIN_VIEW, "pt-BR");
    await alternativesShown();
    expect(screen.getByTestId("state").textContent).toBe("Substituída");
    expect(screen.getByRole("heading", { name: "Cadeia de decisões" })).toBeTruthy();
    expect(screen.getAllByText("Substituída por").length).toBe(2); // the step's links and its new decision
    expect(screen.getByText("em vigor")).toBeTruthy();
  });

  it("shows the rule each alternative carries, and the signed alternative's as the rule in force", async () => {
    const version = { version: DECISION, origin: "decision.proposed", scope: "team" };
    show(decision({ alternatives: RULED }, { rule_version: { ...version, in_force: false } }));
    let shown = await alternativesShown();
    // Each says it brings a rule; the rule's code waits in Technical details.
    const ruleOf = (a: HTMLElement) => within(a).queryByTestId("alternative-rule");
    expect(shown.map((a) => ruleOf(a)?.querySelector(".muted")?.textContent ?? null)).toEqual([
      "Signing it puts a rule in force.",
      null,
      "Signing it puts a rule in force.",
    ]);
    expect(shown.map((a) => ruleOf(a)?.querySelector("[data-testid=technical] code")?.textContent ?? null)).toEqual([
      "must_not_depend from=src/drafts/** to=src/db/**",
      null,
      'layers layers=["web/**","server/**"]',
    ]);
    expect(within(shown[1]!).getByTestId("alternative-no-rule").textContent).toBe("No rule");
    let rule = within(screen.getByTestId("rule"));
    expect(rule.getByTestId("rules-on-alternatives").textContent).toBe(
      "Its rules are on its alternatives: the rule in force is the signed alternative's.",
    );
    expect(screen.getByTestId("rule").textContent).not.toContain("must_not_depend"); // nothing chosen yet
    expect(rule.getByTestId("rule-not-in-force").textContent).toBe("Not in force: the decision is proposed.");
    // Signing stays one button per alternative.
    expect(screen.getByRole("button", { name: "Sign: Files (recommended)" })).toBeTruthy();
    cleanup();
    show(decision({ alternatives: RULED, state: "signed", choice: "c" }, { rule_version: { ...version, rule: POSTGRES_RULE, in_force: true } }));
    shown = await alternativesShown();
    expect(within(shown[2]!).getByText("in force")).toBeTruthy();
    rule = within(screen.getByTestId("rule"));
    expect(rule.getByText('layers layers=["web/**","server/**"]')).toBeTruthy();
    expect(rule.getByTestId("rule-in-force").textContent).toBe("in force");
    cleanup();
    show(decision({ alternatives: RULED, state: "signed", choice: "b" }, { rule_version: { ...version, in_force: false } }));
    await alternativesShown();
    rule = within(screen.getByTestId("rule"));
    expect(screen.getByTestId("rule").textContent).not.toMatch(/must_not_depend|layers/);
    expect(rule.getByTestId("rule-not-in-force").textContent).toBe("Not in force: the chosen alternative carries no rule.");
  });

  it("shows no note on alternatives of a decision with one rule, and says when its rule was retired", async () => {
    const rule = { kind: "requires_evidence", evidence_kind: "ci", result: "success" };
    show({ ...SIGNED_VIEW, rule, rule_version: { version: DECISION, rule, in_force: false, retired_by: id("3") } });
    const shown = await alternativesShown();
    expect(shown.every((a) => within(a).queryByTestId("alternative-no-rule") === null)).toBe(true);
    const r = within(screen.getByTestId("rule"));
    expect(r.queryByTestId("rules-on-alternatives")).toBeNull();
    expect(r.getByText("requires_evidence evidence_kind=ci result=success")).toBeTruthy();
    expect(r.getByTestId("rule-retired").textContent).toBe("retired");
    expect(r.queryByTestId("rule-not-in-force")).toBeNull();
  });

  it("carries the decision's own rule into the decision that supersedes it", async () => {
    const rule = { kind: "must_not_depend", from: "src/payments/**", to: "src/inventory/**" };
    const { calls, navigate } = show({ ...SIGNED_VIEW, rule, rule_version: { version: DECISION, rule, in_force: true } });
    await alternativesShown();
    const form = within(screen.getByTestId("supersede-new"));
    expect(form.getByTestId("carried-rules").textContent).toBe(
      "The new decision carries this one's rule: must_not_depend from=src/payments/** to=src/inventory/**.",
    );
    fireEvent.click(form.getByRole("button", { name: "Propose and supersede" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)[0]).toEqual({
      type: "decision.proposed",
      data: {
        subject: "Where drafts live",
        alternatives: ["Files", "SQLite", "Postgres"],
        recommended: 0,
        scope: "team",
        anchors: [FILE],
        rule,
      },
    });
  });

  it("carries the rules on alternatives by title into the decision that supersedes it", async () => {
    const { calls, navigate } = show(
      decision(
        { alternatives: RULED, state: "signed", choice: "a" },
        { actions: ["decision.superseded"], rule_version: { version: DECISION, rule: FILES_RULE, in_force: true } },
      ),
    );
    await alternativesShown();
    const form = within(screen.getByTestId("supersede-new"));
    expect(form.getByTestId("carried-rules").textContent).toBe(
      "Rules carry over by title: a line that keeps an alternative's title keeps its rule.",
    );
    const lines = form.getByLabelText("Alternatives, one per line") as HTMLTextAreaElement;
    expect(lines.value).toBe("Files\nSQLite\nPostgres");
    fireEvent.change(lines, { target: { value: " Postgres \nSQLite\nFiles, sharded\nFiles" } });
    fireEvent.click(form.getByRole("button", { name: "Propose and supersede" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)[0]).toEqual({
      type: "decision.proposed",
      data: {
        subject: "Where drafts live",
        alternatives: [
          { title: "Postgres", rule: POSTGRES_RULE },
          "SQLite",
          "Files, sharded",
          { title: "Files", rule: FILES_RULE },
        ],
        recommended: 0,
        scope: "team",
        anchors: [FILE],
      },
    });
  });

  it("shows the node's answer when the decision cannot be read", async () => {
    show(Response.json({ detail: `no decision ${DECISION}` }, { status: 404 }));
    const message = await screen.findByTestId("message");
    expect(message.textContent).toContain(`no decision ${DECISION}`);
    expect(screen.queryByTestId("alternative")).toBeNull();
  });
});

// Phase 6, T5b (decision 0121): the rationale, and implementation as its task moves.
const RETRIES = id("5");
const AGENT = { kind: "agent", person: "p_luis", tool: "claude-code" };

// One task implements the signed decision; the node serves the view as the task moves.
function implemented(task: string, implementation: string): DecisionView {
  return decision(
    { state: "signed", choice: "a", history: [SIGNED], implemented_by: [RETRIES], implementation },
    {
      steps: [step({ id: SIGNED, type: "decision.signed", choice: "a" })],
      rationale: { state: "available", text: "Files need **no** server.\n\n- one per node", by: AGENT },
      implemented_by: [{ id: RETRIES, title: "Retries", state: task }],
      actions: ["decision.superseded"],
    },
  );
}

describe("decision view: rationale and implementation", () => {
  it("shows implementation pending, in progress and done as the task moves", async () => {
    const moves: [string, string, string, string][] = [
      ["open", "pending", "Pending", "Open"],
      ["in_progress", "in_progress", "In progress", "In progress"],
      ["in_review", "in_progress", "In progress", "In review"],
      ["done", "done", "Done", "Done"],
    ];
    for (const [task, state, title, taskTitle] of moves) {
      show(implemented(task, state));
      await alternativesShown();
      const section = within(screen.getByTestId("implementation-section"));
      const shown = section.getByTestId("implementation");
      expect([shown.dataset.state, shown.textContent]).toEqual([state, title]);
      const [row] = within(section.getByTestId("implemented-by")).getAllByRole("listitem");
      expect(within(row!).getByRole("link", { name: "Retries" }).getAttribute("href")).toBe(
        `/t/${TEAM}/tasks/${encodeURIComponent(RETRIES)}`,
      );
      expect(within(row!).getByText(taskTitle)).toBeTruthy();
      cleanup();
    }
  });

  it("shows the rationale rendered from Markdown, marked when an agent wrote it", async () => {
    show(implemented("open", "pending"));
    await alternativesShown();
    const rationale = screen.getByTestId("rationale");
    expect(within(rationale).getByText("no").tagName).toBe("STRONG");
    expect(within(rationale).getByText("one per node").closest("li")).toBeTruthy();
    expect(within(rationale).getByTestId("untrusted")).toBeTruthy();
    expect(within(rationale).getByText("Written by claude-code for Luis")).toBeTruthy();
  });

  it("says when there is no rationale, no implementing task, or no access", async () => {
    show(PROPOSED);
    await alternativesShown();
    expect(screen.getByTestId("rationale").textContent).toBe("No rationale was given.");
    const section = within(screen.getByTestId("implementation-section"));
    expect(section.queryByTestId("implementation")).toBeNull(); // no task implements it: core sets none
    expect(section.getByText("No task implements it yet.")).toBeTruthy();
    cleanup();
    show({ ...PROPOSED, rationale: { state: "unavailable", reason: "no_access", by: AGENT } });
    await alternativesShown();
    expect(screen.getByTestId("rationale").textContent).toContain(
      "Open the link that the agatha command printed to read this text.",
    );
  });

  it("translates the rationale and implementation", async () => {
    show(implemented("in_progress", "in_progress"), "es");
    await alternativesShown();
    expect(screen.getByRole("heading", { level: 2, name: "Fundamento" })).toBeTruthy();
    expect(screen.getByTestId("implementation").textContent).toBe("En curso");
    expect(screen.getByText("Tareas que la implementan")).toBeTruthy();
    cleanup();
    show(implemented("done", "done"), "pt-BR");
    await alternativesShown();
    expect(screen.getByTestId("implementation").textContent).toBe("Concluída");
  });
});

// P15.22: people and agents by name; ids, keys and rule codes only in Technical details.
describe("decision view: technical details", () => {
  it("shows no raw id, person id, sha256, key id or rule code outside Technical details", async () => {
    const task = id("2");
    const rule = { kind: "must_not_depend", from: "src/payments/**", to: "src/inventory/**" };
    const failed = { ...EVALUATED(task), base: "ba5e000011112222" };
    const dispute = { gate: GATE, target: task, events: [failed], signals: [{ id: id("6"), state: "raised" }] };
    show({
      ...CHAIN_VIEW,
      rule,
      rule_version: { version: DECISION, rule, origin: "decision.proposed", scope: "team", in_force: false },
      scope_title: "Phase 4",
      decision: { ...CHAIN_VIEW.decision, scope: id("1") },
      gates: {
        [GATE]: {
          point: "close",
          strict: true,
          rules: [DECISION],
          evaluators: ["k_ci"],
          results: { [task]: { result: "disputed", evaluation: EVALUATION } },
          evaluations: [failed],
          disputes: [dispute],
        },
      },
      keys: { k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false } },
      targets: {},
    });
    await alternativesShown();
    const outside = visibleText(document.body)
      // Anchors and violations name the commit of the file they point to.
      .replaceAll("@c0ffee12", "");
    const shortIds = [DECISION, SIGNED, FIRST, OLDER, NEWER, GATE, EVALUATION, id("1"), id("2"), id("6")].map((i) => i.slice(7, 15));
    for (const hidden of [/p_[a-z]/, /sha256/, /\bk_ci\b/, /c0ffee/, /ba5e0000/, /must_not_depend from=/, ...shortIds]) {
      expect(outside).not.toMatch(hidden);
    }
    expect(screen.getByRole("heading", { name: "What happened" })).toBeTruthy();
    const folds = screen.getAllByTestId("technical") as HTMLDetailsElement[];
    expect(folds.every((fold) => !fold.open)).toBe(true);
    const inside = folds.map((fold) => fold.textContent).join(" ");
    for (const shown of [DECISION, SIGNED, FIRST, NEWER, GATE, EVALUATION, id("1"), id("6"), "k_ci", "p_ana", "ba5e000011112222"]) {
      expect(inside).toContain(shown);
    }
    expect(inside).toContain("must_not_depend from=src/payments/** to=src/inventory/**");
  });
});
