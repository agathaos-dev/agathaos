// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type DraftSummary, type ShortcutStatus, type ShortcutStory, type ShortcutWorkspace } from "./api";
import { translator } from "./i18n";
import { NO_SHORTCUT_FILTERS, sourceKey, storiesQuery } from "./shortcut";
import { ShortcutSettings } from "./ShortcutSettings";

const TEAM = "tm_acme";
const PHASE = `sha256:${"1".repeat(64)}`;
const OTHER = `sha256:${"2".repeat(64)}`;
const WEB = "5f0a1b2c-0000-4000-8000-000000000002";
const ANA = "6a0b1c2d-0000-4000-8000-0000000000a1";

const STATUS: ShortcutStatus = {
  configured: true,
  can_import: true,
  initiatives: [
    { id: PHASE, title: "Phase 4" },
    { id: OTHER, title: "Phase 5" },
  ],
  defaults: { "epic:500": OTHER },
  import_max: 32,
  workspace: "Agatha test",
};

const WORKSPACE: ShortcutWorkspace = {
  teams: [
    { id: "5f0a1b2c-0000-4000-8000-000000000001", name: "Payments" },
    { id: WEB, name: "Web" },
  ],
  epics: [
    { id: 500, name: "Card retries", done: false },
    { id: 600, name: "Refunds", done: true },
  ],
  iterations: [{ id: 7, name: "Sprint 7", status: "started" }],
  states: [
    { id: 500001, name: "Backlog", type: "unstarted", workflow: "Engineering" },
    { id: 500002, name: "In Development", type: "started", workflow: "Engineering" },
  ],
  labels: ["backend", "web"],
  members: [{ id: ANA, name: "Ana Pérez" }],
};

function story(id: number, name: string, extra: Partial<ShortcutStory> = {}): ShortcutStory {
  return { id, name, url: null, state: 500001, done: false, labels: [], owners: [], epic: 500, imported: false, proposed: false, worked: false, ...extra };
}

const STORIES = [
  story(101, "Retry failed charges", { labels: ["backend"], owners: [ANA] }),
  story(102, "Show retry status", { imported: true, proposed: true, worked: true, state: 500002 }),
  story(103, "Spike: retry rules", { proposed: true }),
];

interface Call {
  method: string;
  path: string;
  body?: unknown;
}

function draft(short: string): DraftSummary {
  return { id: `sha256:${short.repeat(8)}`, short, team: TEAM, type: "task.created", person: "p_luis", data: {}, context: {}, blocked_by: [], ready: true, created_ms: 0 };
}

function show(
  status: ShortcutStatus = STATUS,
  options: { stories?: ShortcutStory[]; next?: string | null; locale?: "en" | "es" | "pt-BR" } = {},
) {
  const calls: Call[] = [];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    const url = String(path);
    calls.push({ method, path: url, body });
    const base = `/api/t/${TEAM}/shortcut`;
    if (url === base) {
      return Response.json(status);
    }
    if (url === `${base}/workspace`) {
      return Response.json(WORKSPACE);
    }
    if (url.startsWith(`${base}/stories?`)) {
      const next = new URL(url, "http://x").searchParams.get("next");
      return Response.json({ stories: options.stories ?? STORIES, next: next === null ? (options.next ?? null) : null });
    }
    if (url === `${base}/import` && method === "POST") {
      return Response.json({ drafts: body.stories.map((_: number, i: number) => draft(`0000000${i}`)) }, { status: 201 });
    }
    return Response.json({ detail: `unexpected ${method} ${url}` }, { status: 500 });
  });
  const navigate = vi.fn<(url: string) => void>();
  render(<ShortcutSettings api={api} teams={[TEAM]} t={translator(options.locale ?? "en")} navigate={navigate} />);
  return { calls, navigate };
}

async function openEpic() {
  fireEvent.change(await screen.findByRole("combobox", { name: "Stories from" }), { target: { value: "epic" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Epic" }), { target: { value: "500" } });
  return within(await screen.findByTestId("shortcut-stories"));
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("the Shortcut picker's query", () => {
  it("builds the query the node reads", () => {
    expect(storiesQuery({ kind: "epic", value: "500" }, NO_SHORTCUT_FILTERS, null)).toBe("?epic=500");
    expect(
      storiesQuery({ kind: "query", value: " board " }, { state: "500002", label: "web", owner: ANA, includeDone: true }, "25"),
    ).toBe(`?query=board&state=500002&label=web&owner=${ANA}&include_done=true&next=25`);
    expect(sourceKey({ kind: "group", value: WEB })).toBe(`group:${WEB}`);
    expect(sourceKey({ kind: "query", value: "x" })).toBe("");
  });
});

describe("Settings > Integrations > Shortcut", () => {
  it("without a token, shows the command and reads nothing of Shortcut", async () => {
    const { calls } = show({ ...STATUS, configured: false, workspace: undefined });
    const token = await screen.findByTestId("shortcut-token");
    expect(within(token).getByTestId("command").textContent).toContain(`agatha shortcut token --team ${TEAM}`);
    expect(calls.map((c) => c.path)).toEqual([`/api/t/${TEAM}/shortcut`]);
  });

  it("names the token's workspace, never the token", async () => {
    show();
    expect((await screen.findByTestId("shortcut-configured")).textContent).toContain("workspace Agatha test");
  });

  it("tells a person without dev that they cannot import, and shows no picker", async () => {
    show({ ...STATUS, can_import: false, initiatives: [], workspace: undefined });
    expect((await screen.findByTestId("shortcut-cannot")).textContent).toContain("dev role");
    expect(screen.queryByTestId("shortcut-browser")).toBeNull();
  });

  it("lists a team's, an epic's or an iteration's stories, imported ones disabled", async () => {
    const { calls } = show();
    const table = await openEpic();
    expect(calls.at(-1)?.path).toBe(`/api/t/${TEAM}/shortcut/stories?epic=500`);
    const rows = table.getAllByTestId("shortcut-story");
    expect(rows.map((r) => r.getAttribute("data-id"))).toEqual(["101", "102", "103"]);
    expect(rows[0]!.textContent).toContain("Ana Pérez");
    expect(rows[1]!.textContent).toContain("In Development");
    expect((within(rows[1]!).getByRole("checkbox") as HTMLInputElement).disabled).toBe(true);
    expect(within(rows[1]!).getByTestId("imported").textContent?.trim()).toBe("Imported, worked in Agatha");
    expect(within(rows[2]!).getByTestId("proposed").textContent?.trim()).toBe("Proposed, not signed yet");
    const epics = [...(screen.getByRole("combobox", { name: "Epic" }) as HTMLSelectElement).options].map((o) => o.textContent);
    expect(epics).toEqual(["Choose…", "Card retries", "Refunds (done)"]);
  });

  it("searches, filters by state, label, owner and done, and pages with the node's token", async () => {
    const { calls } = show(STATUS, { next: "25" });
    fireEvent.change(await screen.findByRole("combobox", { name: "Stories from" }), { target: { value: "query" } });
    fireEvent.change(screen.getByRole("searchbox", { name: "Words to search for" }), { target: { value: "retry" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    await screen.findByTestId("shortcut-stories");
    fireEvent.change(screen.getByRole("combobox", { name: "State" }), { target: { value: "500002" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Label" }), { target: { value: "web" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Owner" }), { target: { value: ANA } });
    fireEvent.click(screen.getByRole("checkbox", { name: "Include done stories" }));
    const path = `/api/t/${TEAM}/shortcut/stories?query=retry&state=500002&label=web&owner=${ANA}&include_done=true`;
    await vi.waitFor(() => expect(calls.at(-1)?.path).toBe(path));
    fireEvent.click(await screen.findByRole("button", { name: "Next page" }));
    await vi.waitFor(() => expect(calls.at(-1)?.path).toBe(`${path}&next=25`));
    const previous = (await screen.findByRole("button", { name: "Previous page" })) as HTMLButtonElement;
    await vi.waitFor(() => expect(previous.disabled).toBe(false));
    fireEvent.click(previous);
    await vi.waitFor(() => expect(screen.getByText("Page 1")).toBeTruthy());
  });

  it("imports the stories chosen into the remembered initiative and goes to sign", async () => {
    const { calls, navigate } = show();
    const table = await openEpic();
    const initiative = screen.getByRole("combobox", { name: "Initiative they go into" }) as HTMLSelectElement;
    await vi.waitFor(() => expect(initiative.value).toBe(OTHER)); // remembered for this epic
    fireEvent.click(table.getByRole("checkbox", { name: "Select all shown" }));
    expect(screen.getByTestId("shortcut-selected").textContent).toBe("Selected: 2.");
    fireEvent.change(initiative, { target: { value: PHASE } });
    fireEvent.click(screen.getByRole("button", { name: "Import and sign" }));
    await vi.waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(calls.filter((c) => c.method === "POST")).toEqual([
      { method: "POST", path: `/api/t/${TEAM}/shortcut/import`, body: { initiative: PHASE, stories: [101, 103], source: "epic:500" } },
    ]);
    expect(navigate).toHaveBeenCalledWith("/sign?draft=00000001&back=%2Fsettings%2Fintegrations");
  });

  it("refuses more stories than one passkey prompt signs", async () => {
    show({ ...STATUS, import_max: 2 }, { stories: [1, 2, 3].map((i) => story(i, `Story ${i}`)) });
    const table = await openEpic();
    fireEvent.click(table.getByRole("checkbox", { name: "Select all shown" }));
    expect(screen.getByTestId("shortcut-too-many").textContent).toContain("at most 2 stories");
    expect((screen.getByRole("button", { name: "Import and sign" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("speaks Spanish and Portuguese", async () => {
    show(STATUS, { locale: "es" });
    expect(await screen.findByRole("combobox", { name: "Historias de" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Épica" })).toBeTruthy();
    cleanup();
    show(STATUS, { locale: "pt-BR" });
    expect(await screen.findByRole("combobox", { name: "Histórias de" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "Iteração" })).toBeTruthy();
  });
});
