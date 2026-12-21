// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type BoardTask, type BoardView, type DraftSummary, type NodeInfo } from "./api";
import type { WorkView } from "./routes";
import { BoardPage } from "./BoardPage";
import { translator } from "./i18n";

type PageApi = Parameters<typeof BoardPage>[0]["api"];
type Exactly<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;

const TEAM = "tm_acme";
const id = (c: string) => `sha256:${c.repeat(64)}`;
const PHASE4 = id("1");
const PHASE5 = id("2");
const OPEN = id("a");
const WORKING = id("b");
const WAITS = id("c");
const REVIEW = id("d");
const DONE = id("e");
const SHIPPED = id("f");
const DROPPED = id("9");
const NEXT = id("8");
const REPO = "github.com/acme/api";
// Each log's name, as its members view gives it.
const NAMES: Record<string, string> = { tm_acme: "Acme API", tm_other: "Other project", org_acme: "Acme" };
// What the page read, leaving out the members views it reads for project names.
const reads = (calls: { method: string; path: string }[]) =>
  calls.filter((c) => !c.path.endsWith("/members")).map((c) => `${c.method} ${c.path}`);

function task(fields: Partial<BoardTask> & Pick<BoardTask, "id" | "title" | "state">): BoardTask {
  return { prs: [], blocked_by: [], ...fields };
}

const BOARD: BoardView = {
  at: id("0"),
  initiatives: [
    {
      id: PHASE4,
      title: "Phase 4",
      state: "in_progress",
      priority: 1,
      repos: [REPO],
      tasks: [
        task({ id: OPEN, title: "Inbox view", state: "open", open_decisions: 2 }),
        task({ id: WORKING, title: "Task view", state: "in_progress", assignee: { person: "p_ana", name: "Ana Pérez" }, evidence: 3 }),
        task({ id: WAITS, title: "Board view", state: "blocked", blocked_by: [OPEN, NEXT] }),
        task({ id: REVIEW, title: "Sign page", state: "in_review", prs: [{ repo: REPO, number: 7, state: "open" }] }),
        task({
          id: DONE,
          title: "Passkeys",
          state: "done",
          prs: [
            { repo: REPO, number: 3, state: "merged", merge_commit: "m1" },
            { repo: "github.com/acme/web", number: 4, state: "merged" },
          ],
        }),
        task({ id: SHIPPED, title: "Node API", state: "deployed" }),
        task({ id: DROPPED, title: "Old idea", state: "cancelled" }),
      ],
    },
    {
      id: PHASE5,
      title: "Phase 5",
      state: "open",
      priority: "high",
      repos: [],
      tasks: [task({ id: NEXT, title: "Gates", state: "open", assignee: { person: "p_luis", name: "Luis" } })],
    },
  ],
};

interface Call {
  method: string;
  path: string;
  body?: unknown;
}

function draftOf(type: string, data: Record<string, unknown>): DraftSummary {
  return {
    id: id("7"),
    short: "77777777",
    team: TEAM,
    type,
    person: "p_luis",
    data,
    context: {},
    blocked_by: [],
    ready: true,
    created_ms: 0,
  };
}

function show(
  boards: Record<string, BoardView | Response>,
  options: { locale?: "en" | "es" | "pt-BR"; search?: string; view?: WorkView; phone?: boolean; organizations?: string[] } = {},
) {
  // The phone layout follows a media query (P15.18).
  const phone = options.phone ?? false;
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query: string) =>
      ({
        matches: phone && query.includes("max-width"),
        media: query,
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
      }) as unknown as MediaQueryList,
  );
  const calls: Call[] = [];
  // The node says which logs are organizations; the Board never offers those.
  const orgs = options.organizations ?? [];
  const teams = [...orgs, ...Object.keys(boards)].sort();
  const kinds = Object.fromEntries(teams.map((t) => [t, orgs.includes(t) ? ("organization" as const) : ("project" as const)]));
  const info: NodeInfo = { node: "n_luis_mac", version: "0", teams, kinds, persons: {}, web: true };
  // The page's clock (api.ts keeps reads, refresh.ts throttles): a test moves it on.
  const clock = { ms: 0 };
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    const team = /^\/api\/t\/([^/]+)\/board$/.exec(path)?.[1];
    if (path === "/api" && method === "GET") {
      return Response.json(info);
    }
    const members = /^\/api\/t\/([^/]+)\/members$/.exec(path)?.[1];
    if (members !== undefined && method === "GET") {
      return Response.json({ team: members, name: NAMES[decodeURIComponent(members)] ?? "", members: [] });
    }
    if (path === `/api/t/${TEAM}/drafts` && method === "POST") {
      return Response.json({ draft: draftOf(body.type, body.data) }, { status: 201 });
    }
    const board = team === undefined ? undefined : boards[decodeURIComponent(team)];
    if (board !== undefined && method === "GET") {
      return board instanceof Response ? board : Response.json(board);
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  }, () => clock.ms);
  const replace = vi.fn<(url: string) => void>();
  const navigate = vi.fn<(url: string) => void>();
  const locale = options.locale ?? "en";
  render(
    <BoardPage
      api={api}
      locale={locale}
      t={translator(locale)}
      search={options.search ?? ""}
      view={options.view}
      replace={replace}
      navigate={navigate}
    />,
  );
  return { calls, replace, navigate, clock };
}

function column(state: string): HTMLElement {
  const found = screen.getAllByTestId("column").find((c) => c.dataset.state === state);
  if (found === undefined) {
    throw new Error(`no column ${state}`);
  }
  return found;
}

function titles(state: string): string[] {
  return within(column(state))
    .queryAllByTestId("card")
    .map((card) => card.querySelector("a")?.textContent ?? "");
}

function shownTitles(): string[] {
  return screen.getAllByTestId("card").map((c) => c.querySelector(".card-title")?.textContent ?? "");
}

const QUEUE = {
  person: "p_luis",
  proposal: null,
  tasks: [],
  confirmed: [
    { id: OPEN, title: "Inbox view", state: "open" },
    { id: WORKING, title: "Gates", state: "in_progress" },
  ],
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.localStorage.clear();
});

describe("board", () => {
  it("shows the tasks in one column per computed state, in core's order, each header with its count", async () => {
    show({ [TEAM]: BOARD });
    await screen.findByTestId("board");
    expect(screen.getByRole("heading", { level: 1, name: "Board" })).toBeTruthy();
    expect(screen.getAllByTestId("column").map((c) => c.dataset.state)).toEqual([
      "open",
      "in_progress",
      "blocked",
      "in_review",
      "done",
      "deployed",
      "cancelled",
    ]);
    expect(screen.getAllByTestId("column").map((c) => c.querySelector("h3")?.textContent)).toEqual([
      "Open 2",
      "In progress 1",
      "Blocked 1",
      "In review 1",
      "Done 1",
      "Deployed 1",
      "Cancelled 1",
    ]);
    expect(titles("open")).toEqual(["Inbox view", "Gates"]);
    expect(titles("cancelled")).toEqual(["Old idea"]);
    expect(screen.queryAllByText("No task")).toEqual([]);
  });

  it("lays the columns side by side, each with its own scroll container under a fixed header", async () => {
    show({ [TEAM]: BOARD });
    const board = await screen.findByTestId("board");
    expect(board.getAttribute("role")).toBe("region");
    expect(board.getAttribute("aria-label")).toBe("Tasks by state");
    const columns = within(board).getAllByTestId("column");
    // The columns are the row's own children, one after another.
    expect(columns.every((c) => c.parentElement === board)).toBe(true);
    for (const c of columns) {
      const scrolls = within(c).getAllByTestId("column-scroll");
      expect(scrolls).toHaveLength(1);
      // The header sits outside the scroll container, so it stays put; every card is inside it.
      expect(scrolls[0]!.contains(c.querySelector("h3"))).toBe(false);
      expect(within(c).queryAllByTestId("card").every((card) => scrolls[0]!.contains(card))).toBe(true);
    }
  });

  it("shows compact cards: the title opens the Task view, then the initiative, owner and markers", async () => {
    show({ [TEAM]: BOARD });
    await screen.findByTestId("board");
    const [review] = within(column("in_review")).getAllByTestId("card");
    const link = within(review!).getByRole("link", { name: "Sign page" });
    // It carries the Board it came from, so the Task view links back (P15.19).
    expect(link.getAttribute("href")).toBe(`/t/${TEAM}/tasks/${encodeURIComponent(REVIEW)}?from=%2Fboard`);
    expect(within(review!).getAllByRole("link")).toHaveLength(1);
    // Its latest pull request, in short, with the whole of it on hover.
    const pr = within(review!).getByTestId("card-pr");
    expect([pr.textContent, pr.getAttribute("title")]).toEqual(["#7", "github.com/acme/api#7 · open"]);
    const [done] = within(column("done")).getAllByTestId("card");
    expect(within(done!).getByTestId("card-pr").getAttribute("title")).toBe("github.com/acme/web#4 · merged");
    // What it waits for: how many, and by name on hover.
    const [waits] = within(column("blocked")).getAllByTestId("card");
    const blocked = within(waits!).getByTestId("card-blocked");
    expect([blocked.textContent, blocked.getAttribute("title")]).toEqual(["Blocked by 2", "Waits for Inbox view, Gates"]);
    // Unfiltered, a card names its initiative.
    expect(within(waits!).getByTestId("card-initiative").textContent).toBe("Phase 4");
    // Who it is with, as initials; its open decisions and its evidence.
    const [working] = within(column("in_progress")).getAllByTestId("card");
    expect(within(working!).getByRole("img", { name: "With Ana Pérez" }).textContent).toBe("AP");
    expect(within(working!).getByRole("img", { name: "Evidence: 3" }).textContent).toBe("3");
    const [open] = within(column("open")).getAllByTestId("card");
    expect(within(open!).getByRole("img", { name: "Open decisions: 2" }).textContent).toBe("2");
    expect(within(open!).queryByTestId("card-owner")).toBeNull();
    expect(within(open!).queryByTestId("card-evidence")).toBeNull();
    // No card has a state chip of its own: its column says it.
    expect(within(screen.getByTestId("board")).queryAllByText("In review", { selector: ".state" })).toEqual([]);
  });

  it("shows the queue only in Next and queue, never on the Board", async () => {
    show({ [TEAM]: { ...BOARD, queue: QUEUE } });
    await screen.findByTestId("board");
    expect(screen.queryByTestId("queue")).toBeNull();
    expect(screen.queryByText("Your queue")).toBeNull();
    expect(screen.queryByTestId("next")).toBeNull();
    expect(screen.queryByTestId("initiatives-fold")).toBeNull();
    cleanup();
    show({ [TEAM]: { ...BOARD, queue: QUEUE } }, { view: "queue" });
    const queue = await screen.findByTestId("queue");
    expect(within(queue).getByRole("heading", { name: "Your queue" })).toBeTruthy();
    expect(screen.queryByTestId("board")).toBeNull();
  });

  it("narrows the cards by initiative, owner and text, and keeps the filters in the address", async () => {
    const { replace } = show({ [TEAM]: BOARD });
    await screen.findByTestId("board");
    const toolbar = within(screen.getByTestId("toolbar"));
    const initiative = toolbar.getByRole("combobox", { name: "Initiative" });
    expect([...initiative.querySelectorAll("option")].map((o) => o.textContent)).toEqual([
      "All initiatives",
      "Phase 4 · In progress",
      "Phase 5 · Open",
    ]);
    fireEvent.change(initiative, { target: { value: PHASE5 } });
    expect(replace).toHaveBeenLastCalledWith(`/board?initiative=${encodeURIComponent(PHASE5)}`);
    expect(shownTitles()).toEqual(["Gates"]);
    expect(screen.queryAllByTestId("card-initiative")).toEqual([]);
    expect(column("open").querySelector("h3")?.textContent).toBe("Open 1");
    expect(screen.getAllByText("No task")).toHaveLength(6);
    fireEvent.change(initiative, { target: { value: "" } });
    expect(replace).toHaveBeenLastCalledWith("/board");
    expect(screen.getAllByTestId("card")).toHaveLength(8);

    // The owners a card names, then the tasks nobody holds.
    const owner = toolbar.getByRole("combobox", { name: "Owner" });
    expect([...owner.querySelectorAll("option")].map((o) => o.textContent)).toEqual(["Everyone", "Ana Pérez", "Luis", "Nobody yet"]);
    fireEvent.change(owner, { target: { value: "p_ana" } });
    expect(shownTitles()).toEqual(["Task view"]);
    expect(replace).toHaveBeenLastCalledWith("/board?owner=p_ana");
    fireEvent.change(owner, { target: { value: "-" } });
    expect(shownTitles()).toHaveLength(6);
    expect(shownTitles()).not.toContain("Gates");
    fireEvent.change(owner, { target: { value: "" } });

    // The text matches a task's title or its initiative's, in any case.
    const search = toolbar.getByRole("searchbox", { name: "Search" });
    fireEvent.change(search, { target: { value: "VIEW" } });
    expect(shownTitles()).toEqual(["Inbox view", "Task view", "Board view"]);
    expect(replace).toHaveBeenLastCalledWith("/board?q=VIEW");
    fireEvent.change(search, { target: { value: "phase 5" } });
    expect(shownTitles()).toEqual(["Gates"]);
    fireEvent.change(search, { target: { value: "nothing like it" } });
    expect(screen.queryAllByTestId("card")).toEqual([]);
    expect(screen.getByTestId("no-match").textContent).toBe("No task matches these filters.");
    fireEvent.click(toolbar.getByRole("button", { name: "Clear filters" }));
    expect(screen.getAllByTestId("card")).toHaveLength(8);
    expect(replace).toHaveBeenLastCalledWith("/board");
  });

  it("opens on the filters its address names, and ignores an initiative it does not know", async () => {
    show({ [TEAM]: BOARD }, { search: `?initiative=${encodeURIComponent(PHASE4)}&q=view` });
    await screen.findByTestId("board");
    expect(shownTitles()).toEqual(["Inbox view", "Task view", "Board view"]);
    expect((screen.getByRole("combobox", { name: "Initiative" }) as HTMLSelectElement).value).toBe(PHASE4);
    expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe("view");
    cleanup();
    show({ [TEAM]: BOARD }, { search: `?initiative=${encodeURIComponent(id("7"))}` });
    await screen.findByTestId("board");
    expect(screen.getAllByTestId("card")).toHaveLength(8);
  });

  it("groups the cards by initiative as swimlanes, under the state headers shown once", async () => {
    const { replace } = show({ [TEAM]: BOARD });
    await screen.findByTestId("board");
    fireEvent.change(screen.getByRole("combobox", { name: "Group by" }), { target: { value: "initiative" } });
    expect(replace).toHaveBeenLastCalledWith("/board?group=initiative");
    const board = screen.getByTestId("board");
    expect(board.dataset.group).toBe("initiative");
    expect(within(board).getAllByTestId("column-head").map((h) => h.textContent)).toEqual([
      "Open 2",
      "In progress 1",
      "Blocked 1",
      "In review 1",
      "Done 1",
      "Deployed 1",
      "Cancelled 1",
    ]);
    expect(within(board).getAllByTestId("lane").map((l) => l.textContent)).toEqual(["Phase 4 7", "Phase 5 1"]);
    const cells = within(board).getAllByTestId("lane-cell");
    expect(cells).toHaveLength(14);
    const cell = (lane: number, state: string) => cells.filter((c) => c.dataset.state === state)[lane]!;
    expect(within(cell(0, "open")).getAllByTestId("card").map((c) => c.textContent)).toEqual(["Inbox view2"]);
    expect(within(cell(1, "open")).getAllByTestId("card").map((c) => c.querySelector("a")?.textContent)).toEqual(["Gates"]);
    // The lane names the initiative; the cards do not repeat it.
    expect(screen.queryAllByTestId("card-initiative")).toEqual([]);
  });

  it("orders the lanes by active work, folds the finished ones last, and frames cells like columns", async () => {
    const finished = id("4");
    const board: BoardView = {
      ...BOARD,
      initiatives: [
        { id: finished, title: "Phase 3", state: "done", priority: 1, repos: [], tasks: [task({ id: id("5"), title: "Old work", state: "done" })] },
        ...BOARD.initiatives,
      ],
    };
    show({ [TEAM]: board }, { search: "?group=initiative" });
    const grid = await screen.findByTestId("board");
    // The node lists Phase 3 first; its tasks are all done, so it comes last, folded.
    expect(within(grid).getAllByTestId("lane").map((l) => l.textContent)).toEqual(["Phase 4 7", "Phase 5 1", "Phase 3 1 · all done"]);
    const toggles = within(grid).getAllByRole("button");
    expect(toggles.map((b) => b.getAttribute("aria-expanded"))).toEqual(["true", "true", "false"]);
    // The lanes follow the ungrouped Board's columns: seven cells per open lane.
    expect(within(grid).getAllByTestId("lane-cell")).toHaveLength(14);
    expect(within(grid).queryByText("Old work")).toBeNull();
    fireEvent.click(toggles[2]!);
    expect(within(grid).getAllByTestId("lane-cell")).toHaveLength(21);
    expect(within(grid).getByText("Old work")).toBeTruthy();
    // Cards are the ungrouped Board's, each inside a framed cell.
    for (const card of within(grid).getAllByTestId("card")) {
      expect(card.className).toBe("card");
      expect(card.closest(".lane-cell")).not.toBeNull();
    }
    // A lane's fold only shows or hides it: no draft, no task moved.
    expect(screen.queryByTestId("message")).toBeNull();
  });

  // Phase 6 acceptance: the Board shows no control that moves a task to done by hand.
  it("has no control that moves a task: no button on the board, nothing draggable, no draft", async () => {
    const { calls } = show({ [TEAM]: BOARD });
    await screen.findByTestId("board");
    const board = screen.getByTestId("board");
    expect(within(board).queryAllByRole("button")).toEqual([]);
    expect(within(board).queryAllByRole("combobox")).toEqual([]);
    expect(within(board).queryAllByRole("textbox")).toEqual([]);
    // The toolbar's controls filter what is shown; none lists states.
    const toolbar = screen.getByTestId("toolbar");
    for (const select of within(toolbar).getAllByRole("combobox")) {
      expect([...select.querySelectorAll("option")].map((o) => o.getAttribute("value"))).not.toContain("done");
    }
    expect(document.querySelectorAll("[draggable], [contenteditable], [role=button], form")).toHaveLength(0);
    // The one stop for the keyboard besides links and controls is the row of columns, to scroll it sideways.
    expect([...document.querySelectorAll("[tabindex]")]).toEqual([board]);
    // Every link on a card opens a Task view; none leads to the Sign page.
    const hrefs = within(board)
      .getAllByRole("link")
      .map((a) => a.getAttribute("href") ?? "");
    expect(hrefs.length).toBeGreaterThan(0);
    expect(hrefs.every((href) => href.startsWith(`/t/${TEAM}/tasks/`))).toBe(true);

    // Dragging a card to the Done column, clicking or pressing keys on it moves nothing.
    const [card] = within(column("in_review")).getAllByTestId("card");
    const done = column("done");
    const dataTransfer = { setData: () => undefined, getData: () => "", dropEffect: "move", effectAllowed: "all" };
    fireEvent.dragStart(card!, { dataTransfer });
    fireEvent.dragEnter(done, { dataTransfer });
    fireEvent.dragOver(done, { dataTransfer });
    fireEvent.drop(done, { dataTransfer });
    fireEvent.dragEnd(card!, { dataTransfer });
    fireEvent.click(card!);
    fireEvent.keyDown(card!, { key: "Enter" });
    fireEvent.keyDown(card!, { key: " " });
    expect(titles("in_review")).toEqual(["Sign page"]);
    expect(titles("done")).toEqual(["Passkeys"]);
    // The page only read: no draft was asked for, nothing was posted.
    expect(reads(calls)).toEqual(["GET /api", `GET /api/t/${TEAM}/board`]);
  });

  // Pinned by `pnpm typecheck`: the page's `api` reads, and drafts one thing, the
  // confirmation of the viewer's queue order (decision 0116); it cannot sign or discard.
  it("reads through an API that drafts only, and signs nothing", () => {
    const widened: Exactly<keyof PageApi, "info" | "board" | "draft" | "members" | "subscribe" | "now" | "busy" | "refresh"> = true;
    const api: PageApi = new Api("tok", async () => Response.json({}));
    // @ts-expect-error BoardPage's `api` has no `submit`.
    expect([widened, typeof api.submit]).toEqual([true, "function"]); // only the object behind it has one
  });

  it("has no New button or creation form: creating is the Create page's (P15.25)", async () => {
    const creating: BoardView = {
      ...BOARD,
      actions: ["initiative.created"],
      initiatives: BOARD.initiatives.map((i) => ({ ...i, actions: ["task.created"] })),
    };
    for (const view of ["board", "initiatives", "queue"] as const) {
      const { calls } = show({ [TEAM]: { ...creating, queue: QUEUE } }, { view });
      await vi.waitFor(() => expect(document.querySelector("section.team")).not.toBeNull());
      expect(screen.queryByRole("button", { name: /New task|Close the new task form/ })).toBeNull();
      expect(screen.queryByTestId("new-task")).toBeNull();
      expect(screen.queryByTestId("new-initiative")).toBeNull();
      if (view === "board") {
        expect(within(screen.getByTestId("toolbar")).queryAllByRole("button")).toEqual([]);
      }
      expect(calls.filter((c) => c.method === "POST")).toEqual([]);
      cleanup();
    }
  });

  it("gives a state core adds later a column of its own, after the known ones", async () => {
    const later = { ...BOARD, initiatives: [{ ...BOARD.initiatives[1]!, tasks: [task({ id: NEXT, title: "Gates", state: "parked" })] }] };
    show({ [TEAM]: later });
    await screen.findByTestId("board");
    const states = screen.getAllByTestId("column").map((c) => c.dataset.state);
    expect(states.slice(-2)).toEqual(["cancelled", "parked"]);
    expect(titles("parked")).toEqual(["Gates"]);
  });

  it("names a next step in every empty state (P15.24)", async () => {
    // No team on this computer: Get started creates one.
    show({});
    await screen.findByTestId("empty");
    expect(screen.getByTestId("empty").textContent).toBe("This computer is in no project yet.");
    const start = within(screen.getByTestId("empty-next")).getByRole("link");
    expect([start.textContent, start.getAttribute("href")]).toEqual(["Create your organization and its first project in Get started.", "/start"]);
    cleanup();

    // No initiative: create one when the viewer may, else who will.
    show({ [TEAM]: { at: null, initiatives: [], actions: ["initiative.created"] } });
    expect((await screen.findByTestId("empty")).textContent).toBe("No initiative yet. Create one with Create, at the top of the sidebar.");
    cleanup();

    // Initiatives without a task, no filter: create the first task, or wait for one.
    const bare = (actions: string[]): BoardView => ({
      at: null,
      initiatives: [{ ...BOARD.initiatives[0]!, tasks: [], actions }],
    });
    show({ [TEAM]: bare(["task.created"]) });
    expect((await screen.findByTestId("no-tasks")).textContent).toBe("No task yet.");
    expect(screen.getByTestId("empty-next").textContent).toBe("Create the first one with Create, at the top of the sidebar.");
    expect(screen.queryByTestId("no-match")).toBeNull();
    cleanup();
    show({ [TEAM]: bare([]) }, { locale: "es" });
    expect((await screen.findByTestId("no-tasks")).textContent).toBe("Todavía no hay tareas.");
    expect(screen.getByTestId("empty-next").textContent).toBe(
      "Las tareas aparecen aquí cuando un dev o un decider del proyecto crea una.",
    );
  });

  it("says what failed when the node does not answer", async () => {
    show({ [TEAM]: Response.json({ detail: "team tm_acme is not on this node" }, { status: 404 }) });
    expect((await screen.findByTestId("message")).textContent).toContain("team tm_acme is not on this node");
  });

  it("speaks Spanish and Brazilian Portuguese", async () => {
    show({ [TEAM]: BOARD }, { locale: "es" });
    await screen.findByTestId("board");
    expect(screen.getByRole("heading", { level: 1, name: "Tablero" })).toBeTruthy();
    expect(screen.getAllByTestId("column").map((c) => c.querySelector("h3")?.firstChild?.textContent?.trim())).toEqual([
      "Abierta",
      "En curso",
      "Bloqueada",
      "En revisión",
      "Hecha",
      "Desplegada",
      "Cancelada",
    ]);
    const blocked = within(column("blocked")).getByTestId("card-blocked");
    expect([blocked.textContent, blocked.getAttribute("title")]).toEqual(["Bloqueada por 2", "Espera a Inbox view, Gates"]);
    expect(screen.getByRole("combobox", { name: "Responsable" })).toBeTruthy();
    cleanup();
    show({ [TEAM]: BOARD }, { locale: "pt-BR" });
    await screen.findByTestId("board");
    expect(screen.getByRole("combobox", { name: "Iniciativa" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Todas as iniciativas" })).toBeTruthy();
    expect(screen.getByRole("combobox", { name: "Agrupar por" })).toBeTruthy();
  });
});

describe("one project at a time (P15.25)", () => {
  const OTHER = "tm_other";
  const OTHER_BOARD: BoardView = {
    at: null,
    initiatives: [{ id: id("3"), title: "Payments", state: "open", priority: 1, repos: [], tasks: [task({ id: id("6"), title: "Retries", state: "open" })] }],
  };
  const boards = () => ({ [TEAM]: BOARD, [OTHER]: OTHER_BOARD });
  const picker = () => within(screen.getByTestId("project")).getByRole("combobox", { name: "Project" }) as HTMLSelectElement;

  it("renders the board of one project only, the node's first by default", async () => {
    const { calls } = show(boards());
    await screen.findByTestId("board");
    expect(document.querySelectorAll("section.team")).toHaveLength(1);
    expect(document.querySelector<HTMLElement>("section.team")?.dataset.team).toBe(TEAM);
    expect(shownTitles()).toContain("Inbox view");
    expect(shownTitles()).not.toContain("Retries");
    expect(picker().value).toBe(TEAM);
    expect([...picker().options].map((o) => o.value)).toEqual([TEAM, OTHER]);
    // Only the project shown is read; the others' members views give their names.
    expect(reads(calls)).toEqual(["GET /api", `GET /api/t/${TEAM}/board`]);
  });

  it("switches project with the selector, keeps it in the address and remembers it", async () => {
    const { replace } = show(boards(), { search: `?initiative=${encodeURIComponent(PHASE4)}&q=re` });
    await screen.findByTestId("board");
    fireEvent.change(picker(), { target: { value: OTHER } });
    await vi.waitFor(() => expect(shownTitles()).toEqual(["Retries"]));
    expect(document.querySelector<HTMLElement>("section.team")?.dataset.team).toBe(OTHER);
    // The initiative filter belonged to the other project; the text stays.
    expect(replace).toHaveBeenLastCalledWith(`/board?project=${OTHER}&q=re`);
    expect(window.localStorage.getItem("agatha.project")).toBe(OTHER);
    cleanup();

    // Opened again with no project in the address: the one chosen last.
    show(boards());
    await vi.waitFor(() => expect(shownTitles()).toEqual(["Retries"]));
    expect(picker().value).toBe(OTHER);
  });

  it("honours ?project= over the remembered one, and ignores a project the node does not hold", async () => {
    window.localStorage.setItem("agatha.project", TEAM);
    show(boards(), { search: `?project=${OTHER}` });
    await vi.waitFor(() => expect(shownTitles()).toEqual(["Retries"]));
    // A shared link is a choice too.
    expect(window.localStorage.getItem("agatha.project")).toBe(OTHER);
    cleanup();
    show(boards(), { search: "?project=tm_unknown" });
    await screen.findByTestId("board");
    expect(picker().value).toBe(OTHER);
  });

  it("links a card back to the project it was opened from", async () => {
    show(boards(), { search: `?project=${OTHER}` });
    await vi.waitFor(() => expect(shownTitles()).toEqual(["Retries"]));
    const href = screen.getByRole("link", { name: "Retries" }).getAttribute("href") ?? "";
    expect(new URL(href, "http://x").searchParams.get("from")).toBe(`/board?project=${OTHER}`);
  });

  it("shows the name without a dropdown when the node holds one project", async () => {
    const { replace } = show({ [TEAM]: BOARD });
    await screen.findByTestId("board");
    const project = screen.getByTestId("project");
    expect(within(project).queryByRole("combobox")).toBeNull();
    await vi.waitFor(() => expect(project.textContent).toBe("Project Acme API"));
    // Its links do not name it.
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), { target: { value: "x" } });
    expect(replace).toHaveBeenLastCalledWith("/board?q=x");
  });

  it("never offers an organization log as a project, nor picks one by default", async () => {
    window.localStorage.setItem("agatha.project", "org_acme");
    show(boards(), { organizations: ["org_acme"], search: "?project=org_acme" });
    await screen.findByTestId("board");
    expect([...picker().options].map((o) => o.value)).toEqual([TEAM, OTHER]);
    expect(picker().value).toBe(TEAM);
    expect(document.querySelector<HTMLElement>("section.team")?.dataset.team).toBe(TEAM);
    cleanup();
    // With one project beside the organization, the project's name alone.
    show({ [TEAM]: BOARD }, { organizations: ["org_acme"] });
    await screen.findByTestId("board");
    expect(within(screen.getByTestId("project")).queryByRole("combobox")).toBeNull();
  });

  it("names the projects in the selector, in the page's header row, with the ids in Technical details", async () => {
    show(boards());
    await screen.findByTestId("board");
    await vi.waitFor(() => expect([...picker().options].map((o) => o.textContent)).toEqual(["Acme API", "Other project"]));
    // At the top left, in line with the page's title.
    const head = screen.getByRole("heading", { level: 1, name: "Board" }).parentElement!;
    expect(head.firstElementChild).toBe(screen.getByTestId("project"));
    expect(screen.getByTestId("project").textContent).not.toContain(TEAM);
    const technical = screen.getByTestId("technical");
    expect(technical.textContent).toContain("Project id");
    expect(technical.textContent).toContain(TEAM);
  });

  it("works when the browser blocks storage", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    show(boards());
    await screen.findByTestId("board");
    fireEvent.change(picker(), { target: { value: OTHER } });
    await vi.waitFor(() => expect(shownTitles()).toEqual(["Retries"]));
  });

  it("Next and queue and Initiatives follow the selected project", async () => {
    const queued = { ...OTHER_BOARD, queue: { ...QUEUE, confirmed: [{ id: id("6"), title: "Retries", state: "open" }] } };
    show({ [TEAM]: { ...BOARD, queue: QUEUE }, [OTHER]: queued }, { view: "queue", search: `?view=queue&project=${OTHER}` });
    expect((await screen.findByTestId("next")).textContent).toContain("Retries");
    cleanup();
    const { replace } = show(boards(), { view: "initiatives", search: "?view=initiatives" });
    await screen.findByTestId("initiatives");
    fireEvent.change(picker(), { target: { value: OTHER } });
    await vi.waitFor(() =>
      expect(screen.getAllByTestId("initiative").map((li) => li.querySelector("strong")?.textContent)).toEqual(["Payments"]),
    );
    expect(replace).toHaveBeenLastCalledWith(`/board?view=initiatives&project=${OTHER}`);
  });
});

describe("Next and queue (P15.17, P15.18)", () => {
  it("reorders the viewer's queue proposal into a queue.confirmed draft, moving no task", async () => {
    const proposal = id("6");
    const queued = { person: "p_luis", proposal, confirmed: [] };
    const tasks = [
      { id: OPEN, title: "Inbox view", state: "open" },
      { id: WORKING, title: "Task view", state: "in_progress" },
      { id: NEXT, title: "Gates", state: "open" },
    ];
    const { calls, navigate, clock } = show({ [TEAM]: { ...BOARD, queue: { ...queued, tasks } } }, { view: "queue" });
    const queue = await screen.findByTestId("queue");
    const order = () => within(queue).getAllByTestId("queued").map((li) => li.querySelector(".queue-title")?.textContent);
    expect(order()).toEqual(["Inbox view", "Task view", "Gates"]);

    // Drag Gates to the top, then move Inbox view down with its arrow.
    const [first, , last] = within(queue).getAllByTestId("queued");
    const dataTransfer = { setData: () => undefined, getData: () => "", dropEffect: "move", effectAllowed: "all" };
    fireEvent.dragStart(last!, { dataTransfer });
    fireEvent.dragOver(first!, { dataTransfer });
    fireEvent.drop(first!, { dataTransfer });
    expect(order()).toEqual(["Gates", "Inbox view", "Task view"]);
    fireEvent.click(within(queue).getByRole("button", { name: "Move Inbox view down" }));
    expect(order()).toEqual(["Gates", "Task view", "Inbox view"]);
    expect((within(queue).getByRole("button", { name: "Move Gates up" }) as HTMLButtonElement).disabled).toBe(true);
    // The page reloads when the person comes back to the tab; the order not yet confirmed stays.
    clock.ms += 30_000;
    document.dispatchEvent(new Event("visibilitychange"));
    await vi.waitFor(() => expect(calls.filter((c) => c.path === `/api/t/${TEAM}/board`)).toHaveLength(2));
    expect(order()).toEqual(["Gates", "Task view", "Inbox view"]);

    fireEvent.click(within(queue).getByRole("button", { name: "Confirm this order" }));
    await vi.waitFor(() => expect(navigate).toHaveBeenCalled());
    const posted = calls.filter((c) => c.method === "POST");
    expect(posted).toEqual([
      {
        method: "POST",
        path: `/api/t/${TEAM}/drafts`,
        body: { type: "queue.confirmed", data: { proposal, tasks: [NEXT, WORKING, OPEN] } },
      },
    ]);
    expect(navigate).toHaveBeenCalledWith("/sign?draft=77777777&back=%2Fboard%3Fview%3Dqueue");
  });

  it("shows the next task with the whole confirmed queue open, read-only, and no columns", async () => {
    show({ [TEAM]: { ...BOARD, queue: QUEUE } }, { view: "queue" });
    expect(await screen.findByRole("heading", { level: 1, name: "Next and queue" })).toBeTruthy();
    const section = await screen.findByTestId("queue");
    expect(within(section).queryAllByRole("button")).toEqual([]);
    expect(within(section).getByTestId("next").textContent).toBe("Next for you: Inbox view Open");
    expect(section.querySelectorAll("[draggable]")).toHaveLength(0);
    expect(within(within(section).getByTestId("next")).getByRole("link", { name: "Inbox view" }).getAttribute("href")).toBe(
      `/t/${TEAM}/tasks/sha256%3A${"a".repeat(64)}?from=%2Fboard%3Fview%3Dqueue`,
    );
    expect((section.querySelector("details") as HTMLDetailsElement).open).toBe(true);
    expect(within(section).getByTestId("confirmed-queue").querySelectorAll("li")).toHaveLength(2);
    expect(screen.queryByTestId("board")).toBeNull();
    expect(screen.queryByTestId("toolbar")).toBeNull();
    cleanup();
    show({ [TEAM]: { ...BOARD, queue: { ...QUEUE, confirmed: [] } } }, { locale: "es", view: "queue" });
    expect((await screen.findByTestId("queue")).textContent).toContain("Aún no tienes cola");
  });

  it("lists every initiative unfolded in Initiatives, and no columns", async () => {
    show({ [TEAM]: { ...BOARD, queue: QUEUE } }, { view: "initiatives" });
    expect(await screen.findByRole("heading", { level: 1, name: "Initiatives" })).toBeTruthy();
    const list = await screen.findByTestId("initiatives");
    const initiatives = within(list).getAllByTestId("initiative");
    expect(initiatives.map((i) => [i.querySelector("strong")?.textContent, i.dataset.state])).toEqual([
      ["Phase 4", "in_progress"],
      ["Phase 5", "open"],
    ]);
    expect(within(initiatives[1]!).getByText("Tasks: 1 · Priority high")).toBeTruthy();
    expect(initiatives.map((i) => within(i).getByRole("link").getAttribute("href"))).toEqual([
      `/t/${TEAM}/initiatives/${encodeURIComponent(PHASE4)}`,
      `/t/${TEAM}/initiatives/${encodeURIComponent(PHASE5)}`,
    ]);
    expect(screen.queryByTestId("board")).toBeNull();
    expect(screen.queryByTestId("queue")).toBeNull();
  });
});

describe("the phone layout (P15.18)", () => {
  // 32 tasks, so a column is longer than a phone's screen.
  const MANY: BoardView = {
    ...BOARD,
    initiatives: [
      {
        ...BOARD.initiatives[0]!,
        tasks: [
          ...BOARD.initiatives[0]!.tasks,
          ...Array.from({ length: 24 }, (_, n) => task({ id: id(String.fromCharCode(103 + n)), title: `Open ${n}`, state: "open" })),
        ],
      },
      BOARD.initiatives[1]!,
    ],
  };

  it("shows one column at a time, with a tab per state and its count", async () => {
    show({ [TEAM]: MANY }, { phone: true });
    const board = await screen.findByTestId("board");
    const tabs = within(board).getAllByRole("tab");
    expect(tabs.map((tab) => tab.textContent)).toEqual([
      "Open 26",
      "In progress 1",
      "Blocked 1",
      "In review 1",
      "Done 1",
      "Deployed 1",
      "Cancelled 1",
    ]);
    expect(within(board).getByRole("tablist", { name: "States" })).toBeTruthy();
    // One column, the first with tasks, in its own scroll container.
    const [only, ...others] = within(board).getAllByTestId("column");
    expect(others).toEqual([]);
    expect(only!.dataset.state).toBe("open");
    expect(only!.getAttribute("role")).toBe("tabpanel");
    expect(only!.getAttribute("aria-labelledby")).toBe(tabs[0]!.id);
    expect(tabs[0]!.getAttribute("aria-selected")).toBe("true");
    expect(within(only!).getAllByTestId("column-scroll")).toHaveLength(1);
    expect(within(only!).getAllByTestId("card")).toHaveLength(26);

    fireEvent.click(tabs[3]!);
    expect(within(board).getByTestId("column").dataset.state).toBe("in_review");
    expect(tabs[3]!.getAttribute("aria-selected")).toBe("true");
    // The arrow keys move between tabs.
    fireEvent.keyDown(tabs[3]!, { key: "ArrowRight" });
    expect(within(board).getByTestId("column").dataset.state).toBe("done");
  });

  it("changes column with a swipe sideways", async () => {
    show({ [TEAM]: MANY }, { phone: true });
    const board = await screen.findByTestId("board");
    const panel = board.querySelector(".phone-panel")!;
    const swipe = (from: number, to: number) => {
      fireEvent.touchStart(panel, { touches: [{ clientX: from }] });
      fireEvent.touchEnd(panel, { changedTouches: [{ clientX: to }] });
    };
    swipe(300, 100);
    expect(within(board).getByTestId("column").dataset.state).toBe("in_progress");
    swipe(300, 100);
    expect(within(board).getByTestId("column").dataset.state).toBe("blocked");
    swipe(100, 300);
    expect(within(board).getByTestId("column").dataset.state).toBe("in_progress");
    // A small move is not a swipe.
    swipe(100, 130);
    expect(within(board).getByTestId("column").dataset.state).toBe("in_progress");
  });

  it("filters and groups on a phone too: the counts follow, lanes become headings in the column", async () => {
    show({ [TEAM]: MANY }, { phone: true, search: "?q=open%201&group=initiative" });
    const board = await screen.findByTestId("board");
    expect(within(board).getAllByRole("tab")[0]!.textContent).toBe("Open 11");
    expect(within(board).getByTestId("column").querySelector(".lane-title")?.textContent).toBe("Phase 4 11");
  });
});
