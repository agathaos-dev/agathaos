// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type HistoryEvent, type HistoryView, type NodeInfo } from "./api";
import { HistoryPage } from "./HistoryPage";
import { translator } from "./i18n";
import { historyPath } from "./routes";
import { PEOPLE, membersView, visibleText } from "./testing/technical";

const TEAM = "tm_acme";
const id = (c: string) => `sha256:${c.repeat(64)}`;
const TASK = id("a");
const DECISION = id("d");
const SESSION = id("5");
const MS = 1792569600000;
const REPO = "github.com/acme/api";
const AGENT = { kind: "agent", person: "p_luis", tool: "claude-code" };
const FILE = { kind: "file", repo: REPO, path: "src/pay.py" } as const;
const AT_LINE = { ...FILE, commit: "c1abcdef99", line: 12 };
const SEARCH = `?team=${TEAM}&kind=file&repo=${encodeURIComponent(REPO)}&path=src%2Fpay.py`;

function event(fields: Partial<HistoryEvent> & Pick<HistoryEvent, "id" | "type">): HistoryEvent {
  return { actor: AGENT, clock: { ms: MS }, data: {}, anchors: [FILE], tasks: [], decisions: [], ...fields };
}

const VIEW: HistoryView = {
  anchor: FILE,
  events: [
    event({
      id: DECISION,
      type: "decision.proposed",
      data: { subject: "Where drafts live", anchors: [{ ...FILE, commit: "c0" }] },
      anchors: [{ ...FILE, commit: "c0" }],
      decisions: [DECISION],
    }),
    event({
      id: id("8"),
      type: "attempt.recorded",
      data: { session: SESSION, result: "discarded", note: "too slow", anchors: [AT_LINE] },
      anchors: [AT_LINE],
      tasks: [TASK],
    }),
    event({
      id: id("7"),
      type: "attempt.recorded",
      actor: { kind: "agent", person: "p_luis", tool: "codex" },
      data: { session: SESSION, result: "accepted", anchors: [FILE] },
      tasks: [TASK],
      invalid: "not_session_owner",
    }),
  ],
  tasks: { [TASK]: { title: "Pay", state: "in_progress" } },
  decisions: { [DECISION]: { subject: "Where drafts live", state: "signed" } },
};

interface Call {
  method: string;
  path: string;
}

function show(
  view: HistoryView | Response,
  options: { search?: string; teams?: string[]; locale?: "en" | "es" | "pt-BR" } = {},
) {
  const calls: Call[] = [];
  const teams = options.teams ?? [TEAM];
  const info: NodeInfo = { node: "n_luis_mac", version: "0", teams, persons: {}, web: true };
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    calls.push({ method, path });
    if (path === "/api" && method === "GET") {
      return Response.json(info);
    }
    if (/^\/api\/t\/[^/]+\/history\?/.test(path) && method === "GET") {
      return view instanceof Response ? view : Response.json(view);
    }
    const members = /^\/api\/t\/([^/]+)\/members$/.exec(path);
    if (members !== null && method === "GET") {
      return Response.json(membersView(members[1]!, PEOPLE));
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  const push = vi.fn<(url: string) => void>();
  const locale = options.locale ?? "en";
  render(<HistoryPage api={api} locale={locale} t={translator(locale)} search={options.search ?? ""} push={push} />);
  return { calls, push };
}

// The team and anchor of each history request.
function asked(calls: Call[]): [string, unknown][] {
  return calls
    .filter((c) => c.path.includes("/history?"))
    .map((c) => {
      const url = new URL(c.path, "http://localhost");
      return [url.pathname, JSON.parse(url.searchParams.get("anchor") ?? "null")];
    });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("history", () => {
  it("lists the events on a file in log order, with what each belongs to", async () => {
    const { calls } = show(VIEW, { search: SEARCH });
    const history = await screen.findByTestId("history");
    await screen.findAllByText(/Luis/);
    expect(asked(calls)).toEqual([[`/api/t/${TEAM}/history`, FILE]]);
    expect(within(history).getByRole("heading", { level: 2 }).textContent).toBe(
      "History of file github.com/acme/api src/pay.py",
    );
    const events = screen.getAllByTestId("event");
    expect(events.map((e) => e.dataset.type)).toEqual(["decision.proposed", "attempt.recorded", "attempt.recorded"]);
    const [proposed, attempt, refused] = events;
    expect(within(proposed!).getByText("Decision proposed by claude-code for Luis.")).toBeTruthy();
    expect(within(proposed!).getByText("Where drafts live")).toBeTruthy();
    // Its id waits in Technical details.
    expect(visibleText(proposed!)).not.toMatch(/dddddddd|p_luis/);
    expect(within(within(proposed!).getByTestId("technical")).getAllByText(DECISION).length).toBe(2); // the event, the decision
    expect(within(proposed!).getByTestId("matched").textContent).toBe("Anchored at src/pay.py @c0");
    const decision = within(proposed!).getByRole("link", { name: "Decision: Where drafts live" });
    expect(decision.getAttribute("href")).toBe(`/t/${TEAM}/decisions/${encodeURIComponent(DECISION)}`);

    expect(within(attempt!).getByText("Attempt by claude-code for Luis.")).toBeTruthy();
    expect(within(attempt!).getByText("discarded: too slow")).toBeTruthy();
    // A file anchor with its commit and line links to that line on GitHub.
    const line = within(within(attempt!).getByTestId("matched")).getByRole("link", { name: "src/pay.py:12 @c1abcdef" });
    expect(line.getAttribute("href")).toBe("https://github.com/acme/api/blob/c1abcdef99/src/pay.py#L12");
    const task = within(attempt!).getByRole("link", { name: "Task: Pay" });
    expect(task.getAttribute("href")).toBe(`/t/${TEAM}/tasks/${encodeURIComponent(TASK)}`);
    expect(attempt!.className).toBe("");

    expect(refused!.className).toBe("invalid");
    expect(within(refused!).getByText("Not valid: signed by someone other than the session's owner. It changed nothing.")).toBeTruthy();
    expect(within(refused!).getByText("Attempt by codex for Luis.")).toBeTruthy();
    expect(within(within(refused!).getByTestId("technical")).getByText("not_session_owner")).toBeTruthy();

    // The lookup holds the anchor shown; the page only read.
    const lookup = screen.getByTestId("lookup");
    expect((within(lookup).getByRole("textbox", { name: "Repository" }) as HTMLInputElement).value).toBe(REPO);
    expect((within(lookup).getByRole("textbox", { name: "Path" }) as HTMLInputElement).value).toBe("src/pay.py");
    expect(within(lookup).queryByRole("combobox", { name: "Project" })).toBeNull();
    expect(calls.every((c) => c.method === "GET")).toBe(true);
  });

  it("looks up a file or a symbol from the form", async () => {
    const { calls, push } = show(VIEW);
    expect(await screen.findByText("Name a repository and a file path or a symbol to see their history.")).toBeTruthy();
    expect(asked(calls)).toEqual([]);
    const show_ = screen.getByRole("button", { name: "Show history" }) as HTMLButtonElement;
    expect(show_.disabled).toBe(true);
    fireEvent.change(screen.getByRole("textbox", { name: "Repository" }), { target: { value: ` ${REPO} ` } });
    expect(show_.disabled).toBe(true);
    fireEvent.change(screen.getByRole("textbox", { name: "Path" }), { target: { value: "src/pay.py" } });
    fireEvent.click(show_);
    await screen.findByTestId("history");
    expect(push).toHaveBeenLastCalledWith(historyPath(TEAM, FILE));
    expect(asked(calls)).toEqual([[`/api/t/${TEAM}/history`, FILE]]);

    fireEvent.change(screen.getByRole("combobox", { name: "Anchor" }), { target: { value: "symbol" } });
    expect(screen.queryByRole("textbox", { name: "Path" })).toBeNull();
    const symbol = "scip-python python agathaos 0.1 agatha_node/api.py/create_app().";
    fireEvent.change(screen.getByRole("textbox", { name: "SCIP symbol" }), { target: { value: symbol } });
    fireEvent.click(screen.getByRole("button", { name: "Show history" }));
    await waitFor(() => expect(asked(calls)).toHaveLength(2));
    expect(asked(calls)[1]).toEqual([`/api/t/${TEAM}/history`, { kind: "symbol", repo: REPO, symbol }]);
    expect(push).toHaveBeenLastCalledWith(historyPath(TEAM, { kind: "symbol", repo: REPO, symbol }));
    expect((await screen.findByTestId("history")).querySelector("h2")?.textContent).toBe(
      `History of symbol ${REPO} ${symbol}`,
    );
  });

  it("asks which team when the node is in several, and starts with the one the link names", async () => {
    const { calls } = show(VIEW, { search: SEARCH.replace(TEAM, "tm_other"), teams: [TEAM, "tm_other"] });
    await screen.findByTestId("history");
    expect(asked(calls)).toEqual([["/api/t/tm_other/history", FILE]]);
    const team = screen.getByRole("combobox", { name: "Project" }) as HTMLSelectElement;
    expect([...team.options].map((o) => o.value)).toEqual([TEAM, "tm_other"]);
    expect(team.value).toBe("tm_other");
  });

  it("says when no recorded event touches the anchor", async () => {
    show({ anchor: FILE, events: [], tasks: {}, decisions: {} }, { search: SEARCH });
    expect((await screen.findByTestId("no-events")).textContent).toBe("No recorded event refers to it.");
    expect(screen.getByTestId("empty-next").textContent).toBe(
      "Check the repository and the path, or look up a symbol instead. Only files and symbols that decisions, tasks or rules point to have a history.",
    );
  });

  it("says what failed when the node refuses", async () => {
    show(Response.json({ detail: "anchor must be a non-empty JSON object" }, { status: 422 }), { search: SEARCH });
    expect((await screen.findByTestId("message")).textContent).toContain("anchor must be a non-empty JSON object");
  });

  it("speaks Spanish and Brazilian Portuguese", async () => {
    show(VIEW, { search: SEARCH, locale: "es" });
    const history = await screen.findByTestId("history");
    expect(within(history).getByRole("heading", { level: 2 }).textContent).toBe(
      "Historial de file github.com/acme/api src/pay.py",
    );
    expect(await screen.findByText("Decisión propuesta por claude-code para Luis.")).toBeTruthy();
    expect(screen.getAllByRole("link", { name: "Tarea: Pay" })).toHaveLength(2);
    cleanup();
    show(VIEW, { search: SEARCH, locale: "pt-BR" });
    await screen.findByTestId("history");
    expect(screen.getByRole("button", { name: "Ver histórico" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Decisão: Where drafts live" })).toBeTruthy();
  });
});

describe("history: technical details", () => {
  it("shows no raw id or person id outside Technical details, and names no one it cannot", async () => {
    show(VIEW, { search: SEARCH });
    await screen.findAllByText(/Luis/);
    const outside = visibleText(screen.getByTestId("history"));
    for (const hidden of [/p_[a-z]/, /sha256/, /dddddddd/, /aaaaaaaa/, /88888888/, /77777777/]) {
      expect(outside).not.toMatch(hidden);
    }
    const inside = screen.getAllByTestId("technical").map((fold) => fold.textContent).join(" ");
    for (const shown of [DECISION, TASK, id("8"), id("7"), "p_luis · claude-code"]) {
      expect(inside).toContain(shown);
    }
  });
});
