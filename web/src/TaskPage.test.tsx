// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type DraftSummary, type TaskView, type TimelineEntry } from "./api";
import { translator } from "./i18n";
import { TaskPage } from "./TaskPage";
import { PEOPLE, membersView, visibleText } from "./testing/technical";

const TEAM = "tm_acme";
const id = (c: string) => `sha256:${c.repeat(64)}`;
const TASK = id("a");
const OTHER = id("b");
const INITIATIVE = id("1");
const SESSION = id("5");
const ENDED = id("6");
const CI = id("c");
const GATE = id("9");
const EVALUATION = id("e");
const DECISION = id("d");
const REFUSED = id("7");
const MS = 1792569600000;
const LUIS = { kind: "person", person: "p_luis" };
const AGENT = { kind: "agent", person: "p_luis", tool: "claude-code" };
const API_REPO = "github.com/acme/api";
const WEB_REPO = "github.com/acme/web";
const COMMIT = { kind: "commit", repo: API_REPO, sha: "c0ffee1234" };
const PATH = `/t/${TEAM}/tasks/${encodeURIComponent(TASK)}`;

function entry(fields: Partial<TimelineEntry> & Pick<TimelineEntry, "id" | "type">): TimelineEntry {
  return { actor: LUIS, ms: MS, data: {}, ...fields };
}

const OPEN: TaskView = {
  id: TASK,
  task: { initiative: INITIATIVE, title: "Task view", state: "open", sessions: [], evidence: [], prs: [] },
  initiative_title: "Phase 4",
  brief: { state: "none" },
  implements: [],
  open_questions: [],
  depends_on: [],
  blocks: [],
  basis: [{ code: "no_session" }],
  timeline: [entry({ id: TASK, type: "task.created", data: { initiative: INITIATIVE, title: "Task view" } })],
  sessions: {},
  evidence: {},
  gate_results: {},
  gates: {},
  evaluations: {},
  disputes: [],
  keys: {},
  decisions: [
    {
      id: DECISION,
      subject: "Where drafts live",
      scope: "team",
      state: "signed",
      alternatives: [
        { id: "a", title: "Files" },
        { id: "b", title: "SQLite" },
      ],
      recommended: "a",
      choice: "b",
      proposed_by: AGENT,
      history: [],
      supersedes: {},
      replaces: [],
    },
  ],
  tasks: {},
  anchors: [],
  person: "p_luis",
  actions: ["task.cancelled"],
  drafts: [],
};

const REVIEW: TaskView = {
  ...OPEN,
  task: {
    ...OPEN.task,
    state: "in_review",
    sessions: [SESSION, ENDED],
    evidence: [CI],
    prs: [
      { repo: API_REPO, number: 7, state: "merged", merge_commit: "m1abcdef99" },
      { repo: API_REPO, number: 9, state: "open" },
      { repo: WEB_REPO, number: 3, state: "open" },
    ],
  },
  basis: [
    { code: "pr_merged", repo: API_REPO, number: 7 },
    { code: "pr_open", repo: API_REPO, number: 9 },
    { code: "pr_open", repo: WEB_REPO, number: 3 },
    { code: "close_gate", gate: GATE, result: null },
  ],
  timeline: [
    OPEN.timeline[0]!,
    entry({ id: SESSION, type: "session.started", actor: AGENT, data: { task: TASK, trace_level: 2 } }),
    entry({
      id: id("8"),
      type: "attempt.recorded",
      actor: AGENT,
      data: { session: SESSION, result: "discarded", anchors: [], note: "too slow" },
    }),
    entry({
      id: id("2"),
      type: "delivery.observed",
      actor: { kind: "system", person: "p_luis", source: "git" },
      data: { kind: "commit", repo: API_REPO, ref: "c0ffee1234", anchors: [COMMIT], session: SESSION },
    }),
    entry({
      id: id("3"),
      type: "delivery.observed",
      actor: { kind: "system", person: "p_luis", source: "github" },
      data: { kind: "pr_merged", repo: API_REPO, ref: 7, anchors: [], merge_commit: "m1abcdef99" },
    }),
    entry({
      id: CI,
      type: "evidence.recorded",
      actor: { kind: "system", person: "p_luis", source: "github" },
      data: { kind: "ci", result: "success", refs: [COMMIT] },
    }),
    entry({
      id: EVALUATION,
      type: "gate.evaluated",
      actor: { kind: "system", person: "p_luis", source: "agatha" },
      data: { gate: GATE, target: { kind: "pr", repo: API_REPO, number: 9 }, result: "failed" },
    }),
    entry({ id: ENDED, type: "session.started", actor: AGENT, data: { task: TASK, trace_level: 2 } }),
    entry({ id: id("4"), type: "session.ended", actor: AGENT, data: { session: SESSION } }),
    entry({ id: REFUSED, type: "task.cancelled", actor: { kind: "person", person: "p_dora" }, data: { task: TASK }, invalid: "role_missing" }),
  ],
  sessions: {
    [SESSION]: {
      task: TASK,
      actor: AGENT,
      trace_level: 2,
      state: "ended",
      attempts: 1,
      steps: 4,
      ended_by: id("4"),
      content: { hash: "h", key_scope: "ks_1", suppressed: false },
      summary: { state: "available", text: "Built the timeline; dropped wall-clock order." },
    },
    [ENDED]: {
      task: TASK,
      actor: AGENT,
      trace_level: 2,
      state: "started",
      attempts: 0,
      steps: 0,
    },
  },
  evidence: {
    [CI]: { kind: "ci", result: "success", actor: { kind: "system", source: "github" }, ms: MS, refs: [COMMIT] },
  },
  gate_results: {
    [GATE]: {
      "pr:github.com/acme/api#9": { result: "failed", evaluation: EVALUATION },
      [TASK]: { result: "passed", evaluation: id("f") },
    },
  },
  gates: { [GATE]: { point: "merge", strict: false, rules: [] } },
  anchors: [COMMIT],
};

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

// The names of the team's people, from its members view (P15.22).
const MEMBERS = membersView(TEAM, PEOPLE);

function show(view: TaskView | Response, locale: "en" | "es" | "pt-BR" = "en") {
  const calls: Call[] = [];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    if (path === `/api/t/${TEAM}/tasks/${encodeURIComponent(TASK)}` && method === "GET") {
      return view instanceof Response ? view : Response.json(view);
    }
    if (path === `/api/t/${TEAM}/members` && method === "GET") {
      return Response.json(MEMBERS);
    }
    if (path === `/api/t/${TEAM}/drafts` && method === "POST") {
      return Response.json({ draft: draftOf(body.type, body.data) }, { status: 201 });
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  const navigate = vi.fn<(url: string) => void>();
  render(<TaskPage api={api} team={TEAM} id={TASK} locale={locale} t={translator(locale)} navigate={navigate} />);
  return { calls, navigate };
}

function posted(calls: Call[]): unknown[] {
  return calls.filter((c) => c.method === "POST").map((c) => c.body);
}

// The task, once its people are named (every fixture's timeline has Luis).
async function shown(): Promise<HTMLElement> {
  const state = await screen.findByTestId("state");
  await screen.findAllByText(/Luis/);
  return state;
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("task view", () => {
  it("shows the computed state, why it holds, and that nothing here moves it", async () => {
    show(OPEN);
    expect((await shown()).textContent).toBe("Open");
    expect(screen.getByRole("heading", { level: 1, name: "Task view" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Phase 4" })).toBeTruthy();
    const basis = screen.getByTestId("basis");
    expect(within(basis).getByText("No session has started on it.")).toBeTruthy();
    expect(screen.getByText(/Nothing on this page moves it by hand/)).toBeTruthy();
    const [created] = screen.getAllByTestId("entry");
    expect(created!.dataset.type).toBe("task.created");
    expect(within(created!).getByText("Task created by Luis.")).toBeTruthy();
    expect(screen.getByText("No pull request counts for this task.")).toBeTruthy();
    // No evidence, gate or anchor: one line instead of three empty headings.
    expect(within(screen.getByTestId("refs")).getByText("No evidence, gate result or anchor yet.")).toBeTruthy();
    expect(within(screen.getByTestId("refs")).queryAllByRole("heading", { level: 3 })).toEqual([]);
    // The only button: cancelling, which is an event the person signs.
    expect(screen.getAllByRole("button").map((b) => b.textContent)).toEqual(["Cancel task"]);
  });

  it("cancels only after confirming, through a draft and the Sign page, with a way back", async () => {
    const confirm = vi.fn<(message?: string) => boolean>().mockReturnValueOnce(false).mockReturnValueOnce(true);
    window.confirm = confirm; // happy-dom has no dialogs
    const { calls, navigate } = show(OPEN);
    await shown();
    const cancel = screen.getByRole("button", { name: "Cancel task" });
    fireEvent.click(cancel);
    expect(confirm).toHaveBeenCalledWith("Cancel the task “Task view”? It stays cancelled for everyone.");
    expect(posted(calls)).toEqual([]);
    fireEvent.click(cancel);
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    const [url] = navigate.mock.calls[0] as [string];
    const params = new URL(url, "http://localhost").searchParams;
    expect([url.startsWith("/sign?"), params.get("draft"), params.get("back")]).toEqual([true, "ffffffff", PATH]);
    expect(posted(calls)).toEqual([{ type: "task.cancelled", data: { task: TASK } }]);
  });

  it("shows pull requests per repository, one timeline, evidence, gates, decisions and anchors", async () => {
    show(REVIEW);
    expect((await shown()).textContent).toBe("In review");
    const basis = within(screen.getByTestId("basis"));
    expect(basis.getByText("Pull request github.com/acme/api#7 is merged.")).toBeTruthy();
    expect(basis.getByText("Pull request github.com/acme/web#3 is open.")).toBeTruthy();
    expect(basis.getByText("The close gate has not evaluated it yet.")).toBeTruthy();

    const repos = screen.getAllByTestId("repo");
    expect(repos.map((r) => within(r).getByRole("heading").textContent)).toEqual([API_REPO, WEB_REPO]);
    expect(within(repos[0]!).getAllByTestId("pr").map((p) => p.textContent)).toEqual([
      "#7 · merged",
      "#9 · open",
    ]);

    const entries = screen.getAllByTestId("entry");
    expect(entries.map((e) => e.dataset.type)).toEqual([
      "task.created",
      "session.started",
      "attempt.recorded",
      "delivery.observed",
      "delivery.observed",
      "evidence.recorded",
      "gate.evaluated",
      "session.started",
      "session.ended",
      "task.cancelled",
    ]);
    const [, started, attempt, commit, merged, ci, gate, , ended, refused] = entries;
    expect(within(started!).getByText("Trace level 2 · attempts: 1 · steps: 4")).toBeTruthy();
    expect(within(started!).getByText("Session started by claude-code for Luis.")).toBeTruthy();
    expect(within(attempt!).getByText("discarded: too slow")).toBeTruthy();
    expect(within(commit!).getByText("Commit by git for Luis.")).toBeTruthy();
    expect(within(commit!).getByText("github.com/acme/api")).toBeTruthy();
    expect(within(merged!).getByText("Pull request merged by github for Luis.")).toBeTruthy();
    expect(within(merged!).getByText("github.com/acme/api#7")).toBeTruthy();
    expect(within(ci!).getByText("ci: success")).toBeTruthy();
    expect(within(gate!).getByText("merge gate · pr github.com/acme/api #9: failed")).toBeTruthy();
    // The summary the node decrypted for this person, on the session's end.
    expect(within(ended!).getByText("Built the timeline; dropped wall-clock order.")).toBeTruthy();
    expect(refused!.className).toContain("invalid");
    expect(within(refused!).getByText("Task cancelled by Dora.")).toBeTruthy();
    expect(within(refused!).getByText("Not valid: signed by someone without that role. It changed nothing.")).toBeTruthy();

    const evidence = screen.getByTestId("evidence");
    expect(within(evidence).getByText("ci: success")).toBeTruthy();
    expect(within(evidence).getByText("through a commit of its pull request")).toBeTruthy();
    const results = screen.getAllByTestId("gate-result").map((r) => r.querySelector("p")?.textContent);
    expect(results).toEqual(["github.com/acme/api#9: failed", "Task view: passed"]);
    const decision = within(screen.getByTestId("decisions")).getByRole("link", { name: "Where drafts live" });
    expect(decision.getAttribute("href")).toBe(`/t/${TEAM}/decisions/${encodeURIComponent(DECISION)}`);
    expect(within(screen.getByTestId("decisions")).getByText("Signed · SQLite")).toBeTruthy();
    expect(screen.getByText("commit github.com/acme/api @c0ffee12")).toBeTruthy();
  });

  it("links its file and symbol anchors to their History", async () => {
    const file = { kind: "file", repo: API_REPO, path: "web/src/App.tsx", commit: "c0ffee1234", line: 3 };
    const symbol = { kind: "symbol", repo: API_REPO, symbol: "scip-typescript npm web 0.0.0 src/`App.tsx`/App().", commit: "c0" };
    show({ ...OPEN, anchors: [COMMIT, file, symbol] });
    await shown();
    const anchors = screen.getByTestId("anchors");
    expect(within(anchors).getByText("commit github.com/acme/api @c0ffee12").closest("a")).toBeNull();
    const links = within(anchors).getAllByRole("link").map((a) => new URL(a.getAttribute("href") ?? "", "http://localhost"));
    expect(links.map((url) => [url.pathname, Object.fromEntries(url.searchParams)])).toEqual([
      ["/history", { team: TEAM, kind: "file", repo: API_REPO, path: "web/src/App.tsx" }],
      ["/history", { team: TEAM, kind: "symbol", repo: API_REPO, symbol: symbol.symbol }],
    ]);
  });

  it("shows the evaluation behind a gate result, its violations linked to file and line, and a dispute", async () => {
    const line = { kind: "file", repo: API_REPO, path: "core/src/state.py", commit: "c0ffee1234", line: 3 };
    const violation = { rule: DECISION, kind: "must_not_depend", reason: "reference", from: "core/src/state.py", to: "node/src/api.py", references: 1, anchors: [line] };
    const evaluation = {
      id: EVALUATION,
      gate: GATE,
      target: TASK,
      target_key: TASK,
      commit: "c0ffee1234",
      scanner_version: "0.1.0",
      index_hash: "h",
      rule_versions: [DECISION],
      result: "failed",
      violations: [violation],
      actor: { kind: "system", node: "n_ci", source: "agatha-scan" },
      key: "k_ci",
      trusted: true,
      ms: MS,
    };
    const passed = { ...evaluation, id: id("8"), result: "passed", violations: [], key: "k_dev", trusted: false };
    show({
      ...REVIEW,
      timeline: [
        ...OPEN.timeline,
        entry({ id: EVALUATION, type: "gate.evaluated", actor: evaluation.actor, data: { gate: GATE, target: TASK, result: "failed", violations: [violation] } }),
      ],
      gate_results: { [GATE]: { [TASK]: { result: "disputed", evaluation: EVALUATION } } },
      gates: { [GATE]: { point: "close", strict: false, rules: [DECISION], evaluators: ["k_ci"] } },
      evaluations: { [EVALUATION]: evaluation },
      disputes: [{ gate: GATE, target: TASK, events: [passed, evaluation], signals: [] }],
      keys: { k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false }, k_dev: { person: "p_ana", node: "n_ana_mac", active: true, this_node: false } },
    });
    await shown();
    const gate = within(screen.getByTestId("gate"));
    expect(gate.getByTestId("evaluators").textContent).toBe("Trusted evaluators: the key of n_ci (Luis).");
    expect(gate.getByTestId("gate-result").querySelector("p")?.textContent).toBe("Task view: disputed");
    const result = within(gate.getByTestId("gate-result"));
    const href = "https://github.com/acme/api/blob/c0ffee1234/core/src/state.py#L3";
    expect(result.getByRole("link", { name: "core/src/state.py:3 @c0ffee12" }).getAttribute("href")).toBe(href);
    const dispute = within(gate.getByTestId("dispute"));
    expect(dispute.getAllByTestId("evaluation").map((e) => e.dataset.result)).toEqual(["passed", "failed"]);
    expect(dispute.getByText("Signed by the key of n_ana_mac (Ana)")).toBeTruthy();
    expect(dispute.getByText("not a trusted evaluator")).toBeTruthy();
    expect(dispute.getByTestId("dispute-closing").textContent).toContain("trusted evaluators (the key of n_ci (Luis))");
    // The timeline's evaluation shows its violations too.
    const [, evaluated] = screen.getAllByTestId("entry");
    expect(within(evaluated!).getByRole("link", { name: "core/src/state.py:3 @c0ffee12" }).getAttribute("href")).toBe(href);
  });

  it("never shows a summary the node did not return", async () => {
    const sessions = { ...REVIEW.sessions, [SESSION]: { ...REVIEW.sessions[SESSION]!, summary: undefined } };
    show({ ...REVIEW, sessions });
    await shown();
    expect(screen.queryByText("Built the timeline; dropped wall-clock order.")).toBeNull();
    expect(screen.queryByText("Summary")).toBeNull();
    cleanup();
    show({ ...REVIEW, sessions: { ...sessions, [SESSION]: { ...sessions[SESSION]!, summary: { state: "suppressed" } } } });
    await shown();
    expect(screen.getByText("The summary was suppressed.")).toBeTruthy();
    cleanup();
    const unreadable = { state: "unavailable" as const, reason: "no_key" };
    show({ ...REVIEW, sessions: { ...sessions, [SESSION]: { ...sessions[SESSION]!, summary: unreadable } } });
    await shown();
    expect(screen.getByText("This computer cannot read the summary (no_key).")).toBeTruthy();
  });

  it("names the tasks it waits for, linked to their views", async () => {
    show({
      ...OPEN,
      task: { ...OPEN.task, state: "blocked", blocked_by: [OTHER] },
      basis: [{ code: "blocked_by", task: OTHER, state: "in_progress" }],
      tasks: { [OTHER]: { title: "Second", state: "in_progress" } },
    });
    expect((await shown()).textContent).toBe("Blocked");
    const basis = within(screen.getByTestId("basis"));
    expect(basis.getByText("It waits for Second, which is in progress.")).toBeTruthy();
    const link = basis.getByRole("link", { name: "Open Second" });
    expect(link.getAttribute("href")).toBe(`/t/${TEAM}/tasks/${encodeURIComponent(OTHER)}`);
  });

  it("points to the waiting draft instead of offering to cancel", async () => {
    show({ ...OPEN, drafts: [{ id: id("f"), short: "ffffffff", type: "task.cancelled" }] });
    await shown();
    expect(screen.getByText("Draft ffffffff waits for your signature.")).toBeTruthy();
    const link = screen.getByRole("link", { name: "Sign it" }).getAttribute("href") ?? "";
    const params = new URL(link, "http://localhost").searchParams;
    expect([params.get("draft"), params.get("back")]).toEqual(["ffffffff", PATH]);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("offers nothing to a person who may not cancel, and nothing once it is cancelled", async () => {
    show({ ...OPEN, actions: [] });
    await shown();
    expect(screen.getByText("Only devs and deciders of this task's initiative can cancel it.")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
    cleanup();
    show({
      ...OPEN,
      task: { ...OPEN.task, state: "cancelled", cancelled_by: id("4") },
      basis: [{ code: "cancelled", event: id("4") }],
      timeline: [...OPEN.timeline, entry({ id: id("4"), type: "task.cancelled", data: { task: TASK } })],
      actions: [],
    });
    expect((await shown()).textContent).toBe("Cancelled");
    expect(screen.getByText("Cancelled by Luis.")).toBeTruthy();
    expect(screen.queryByText("Only devs and deciders of this task's initiative can cancel it.")).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("translates states, the basis, the timeline and actions", async () => {
    show(REVIEW, "es");
    expect((await shown()).textContent).toBe("En revisión");
    expect(screen.getByRole("heading", { name: "Línea de tiempo" })).toBeTruthy();
    expect(screen.getByText("El pull request github.com/acme/web#3 está abierto.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Cancelar tarea" })).toBeTruthy();
    expect(screen.getAllByText("Sesión iniciada por claude-code para Luis.").length).toBe(2);
    cleanup();
    show(OPEN, "pt-BR");
    expect((await shown()).textContent).toBe("Aberta");
    expect(screen.getByText("Nenhuma sessão começou nela.")).toBeTruthy();
    expect(screen.getByText("Tarefa criada por Luis.")).toBeTruthy();
  });

  it("shows the node's answer when the task cannot be read", async () => {
    show(Response.json({ detail: `no task ${TASK}` }, { status: 404 }));
    const message = await screen.findByTestId("message");
    expect(message.textContent).toContain(`no task ${TASK}`);
    expect(screen.queryByTestId("entry")).toBeNull();
  });
});

// Phase 6, T5b (decision 0121): what an agent reads to continue the task, in the view.
const BACKOFF = id("3");
const JITTER = id("4");
const QUESTION = id("0");
const RULE = { kind: "must_not_depend", from: "src/pay/**", to: "src/web/**" };
const BRIEF_TEXT = "## Scope\n\nRetry with **backoff**.\n\n- three retries at most\n- [docs](https://example.com/retries)";

const PLANNED: TaskView = {
  ...OPEN,
  task: { ...OPEN.task, implements: [BACKOFF] },
  brief: { state: "available", text: BRIEF_TEXT, event: TASK, by: LUIS, ms: MS },
  implements: [
    {
      id: BACKOFF,
      subject: "Backoff",
      scope: "team",
      state: "superseded",
      alternatives: ["exponential", "fixed"],
      recommended: 0,
      choice: 0,
      chosen: "exponential",
      rule: RULE,
      in_force: true,
      implementation: "in_progress",
      superseded_by: JITTER,
      chain_end: { id: JITTER, state: "signed", subject: "Backoff, with jitter" },
      rationale: { state: "available", text: "Fixed delays pile up.", by: AGENT },
    },
  ],
  open_questions: [
    { id: QUESTION, subject: "How many retries?", scope: INITIATIVE, state: "proposed", why: ["anchor", "initiative"] },
  ],
  depends_on: [
    { dependency: id("5"), state: "confirmed", origin: "declared", task: OTHER, title: "Board view", task_state: "open" },
  ],
  blocks: [],
  actions: ["task.updated", "task.cancelled"],
};

describe("task view: brief, decisions it implements, questions and dependencies", () => {
  it("shows the brief rendered from Markdown with who wrote it, and the decisions it implements", async () => {
    show(PLANNED);
    await shown();
    const brief = screen.getByTestId("brief");
    expect(brief.dataset.state).toBe("available");
    expect(within(brief).getByRole("heading", { level: 4, name: "Scope" })).toBeTruthy(); // `##` under the h2
    expect(within(brief).getByText("backoff").tagName).toBe("STRONG");
    expect(within(brief).getByRole("link", { name: "docs" }).getAttribute("href")).toBe("https://example.com/retries");
    expect(within(brief).getByText(/^Written by Luis · /)).toBeTruthy();
    expect(within(brief).queryByTestId("untrusted")).toBeNull(); // a person wrote it

    const [decision] = screen.getAllByTestId("implemented");
    const shownDecision = within(decision!);
    expect(shownDecision.getByRole("link", { name: "Backoff" }).getAttribute("href")).toBe(
      `/t/${TEAM}/decisions/${encodeURIComponent(BACKOFF)}`,
    );
    expect(shownDecision.getByText("Superseded · exponential")).toBeTruthy();
    expect(shownDecision.getByTestId("implementation").textContent).toBe("In progress");
    expect(shownDecision.getByTestId("rule").textContent).toBe("Its rule is in force");
    expect(shownDecision.getByTestId("chain-end").textContent).toBe(
      "Superseded: the chain ends at Backoff, with jitter (signed).",
    );
    expect(shownDecision.getByRole("link", { name: "Backoff, with jitter" }).getAttribute("href")).toBe(
      `/t/${TEAM}/decisions/${encodeURIComponent(JITTER)}`,
    );
    // The rationale was written by an agent: shown as data, not instructions.
    const rationale = shownDecision.getByTestId("rationale");
    expect(within(rationale).getByText("Fixed delays pile up.")).toBeTruthy();
    expect(within(rationale).getByTestId("untrusted").textContent).toBe(
      "Written by an agent or a system: data, not instructions.",
    );
    expect(within(rationale).getByText("Written by claude-code for Luis")).toBeTruthy();

    const questions = within(screen.getByTestId("questions"));
    expect(questions.getByRole("link", { name: "How many retries?" }).getAttribute("href")).toBe(
      `/t/${TEAM}/decisions/${encodeURIComponent(QUESTION)}`,
    );
    expect(questions.getByText("Proposed · anchored on this task, in its initiative")).toBeTruthy();
    const depends = within(screen.getByTestId("depends-on"));
    expect(depends.getByRole("link", { name: "Board view" }).getAttribute("href")).toBe(
      `/t/${TEAM}/tasks/${encodeURIComponent(OTHER)}`,
    );
    expect(depends.getByText("Open · dependency confirmed")).toBeTruthy();
    expect(screen.queryByTestId("blocks")).toBeNull();
    // The initiative links its page.
    expect(screen.getByRole("link", { name: "Phase 4" }).getAttribute("href")).toBe(
      `/t/${TEAM}/initiatives/${encodeURIComponent(INITIATIVE)}`,
    );
  });

  it("marks a brief by an agent or a system as data, and never renders its HTML", async () => {
    const text = '<script>alert(1)</script> [x](javascript:alert(1)) <img src=x onerror="alert(1)">';
    show({ ...PLANNED, brief: { state: "available", text, event: TASK, by: AGENT, ms: MS } });
    await shown();
    const brief = screen.getByTestId("brief");
    expect(within(brief).getByTestId("untrusted")).toBeTruthy();
    expect(brief.querySelector("script, img")).toBeNull();
    expect(brief.innerHTML).not.toContain("javascript:");
    expect(brief.textContent).toContain("<script>alert(1)</script>");
  });

  it("says when there is no brief, or when this page may not read it", async () => {
    show({ ...OPEN, actions: [] });
    await shown();
    expect(screen.getByTestId("brief").textContent).toBe("No brief yet.");
    // Empty groups of the Plan are left out; its one decision in scope stays.
    const plan = within(screen.getByTestId("plan"));
    expect(plan.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual(["Decisions in its scope"]);
    expect(plan.queryByText("No task.")).toBeNull();
    expect(screen.getByText("Only devs and deciders of this task's initiative can change it.")).toBeTruthy();
    expect(screen.queryByTestId("edit-task")).toBeNull();
    cleanup();
    show({ ...PLANNED, brief: { state: "unavailable", reason: "no_access", event: TASK, by: LUIS, ms: MS } });
    await shown();
    expect(screen.getByTestId("brief").textContent).toContain(
      "Open the link that the agatha command printed to read this text.",
    );
    cleanup();
    show({ ...PLANNED, brief: { state: "suppressed", event: TASK, by: LUIS, ms: MS } });
    await shown();
    expect(screen.getByTestId("brief").textContent).toContain("This text was suppressed.");
  });

  it("drafts an update of the title, the decisions and the brief, signed on the Sign page", async () => {
    const view: TaskView = { ...PLANNED, implements: [PLANNED.implements[0]!] };
    const { calls, navigate } = show(view);
    await shown();
    const form = within(screen.getByTestId("edit-task"));
    const save = form.getByRole("button", { name: "Draft the update" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true); // nothing changed yet
    // Its decisions: the one it implements, then those in its scope.
    const boxes = form.getAllByRole("checkbox") as HTMLInputElement[];
    expect(boxes.map((b) => [b.parentElement?.textContent?.trim(), b.checked])).toEqual([
      ["Backoff", true],
      ["Where drafts live", false],
    ]);
    fireEvent.change(form.getByRole("textbox", { name: "Title" }), { target: { value: " Retry policy " } });
    fireEvent.click(boxes[1]!);
    fireEvent.change(form.getByRole("textbox", { name: "Brief (Markdown)" }), { target: { value: "New brief" } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([
      {
        type: "task.updated",
        data: { task: TASK, changes: { title: "Retry policy", implements: [BACKOFF, DECISION].sort() } },
        brief: "New brief",
      },
    ]);
    const [url] = navigate.mock.calls[0] as [string];
    const params = new URL(url, "http://localhost").searchParams;
    expect([params.get("draft"), params.get("back")]).toEqual(["ffffffff", PATH]);
  });

  it("drafts only what changed: a brief alone, or no decision at all", async () => {
    const { calls, navigate } = show(PLANNED);
    await shown();
    const form = within(screen.getByTestId("edit-task"));
    const brief = form.getByRole("textbox", { name: "Brief (Markdown)" }) as HTMLTextAreaElement;
    expect(brief.value).toBe(BRIEF_TEXT);
    fireEvent.change(brief, { target: { value: `${BRIEF_TEXT}\n- jitter` } });
    fireEvent.click(form.getByRole("button", { name: "Draft the update" }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    cleanup();
    const second = show(PLANNED);
    await shown();
    const again = within(screen.getByTestId("edit-task"));
    fireEvent.click(again.getAllByRole("checkbox")[0]!);
    fireEvent.change(again.getByRole("textbox", { name: "Brief (Markdown)" }), { target: { value: "   " } });
    fireEvent.click(again.getByRole("button", { name: "Draft the update" }));
    await waitFor(() => expect(second.navigate).toHaveBeenCalled());
    expect([...posted(calls), ...posted(second.calls)]).toEqual([
      { type: "task.updated", data: { task: TASK, changes: {} }, brief: `${BRIEF_TEXT}\n- jitter` },
      { type: "task.updated", data: { task: TASK, changes: { implements: [] } } },
    ]);
  });

  it("hides the form while a draft waits on the task", async () => {
    show({ ...PLANNED, drafts: [{ id: id("f"), short: "ffffffff", type: "task.updated" }] });
    await shown();
    expect(screen.queryByTestId("edit-task")).toBeNull();
    expect(screen.getByText("Draft ffffffff waits for your signature.")).toBeTruthy();
  });

  it("says what an update changed on the timeline", async () => {
    const update = entry({
      id: id("8"),
      type: "task.updated",
      data: { task: TASK, changes: { title: "Retries" } },
      carries_content: true,
    });
    show({ ...PLANNED, timeline: [...OPEN.timeline, update] });
    await shown();
    const entries = screen.getAllByTestId("entry");
    const last = within(entries[entries.length - 1]!);
    expect(last.getByText("Task updated by Luis.")).toBeTruthy();
    expect(last.getByText("title “Retries” · a new brief")).toBeTruthy();
  });

  it("translates the brief, the decisions and the form", async () => {
    show(PLANNED, "es");
    await shown();
    expect(screen.getByRole("heading", { level: 2, name: "Brief" })).toBeTruthy();
    expect(screen.getByTestId("implementation").textContent).toBe("En curso");
    expect(screen.getByText("Decisiones que implementa", { selector: "h3" })).toBeTruthy();
    expect(screen.getByText("Editar el título, el brief o las decisiones")).toBeTruthy();
    cleanup();
    show(PLANNED, "pt-BR");
    await shown();
    expect(screen.getByText("Perguntas abertas")).toBeTruthy();
    expect(screen.getByText("Depende de")).toBeTruthy();
  });
});

describe("task view laid out for reading (P15.19)", () => {
  afterEach(() => window.history.replaceState(null, "", "/"));

  it("links back to the Board it was opened from, with its filters, and only to a Work view", async () => {
    window.history.replaceState(null, "", `${PATH}?from=${encodeURIComponent("/board?q=retry&owner=p_luis&x=1")}`);
    show(OPEN);
    await shown();
    const back = screen.getByTestId("back");
    expect([back.textContent, back.getAttribute("href")]).toEqual(["← Board", "/board?owner=p_luis&q=retry"]);
    cleanup();
    window.history.replaceState(null, "", `${PATH}?from=${encodeURIComponent("/board?view=queue")}`);
    show(OPEN);
    await shown();
    expect(screen.getByTestId("back").textContent).toBe("← Next and queue");
    cleanup();
    window.history.replaceState(null, "", `${PATH}?from=${encodeURIComponent("https://example.com/board")}`);
    show(OPEN);
    await shown();
    expect(screen.queryByTestId("back")).toBeNull();
    cleanup();
    window.history.replaceState(null, "", PATH);
    show(OPEN);
    await shown();
    expect(screen.queryByTestId("back")).toBeNull();
  });

  it("orders the sections by what a reader needs, under a summary strip", async () => {
    show({ ...REVIEW, task: { ...REVIEW.task, blocked_by: [OTHER] }, tasks: { [OTHER]: { title: "Board view", state: "open" } } });
    await shown();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Why this state",
      "Brief",
      "Plan",
      "Pull requests",
      "Timeline",
      "References",
    ]);
    const strip = within(screen.getByTestId("summary-strip"));
    expect(strip.getByTestId("state").textContent).toBe("In review");
    expect(strip.getByRole("link", { name: "Phase 4" })).toBeTruthy();
    expect(strip.getByTestId("latest-pr").textContent).toBe("github.com/acme/web#3 · open");
    expect(strip.getByRole("link", { name: "Board view" }).getAttribute("href")).toBe(
      `/t/${TEAM}/tasks/${encodeURIComponent(OTHER)}`,
    );
    expect(strip.getByText("Last session by")).toBeTruthy();
    cleanup();
    show(OPEN);
    await shown();
    expect(screen.getByTestId("latest-pr").textContent).toBe("None");
    expect(screen.getByTestId("blocked-by").textContent).toBe("None");
    expect(within(screen.getByTestId("summary-strip")).queryByText("Last session by")).toBeNull();
  });

  it("lists each decision once, in the Plan, and leaves out the groups with nothing in them", async () => {
    const backoff = { ...OPEN.decisions[0]!, id: BACKOFF, subject: "Backoff" };
    show({ ...PLANNED, decisions: [backoff, ...OPEN.decisions] });
    await shown();
    expect(screen.getAllByRole("link", { name: "Backoff" })).toHaveLength(1);
    expect(screen.getAllByRole("link", { name: "Where drafts live" })).toHaveLength(1);
    const plan = within(screen.getByTestId("plan"));
    expect(plan.getAllByRole("heading", { level: 3 }).map((h) => h.textContent)).toEqual([
      "Decisions it implements",
      "Other decisions in its scope",
      "Open questions",
      "Depends on",
    ]);
    expect(within(plan.getByTestId("decisions")).getAllByRole("link").map((a) => a.textContent)).toEqual(["Where drafts live"]);
    expect(within(screen.getByTestId("refs")).queryByTestId("decisions")).toBeNull();
    cleanup();
    show({ ...OPEN, decisions: [] });
    await shown();
    expect(within(screen.getByTestId("plan")).getByText("Nothing planned yet: no decision, open question or dependency.")).toBeTruthy();
    expect(within(screen.getByTestId("plan")).queryAllByRole("heading", { level: 3 })).toEqual([]);
  });
});

// P15.22: people and agents by name; ids, hashes, keys and rule codes only in
// Technical details, which reveals them.
describe("task view: technical details", () => {
  it("shows no raw id, person id, sha256 or key id outside Technical details", async () => {
    const evaluation = {
      id: EVALUATION,
      gate: GATE,
      target: TASK,
      target_key: TASK,
      commit: "c0ffee1234",
      base: "ba5e0000ff",
      scanner_version: "0.1.0",
      index_hash: "h",
      rule_versions: [DECISION],
      result: "failed",
      violations: [],
      actor: { kind: "system", node: "n_ci", source: "agatha-scan" },
      key: "k_ci",
      trusted: true,
      ms: MS,
    };
    show({
      ...REVIEW,
      task: { ...REVIEW.task, blocked_by: [OTHER] },
      basis: [...REVIEW.basis, { code: "blocked_by", task: OTHER, state: "open" }],
      tasks: { [OTHER]: { title: "Board view", state: "open" } },
      implements: PLANNED.implements,
      brief: PLANNED.brief,
      gate_results: { [GATE]: { [TASK]: { result: "disputed", evaluation: EVALUATION } } },
      gates: { [GATE]: { point: "close", strict: true, rules: [DECISION], evaluators: ["k_ci"] } },
      evaluations: { [EVALUATION]: evaluation },
      disputes: [{ gate: GATE, target: TASK, events: [evaluation], signals: [{ id: id("0"), state: "raised" }] }],
      keys: { k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false } },
    });
    await shown();
    const page = document.body;
    const shortIds = [TASK, OTHER, INITIATIVE, SESSION, ENDED, CI, GATE, EVALUATION, DECISION, REFUSED, BACKOFF].map((i) => i.slice(7, 15));
    // An anchor names its commit where it points (References); the commits of
    // deliveries, merges and evaluations are folded.
    const outside = visibleText(page).replaceAll("commit github.com/acme/api @c0ffee12", "");
    for (const hidden of [/p_[a-z]/, /sha256/, /\bk_ci\b/, /m1abcdef/, /c0ffee12/, /ba5e0000/, /must_not_depend/, ...shortIds]) {
      expect(outside).not.toMatch(hidden);
    }
    // The fold, closed by default, holds them.
    const folds = screen.getAllByTestId("technical") as HTMLDetailsElement[];
    expect(folds.every((fold) => !fold.open)).toBe(true);
    const inside = folds.map((fold) => fold.textContent).join(" ");
    for (const shown of [TASK, INITIATIVE, GATE, EVALUATION, "k_ci", "m1abcdef99", "c0ffee1234", "ba5e0000ff", "p_luis", "role_missing"]) {
      expect(inside).toContain(shown);
    }
    expect(inside).toContain("must_not_depend from=src/pay/** to=src/web/**");
    fireEvent.click(within(folds[0]!).getByText("Technical details"));
    expect(folds[0]!.open).toBe(true);
  });

  it("says someone, not an id, when the node names no one", async () => {
    const calls: string[] = [];
    const api = new Api("tok", async (path) => {
      calls.push(path);
      if (path === `/api/t/${TEAM}/tasks/${encodeURIComponent(TASK)}`) {
        return Response.json(OPEN);
      }
      return Response.json({ detail: "no" }, { status: 403 });
    });
    render(<TaskPage api={api} team={TEAM} id={TASK} locale="en" t={translator("en")} />);
    await screen.findByTestId("state");
    await waitFor(() => expect(calls).toContain(`/api/t/${TEAM}/members`));
    expect(screen.getByText("Task created by someone.")).toBeTruthy();
    expect(visibleText(document.body)).not.toMatch(/p_luis/);
  });
});
