// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type ClickUpStatus, type ClickUpTask, type DraftSummary } from "./api";
import { ClickUpSettings } from "./ClickUpSettings";
import { NO_FILTERS, allSelected, importable, tasksQuery, toggleAll, toggleTask } from "./clickup";
import { translator } from "./i18n";

const TEAM = "tm_acme";
const PHASE = `sha256:${"1".repeat(64)}`;
const OTHER = `sha256:${"2".repeat(64)}`;

const STATUS: ClickUpStatus = {
  configured: true,
  can_import: true,
  initiatives: [
    { id: PHASE, title: "Phase 4" },
    { id: OTHER, title: "Phase 5" },
  ],
  defaults: {},
  import_max: 32,
  workspaces: [{ id: "9001", name: "Agatha test" }],
};

function task(id: string, name: string, extra: Partial<ClickUpTask> = {}): ClickUpTask {
  return { id, name, status: "to do", closed: false, url: null, tags: [], assignees: [], imported: false, proposed: false, worked: false, ...extra };
}

const TASKS = [
  task("86a1", "Sign in with passkeys", { tags: ["backend"], assignees: ["Ana"] }),
  task("86a2", "Board columns", { imported: true, proposed: true }),
  task("86a4", "Tests for sign-in", { parent: { id: "86a1", name: "Sign in with passkeys" } }),
  task("86a6", "Waiting", { proposed: true }),
  task("86a7", "Scope rewritten", { imported: true, proposed: true, worked: true }),
];

interface Call {
  method: string;
  path: string;
  body?: unknown;
}

function draft(short: string): DraftSummary {
  return { id: `sha256:${short.repeat(8)}`, short, team: TEAM, type: "task.created", person: "p_luis", data: {}, context: {}, blocked_by: [], ready: true, created_ms: 0 };
}

function show(status: ClickUpStatus = STATUS, options: { tasks?: ClickUpTask[]; lastPage?: boolean; locale?: "en" | "es" | "pt-BR" } = {}) {
  const calls: Call[] = [];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    const url = String(path);
    calls.push({ method, path: url, body });
    const base = `/api/t/${TEAM}/clickup`;
    if (url === base) {
      return Response.json(status);
    }
    if (url === `${base}/workspaces/9001`) {
      return Response.json({ spaces: [{ id: "7001", name: "Product" }] });
    }
    if (url === `${base}/spaces/7001`) {
      return Response.json({
        folders: [{ id: "6001", name: "Roadmap", lists: [{ id: "5001", name: "Sprint 1" }] }],
        lists: [{ id: "5002", name: "Inbox" }],
        tags: ["backend", "web"],
      });
    }
    if (url === `${base}/lists/5001`) {
      return Response.json({
        statuses: [{ status: "to do", type: "open" }, { status: "in progress", type: "custom" }],
        members: [{ id: "101", name: "Ana" }],
        default_initiative: OTHER,
        working_status: null,
      });
    }
    if (url === `${base}/lists/5001/working` && method === "PUT") {
      return Response.json({ working_status: body.status });
    }
    if (url.startsWith(`${base}/lists/5001/tasks`)) {
      return Response.json({ tasks: options.tasks ?? TASKS, page: 0, last_page: options.lastPage ?? true });
    }
    if (url === `${base}/import` && method === "POST") {
      return Response.json({ drafts: body.tasks.map((_: string, i: number) => draft(`0000000${i}`)) }, { status: 201 });
    }
    return Response.json({ detail: `unexpected ${method} ${url}` }, { status: 500 });
  });
  const navigate = vi.fn<(url: string) => void>();
  const locale = options.locale ?? "en";
  render(<ClickUpSettings api={api} teams={[TEAM]} t={translator(locale)} navigate={navigate} />);
  return { calls, navigate };
}

async function openList() {
  await vi.waitFor(() => expect((screen.getByRole("combobox", { name: "Space" }) as HTMLSelectElement).value).toBe("7001"));
  const list = (await screen.findByRole("combobox", { name: "List" })) as HTMLSelectElement;
  fireEvent.change(list, { target: { value: "5001" } });
  return within(await screen.findByTestId("clickup-tasks"));
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("the ClickUp picker's rules", () => {
  it("builds the query the node reads", () => {
    expect(tasksQuery(NO_FILTERS, 0)).toBe("");
    expect(tasksQuery({ status: "in progress", tag: "web", assignee: "101", includeClosed: true }, 2)).toBe(
      "?page=2&status=in+progress&tag=web&assignee=101&include_closed=true",
    );
  });

  it("never selects an imported task, and select all takes the shown selectable ones", () => {
    expect(toggleTask([], TASKS[1]!, true)).toEqual([]);
    expect(toggleTask(["x"], TASKS[0]!, true)).toEqual(["x", "86a1"]);
    expect(toggleTask(["x", "86a1"], TASKS[0]!, false)).toEqual(["x"]);
    const all = toggleAll(["x"], TASKS, true);
    expect(all).toEqual(["x", "86a1", "86a4", "86a6"]);
    expect(allSelected(all, TASKS)).toBe(true);
    expect(toggleAll(all, TASKS, false)).toEqual(["x"]);
    expect(allSelected([], [TASKS[1]!])).toBe(false);
    expect(importable([], 32)).toBe(false);
    expect(importable(["a", "b"], 1)).toBe(false);
  });
});

describe("Settings > Integrations > ClickUp", () => {
  it("without a token, shows the command and reads nothing of ClickUp", async () => {
    const { calls } = show({ ...STATUS, configured: false, workspaces: undefined });
    const token = await screen.findByTestId("clickup-token");
    expect(within(token).getByTestId("command").textContent).toContain(`agatha clickup token --team ${TEAM}`);
    expect(calls.map((c) => c.path)).toEqual([`/api/t/${TEAM}/clickup`]);
  });

  it("tells a person without dev that they cannot import, and shows no picker", async () => {
    show({ ...STATUS, can_import: false, initiatives: [], workspaces: undefined });
    expect((await screen.findByTestId("clickup-cannot")).textContent).toContain("dev role");
    expect(screen.queryByTestId("clickup-browser")).toBeNull();
  });

  it("browses Space > Folder > List, folderless lists included; a sole space is chosen at once", async () => {
    show();
    await vi.waitFor(() => expect((screen.getByRole("combobox", { name: "Space" }) as HTMLSelectElement).value).toBe("7001"));
    const list = (await screen.findByRole("combobox", { name: "List" })) as HTMLSelectElement;
    const groups = [...list.querySelectorAll("optgroup")].map((g) => [g.label, [...g.querySelectorAll("option")].map((o) => o.textContent)]);
    expect(groups).toEqual([
      ["Roadmap", ["Sprint 1"]],
      ["Not in a folder", ["Inbox"]],
    ]);
  });

  it("shows each task with its parent, and imported rows disabled", async () => {
    show();
    const table = await openList();
    const rows = table.getAllByTestId("clickup-task");
    expect(rows.map((r) => r.getAttribute("data-id"))).toEqual(["86a1", "86a2", "86a4", "86a6", "86a7"]);
    expect(within(rows[2]!).getByTestId("parent").textContent?.trim()).toBe("Subtask of Sign in with passkeys");
    const imported = within(rows[1]!).getByRole("checkbox") as HTMLInputElement;
    expect(imported.disabled).toBe(true);
    expect(rows[1]!.getAttribute("aria-disabled")).toBe("true");
    expect(within(rows[1]!).getByTestId("imported")).toBeTruthy();
    expect((within(rows[3]!).getByRole("checkbox") as HTMLInputElement).disabled).toBe(false);
    expect(within(rows[3]!).getByTestId("proposed").textContent?.trim()).toBe("Proposed, not signed yet");
    expect(within(rows[1]!).getByTestId("imported").textContent?.trim()).toBe("Imported");
    expect(within(rows[4]!).getByTestId("imported").textContent?.trim()).toBe("Imported, worked in Agatha");
    expect((within(rows[4]!).getByRole("checkbox") as HTMLInputElement).disabled).toBe(true);
  });

  it("filters by status, tag, assignee and closed tasks", async () => {
    const { calls } = show();
    await openList();
    fireEvent.change(screen.getByRole("combobox", { name: "Status" }), { target: { value: "in progress" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Tag" }), { target: { value: "web" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Assignee" }), { target: { value: "101" } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Include closed tasks" }));
    await vi.waitFor(() =>
      expect(calls.at(-1)?.path).toBe(
        `/api/t/${TEAM}/clickup/lists/5001/tasks?status=in+progress&tag=web&assignee=101&include_closed=true`,
      ),
    );
  });

  it("selects all shown but imported ones, imports into the remembered initiative and goes to sign", async () => {
    const { calls, navigate } = show();
    const table = await openList();
    const initiative = screen.getByRole("combobox", { name: "Initiative they go into" }) as HTMLSelectElement;
    await vi.waitFor(() => expect(initiative.value).toBe(OTHER)); // remembered for this list
    const button = screen.getByRole("button", { name: "Import and sign" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.click(table.getByRole("checkbox", { name: "Select all shown" }));
    expect(screen.getByTestId("clickup-selected").textContent).toBe("Selected: 3.");
    fireEvent.click(table.getByRole("checkbox", { name: "Choose Waiting" }));
    fireEvent.change(initiative, { target: { value: PHASE } });
    fireEvent.click(button);
    await vi.waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(calls.filter((c) => c.method === "POST")).toEqual([
      { method: "POST", path: `/api/t/${TEAM}/clickup/import`, body: { list_id: "5001", initiative: PHASE, tasks: ["86a1", "86a4"] } },
    ]);
    expect(navigate).toHaveBeenCalledWith("/sign?draft=00000001&back=%2Fsettings%2Fintegrations");
  });

  it("chooses, per list, the status a worked task gets in ClickUp", async () => {
    const { calls } = show();
    await openList();
    const working = screen.getByRole("combobox", { name: "Status in ClickUp once worked in Agatha" }) as HTMLSelectElement;
    expect(working.value).toBe("");
    expect(Array.from(working.options).map((o) => o.value)).toEqual(["", "to do", "in progress"]);
    fireEvent.change(working, { target: { value: "in progress" } });
    expect(await screen.findByText("Saved for this list.")).toBeTruthy();
    expect(working.value).toBe("in progress");
    fireEvent.change(working, { target: { value: "" } });
    await vi.waitFor(() => expect(calls.filter((c) => c.method === "PUT")).toHaveLength(2));
    expect(calls.filter((c) => c.method === "PUT").map((c) => [c.path, c.body])).toEqual([
      [`/api/t/${TEAM}/clickup/lists/5001/working`, { status: "in progress" }],
      [`/api/t/${TEAM}/clickup/lists/5001/working`, { status: null }],
    ]);
  });

  it("refuses more tasks than one passkey prompt signs", async () => {
    const many = Array.from({ length: 3 }, (_, i) => task(`t${i}`, `Task ${i}`));
    show({ ...STATUS, import_max: 2 }, { tasks: many, lastPage: false });
    const table = await openList();
    fireEvent.click(table.getByRole("checkbox", { name: "Select all shown" }));
    expect(screen.getByTestId("clickup-too-many").textContent).toContain("at most 2 tasks");
    expect((screen.getByRole("button", { name: "Import and sign" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByRole("button", { name: "Next page" })).toBeTruthy();
  });

  it("speaks Spanish and Portuguese", async () => {
    show(STATUS, { locale: "es" });
    expect(await screen.findByRole("combobox", { name: "Espacio" })).toBeTruthy();
    cleanup();
    show(STATUS, { locale: "pt-BR" });
    expect(await screen.findByRole("combobox", { name: "Espaço" })).toBeTruthy();
  });
});
