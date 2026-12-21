// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type DraftSummary, type InitiativeView } from "./api";
import { translator } from "./i18n";
import { InitiativePage } from "./InitiativePage";

const TEAM = "tm_acme";
const id = (c: string) => `sha256:${c.repeat(64)}`;
const INITIATIVE = id("1");
const TASK = id("a");
const OTHER = id("b");
const MS = 1792569600000;
const LUIS = { kind: "person", person: "p_luis" };
const PATH = `/t/${TEAM}/initiatives/${encodeURIComponent(INITIATIVE)}`;
const BRIEF = "# Goal\n\nThe future of the work lives in **Agatha**.";

const VIEW: InitiativeView = {
  id: INITIATIVE,
  initiative: { title: "Phase 6", state: "in_progress", priority: 1, repos: ["github.com/acme/api"] },
  brief: { state: "available", text: BRIEF, event: id("e"), by: LUIS, ms: MS },
  tasks: [
    { id: TASK, title: "Briefs in the web", state: "in_progress" },
    { id: OTHER, title: "Shortcut", state: "open" },
  ],
  person: "p_luis",
  actions: ["initiative.updated"],
  decisions: [],
  drafts: [],
};

interface Call {
  method: string;
  path: string;
  body: unknown;
}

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

function show(view: InitiativeView | Response, locale: "en" | "es" | "pt-BR" = "en") {
  const calls: Call[] = [];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    if (path === `/api/t/${TEAM}/initiatives/${encodeURIComponent(INITIATIVE)}` && method === "GET") {
      return view instanceof Response ? view : Response.json(view);
    }
    if (path === `/api/t/${TEAM}/drafts` && method === "POST") {
      return Response.json({ draft: draftOf(body.type, body.data) }, { status: 201 });
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  const navigate = vi.fn<(url: string) => void>();
  render(
    <InitiativePage api={api} team={TEAM} id={INITIATIVE} locale={locale} t={translator(locale)} navigate={navigate} />,
  );
  return { calls, navigate };
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("initiative page", () => {
  it("shows the initiative, its brief with who wrote it, and its tasks", async () => {
    show(VIEW);
    expect((await screen.findByTestId("state")).textContent).toBe("In progress");
    expect(screen.getByRole("heading", { level: 1, name: "Phase 6" })).toBeTruthy();
    expect(screen.getByText("github.com/acme/api")).toBeTruthy();
    const brief = within(screen.getByTestId("brief"));
    expect(brief.getByRole("heading", { level: 3, name: "Goal" })).toBeTruthy();
    expect(brief.getByText("Agatha").tagName).toBe("STRONG");
    expect(brief.getByText(/^Written by p_luis · /)).toBeTruthy();
    const tasks = within(screen.getByTestId("tasks"));
    expect(tasks.getAllByRole("link").map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Briefs in the web", `/t/${TEAM}/tasks/${encodeURIComponent(TASK)}`],
      ["Shortcut", `/t/${TEAM}/tasks/${encodeURIComponent(OTHER)}`],
    ]);
  });

  it("drafts a new brief, signed on the Sign page with a way back", async () => {
    const { calls, navigate } = show(VIEW);
    await screen.findByTestId("state");
    const form = within(screen.getByTestId("edit-initiative"));
    const save = form.getByRole("button", { name: "Draft the new brief" }) as HTMLButtonElement;
    const text = form.getByRole("textbox", { name: "Brief (Markdown)" }) as HTMLTextAreaElement;
    expect([text.value, save.disabled]).toEqual([BRIEF, true]);
    fireEvent.change(text, { target: { value: "  " } });
    expect(save.disabled).toBe(true);
    fireEvent.change(text, { target: { value: `${BRIEF}\n\n## Waves` } });
    fireEvent.click(save);
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([
      { type: "initiative.updated", data: { initiative: INITIATIVE, changes: {} }, brief: `${BRIEF}\n\n## Waves` },
    ]);
    const [url] = navigate.mock.calls[0] as [string];
    const params = new URL(url, "http://localhost").searchParams;
    expect([url.startsWith("/sign?"), params.get("draft"), params.get("back")]).toEqual([true, "ffffffff", PATH]);
  });

  it("points to a waiting draft, and offers nothing to a person who may not edit", async () => {
    show({ ...VIEW, drafts: [{ id: id("f"), short: "ffffffff", type: "initiative.updated" }] });
    await screen.findByTestId("state");
    expect(screen.queryByTestId("edit-initiative")).toBeNull();
    const link = screen.getByRole("link", { name: "Sign it" }).getAttribute("href") ?? "";
    expect(new URL(link, "http://localhost").searchParams.get("back")).toBe(PATH);
    cleanup();
    show({ ...VIEW, brief: { state: "none" }, tasks: [], actions: [] });
    await screen.findByTestId("state");
    expect(screen.getByTestId("brief").textContent).toBe("No brief yet.");
    expect(screen.getByText("No task yet.")).toBeTruthy();
    expect(screen.getByText("Only deciders of this initiative can change its brief.")).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("creates a task in the initiative for a dev, with its brief and decisions", async () => {
    const decision = id("d");
    const { calls, navigate } = show({
      ...VIEW,
      actions: ["task.created"],
      decisions: [{ id: decision, subject: "Backoff", state: "signed" }],
    });
    await screen.findByTestId("state");
    expect(screen.queryByTestId("edit-initiative")).toBeNull();
    const form = within(screen.getByTestId("new-task"));
    expect(form.queryByRole("combobox")).toBeNull(); // the initiative is this one
    const save = form.getByRole("button", { name: "Draft the task" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(form.getByRole("textbox", { name: "Title" }), { target: { value: " Retries " } });
    fireEvent.click(form.getByRole("checkbox", { name: "Backoff" }));
    fireEvent.change(form.getByRole("textbox", { name: "Brief (Markdown)" }), { target: { value: BRIEF } });
    fireEvent.click(save);
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(calls.filter((c) => c.method === "POST").map((c) => c.body)).toEqual([
      { type: "task.created", data: { initiative: INITIATIVE, title: "Retries", implements: [decision] }, brief: BRIEF },
    ]);
    const params = new URL(navigate.mock.calls[0]![0], "http://localhost").searchParams;
    expect([params.get("draft"), params.get("back")]).toEqual(["ffffffff", PATH]);
  });

  it("translates the page", async () => {
    show(VIEW, "es");
    expect((await screen.findByTestId("state")).textContent).toBe("En curso");
    expect(screen.getByRole("heading", { level: 2, name: "Tareas" })).toBeTruthy();
    expect(screen.getByText("Editar el brief")).toBeTruthy();
    cleanup();
    show({ ...VIEW, actions: ["task.created"] }, "es");
    expect(await screen.findByText("Nueva tarea")).toBeTruthy();
    cleanup();
    show(VIEW, "pt-BR");
    await screen.findByTestId("state");
    expect(screen.getByText("Editar o brief")).toBeTruthy();
  });

  it("shows the node's answer when the initiative cannot be read", async () => {
    show(Response.json({ detail: `no initiative ${INITIATIVE}` }, { status: 404 }));
    expect((await screen.findByTestId("message")).textContent).toContain(`no initiative ${INITIATIVE}`);
  });
});
