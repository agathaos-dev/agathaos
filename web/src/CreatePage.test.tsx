// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type BoardView, type DraftSummary, type NodeInfo } from "./api";
import { CreatePage, mayCreate } from "./CreatePage";
import { translator } from "./i18n";

const TEAM = "tm_acme";
const OTHER = "tm_other";
const id = (c: string) => `sha256:${c.repeat(64)}`;
const PHASE4 = id("1");
const PHASE5 = id("2");
const BACKOFF = { id: id("5"), subject: "Backoff", state: "signed" };
const GATES = { id: id("4"), subject: "Gate rules", state: "proposed" };

const CREATING: BoardView = {
  at: null,
  actions: ["initiative.created"],
  initiatives: [
    { id: PHASE4, title: "Phase 4", state: "in_progress", priority: 1, repos: [], tasks: [], actions: ["task.created"], decisions: [BACKOFF] },
    { id: PHASE5, title: "Phase 5", state: "open", priority: 2, repos: [], tasks: [], actions: ["task.created"], decisions: [GATES, BACKOFF] },
  ],
};
const READ_ONLY: BoardView = { at: null, actions: [], initiatives: [{ ...CREATING.initiatives[0]!, actions: [] }] };

interface Call {
  method: string;
  path: string;
  body?: unknown;
}

function draftOf(type: string, data: Record<string, unknown>): DraftSummary {
  return { id: id("7"), short: "77777777", team: TEAM, type, person: "p_luis", data, context: {}, blocked_by: [], ready: true, created_ms: 0 };
}

function show(boards: Record<string, BoardView>, options: { locale?: "en" | "es" | "pt-BR"; search?: string } = {}) {
  const calls: Call[] = [];
  const info: NodeInfo = { node: "n_luis_mac", version: "0", teams: Object.keys(boards), persons: {}, web: true };
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    if (path === "/api") {
      return Response.json(info);
    }
    const drafts = /^\/api\/t\/([^/]+)\/drafts$/.exec(path);
    if (drafts !== null && method === "POST") {
      return Response.json({ draft: draftOf(body.type, body.data) }, { status: 201 });
    }
    const team = /^\/api\/t\/([^/]+)\/board$/.exec(path)?.[1];
    const board = team === undefined ? undefined : boards[decodeURIComponent(team)];
    if (board !== undefined) {
      return Response.json(board);
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  const navigate = vi.fn<(url: string) => void>();
  const replace = vi.fn<(url: string) => void>();
  const locale = options.locale ?? "en";
  render(<CreatePage api={api} locale={locale} t={translator(locale)} search={options.search ?? ""} navigate={navigate} replace={replace} />);
  return { calls, navigate, replace };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  window.localStorage.clear();
});

describe("the Create page (P15.25)", () => {
  it("explains each kind in one line: the initiative is the why, the task the what", async () => {
    show({ [TEAM]: CREATING });
    const kinds = await screen.findByTestId("create-kind");
    expect(within(kinds).getByRole("radio", { name: /^Task/ })).toBeTruthy();
    expect(screen.getByTestId("hint-task").textContent?.trim()).toBe(
      "The what: the unit a person or an agent takes, with its sessions, pull requests, evidence and a place in a queue.",
    );
    expect(screen.getByTestId("hint-initiative").textContent?.trim()).toBe(
      "The why: a goal with a brief that groups tasks and scopes roles and decisions.",
    );
    // The task form is open first, unfolded.
    expect(screen.getByTestId("new-task").tagName).toBe("DIV");
    expect(screen.queryByTestId("new-initiative")).toBeNull();
  });

  it("creates a task: project first, then the initiative, signed on the Sign page", async () => {
    const { calls, navigate } = show({ [OTHER]: READ_ONLY, [TEAM]: CREATING }, { search: `?project=${TEAM}` });
    const form = within(await screen.findByTestId("new-task"));
    expect((screen.getByRole("combobox", { name: "Project" }) as HTMLSelectElement).value).toBe(TEAM);
    const initiative = form.getByRole("combobox", { name: "Initiative" }) as HTMLSelectElement;
    expect([...initiative.options].map((o) => o.textContent)).toEqual(["Phase 4", "Phase 5"]);
    fireEvent.change(initiative, { target: { value: PHASE5 } });
    expect(form.getAllByRole("checkbox").map((c) => c.parentElement?.textContent?.trim())).toEqual(["Gate rules", "Backoff"]);
    fireEvent.click(form.getByRole("checkbox", { name: "Gate rules" }));
    fireEvent.click(form.getByRole("checkbox", { name: "Backoff" }));
    // Another initiative: only the decisions in its scope are sent.
    fireEvent.change(initiative, { target: { value: PHASE4 } });
    expect(form.getAllByRole("checkbox").map((c) => c.parentElement?.textContent?.trim())).toEqual(["Backoff"]);
    const save = form.getByRole("button", { name: "Draft the task" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(form.getByRole("textbox", { name: "Title" }), { target: { value: "Retries" } });
    fireEvent.click(save);
    await vi.waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(calls.filter((c) => c.method === "POST").map((c) => [c.path, c.body])).toEqual([
      [`/api/t/${TEAM}/drafts`, { type: "task.created", data: { initiative: PHASE4, title: "Retries", implements: [BACKOFF.id] } }],
    ]);
    expect(navigate).toHaveBeenCalledWith("/sign?draft=77777777&back=%2Fboard");
  });

  it("creates an initiative, and drafts its brief on it to sign both in one batch", async () => {
    const { calls, navigate } = show({ [TEAM]: CREATING });
    fireEvent.click(await screen.findByRole("radio", { name: /^Initiative/ }));
    const form = within(screen.getByTestId("new-initiative"));
    expect(screen.queryByTestId("new-task")).toBeNull();
    fireEvent.change(form.getByRole("textbox", { name: "Title" }), { target: { value: "Payments" } });
    fireEvent.change(form.getByRole("textbox", { name: "Repositories (host/path, one per line)" }), {
      target: { value: "github.com/acme/pay\n github.com/acme/web, " },
    });
    fireEvent.change(form.getByRole("textbox", { name: "Priority" }), { target: { value: "2" } });
    fireEvent.click(form.getByRole("button", { name: "Draft the initiative" }));
    await vi.waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=77777777&back=%2Fboard%3Fview%3Dinitiatives"));
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([
      { type: "initiative.created", data: { title: "Payments", repos: ["github.com/acme/pay", "github.com/acme/web"], priority: 2 } },
    ]);
    cleanup();

    // With no initiative yet, a task cannot be made: the initiative comes first.
    const second = show({ [TEAM]: { at: null, initiatives: [], actions: ["initiative.created"] } }, { locale: "pt-BR" });
    const task = (await screen.findByRole("radio", { name: /^Tarefa/ })) as HTMLInputElement;
    expect(task.disabled).toBe(true);
    expect((screen.getByRole("radio", { name: /^Iniciativa/ }) as HTMLInputElement).checked).toBe(true);
    const again = within(screen.getByTestId("new-initiative"));
    fireEvent.change(again.getByRole("textbox", { name: "Título" }), { target: { value: "Payments" } });
    fireEvent.change(again.getByRole("textbox", { name: "Prioridade" }), { target: { value: "high" } });
    const brief = again.getAllByRole("textbox").at(-1)!;
    fireEvent.change(brief, { target: { value: "Take payments." } });
    fireEvent.click(again.getByRole("button", { name: "Criar o rascunho da iniciativa" }));
    await vi.waitFor(() => expect(second.navigate).toHaveBeenCalled());
    expect(second.calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([
      { type: "initiative.created", data: { title: "Payments", repos: [], priority: "high" } },
      { type: "initiative.updated", data: { initiative: id("7"), changes: {} }, brief: "Take payments." },
    ]);
  });

  it("switches project, remembers it, and says when the viewer cannot create there", async () => {
    const { replace } = show({ [TEAM]: CREATING, [OTHER]: READ_ONLY });
    await screen.findByTestId("new-task");
    fireEvent.change(screen.getByRole("combobox", { name: "Project" }), { target: { value: OTHER } });
    expect((await screen.findByTestId("cannot-create")).textContent).toBe(
      "You cannot create in this project. Its devs and deciders create its tasks and initiatives.",
    );
    expect(screen.queryByTestId("new-task")).toBeNull();
    expect(replace).toHaveBeenLastCalledWith(`/create?project=${OTHER}`);
    expect(window.localStorage.getItem("agatha.project")).toBe(OTHER);
  });

  it("speaks Spanish", async () => {
    show({ [TEAM]: CREATING }, { locale: "es" });
    expect(await screen.findByRole("heading", { level: 1, name: "Crear" })).toBeTruthy();
    expect(await screen.findByRole("radio", { name: /^Tarea/ })).toBeTruthy();
    expect(screen.getByTestId("hint-initiative").textContent?.trim()).toBe(
      "El porqué: un objetivo con un brief que agrupa tareas y delimita roles y decisiones.",
    );
  });

  it("says who may create from core's actions", () => {
    expect(mayCreate(CREATING)).toBe(true);
    expect(mayCreate(READ_ONLY)).toBe(false);
    expect(mayCreate({ at: null, initiatives: [], actions: ["initiative.created"] })).toBe(true);
    expect(mayCreate({ ...READ_ONLY, initiatives: [{ ...READ_ONLY.initiatives[0]!, actions: ["task.created"] }] })).toBe(true);
  });
});
