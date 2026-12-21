// @vitest-environment happy-dom
// The Progress page draws what core computes: `fixtures/progress.json` is
// `agatha_core.progress` on the log of core/tests/test_progress.py (a test there
// checks the file is core's output).
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Api, type NodeInfo, type ProgressView } from "./api";
import FIXTURE from "./fixtures/progress.json";
import { translator } from "./i18n";
import { ProgressPage } from "./ProgressPage";

const TEAM = "tm_test";
const VIEW = FIXTURE as ProgressView;

function show(view: ProgressView = VIEW, locale: "en" | "es" | "pt-BR" = "en") {
  const asked: string[] = [];
  const info: NodeInfo = { node: "n_server", version: "0", teams: [TEAM], kinds: { [TEAM]: "project" }, persons: {}, web: true };
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    asked.push(`${method} ${path}`);
    if (path === "/api") {
      return Response.json(info);
    }
    if (path === `/api/t/${TEAM}/members`) {
      return Response.json({ team: TEAM, name: "Globex", members: [] });
    }
    if (path.startsWith(`/api/t/${TEAM}/progress?`) && method === "GET") {
      return Response.json(view);
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  render(<ProgressPage api={api} locale={locale} t={translator(locale)} search="" utcOffset={-180} replace={() => undefined} />);
  return asked;
}

afterEach(() => {
  cleanup();
});

describe("progress page", () => {
  it("asks the node for the viewer's days and writes nothing", async () => {
    const asked = show();
    await screen.findByTestId("progress-initiatives");
    expect(asked).toContain(`GET /api/t/${TEAM}/progress?utc_offset=-180`);
    expect(asked.every((call) => call.startsWith("GET "))).toBe(true);
    expect(screen.queryAllByRole("button")).toEqual([]);
  });

  it("lists initiatives by completion, as core orders them", async () => {
    show();
    const rows = await screen.findAllByTestId("progress-initiative");
    expect(rows.map((row) => row.querySelector("header a")?.textContent)).toEqual(["J", "I", "K", "L"]);
    expect(rows.map((row) => within(row).getByTestId("percent").textContent)).toEqual([
      "100% complete",
      "34% complete",
      "No tasks",
      "No tasks",
    ]);
    const meter = within(rows[1] as HTMLElement).getByRole("progressbar");
    expect(meter.getAttribute("aria-valuenow")).toBe("34");
    expect(rows[1]?.textContent).toContain("1 of 4 tasks done · 1 cancelled, not counted");
  });

  it("shows when each initiative started, closed or is expected to close", async () => {
    show();
    const [j, i, k] = await screen.findAllByTestId("progress-initiative");
    const date = (ms: number) => new Intl.DateTimeFormat("en", { dateStyle: "medium" }).format(new Date(ms));
    const of = (title: string) => VIEW.initiatives.find((x) => x.title === title);
    expect(within(j as HTMLElement).getByTestId("closed").textContent).toContain(date(of("J")?.closed ?? 0));
    expect(within(j as HTMLElement).queryByTestId("forecast")).toBeNull();
    expect(within(i as HTMLElement).getByTestId("started").textContent).toContain(date(of("I")?.started ?? 0));
    expect(within(i as HTMLElement).getByTestId("forecast").textContent).toContain(date(of("I")?.forecast ?? 0));
    expect(within(k as HTMLElement).getByTestId("started").textContent).toContain("Not started");
  });

  it("shows the project's indicators", async () => {
    show();
    const summary = await screen.findByTestId("progress-summary");
    expect(summary.textContent).toContain("47% complete");
    expect(within(summary).getByTestId("stat-velocity").textContent).toContain("0.5 tasks/week");
    expect(within(summary).getByTestId("stat-wip").textContent).toContain("2");
    expect(within(summary).getByTestId("stat-lead").textContent).toContain("2 d");
    expect(within(summary).getByTestId("stat-cycle").textContent).toContain("1.4 d");
    const bars = within(summary).getByTestId("throughput");
    expect(bars.querySelectorAll("rect")).toHaveLength(8);
    // The accent marks only the current week; the others sit in a neutral step.
    const current = bars.querySelectorAll("rect[data-current]");
    expect(current).toHaveLength(1);
    expect(current[0]).toBe(bars.querySelectorAll("rect")[7]);
    // The weeks are named: the first and the last under the axis.
    expect(within(summary).getByTestId("throughput-axis").querySelectorAll("span")).toHaveLength(2);
  });

  it("drills down to the tasks with their state and what moved them", async () => {
    show();
    const [, i] = await screen.findAllByTestId("progress-initiative");
    const drill = within(i as HTMLElement).getByTestId("drill-down");
    fireEvent.click(within(drill).getByText("Tasks and indicators"));
    const tasks = within(drill).getAllByTestId("progress-task");
    expect(tasks.map((row) => row.getAttribute("data-state"))).toEqual(["done", "in_review", "cancelled", "open", "in_progress"]);
    // a task counts by how far it got: done 100, in review 25, in progress 12.5
    expect(tasks.map((row) => within(row).getByTestId("task-percent").textContent)).toEqual(["100%", "25%", "—", "0%", "12.5%"]);
    const a = tasks[0] as HTMLElement;
    expect(within(a).getByRole("link").getAttribute("href")).toBe(`/t/${TEAM}/tasks/${encodeURIComponent(VIEW.initiatives[1]?.tasks[0]?.id ?? "")}`);
    expect(a.textContent).toContain("Pull request merged on");
    expect(tasks[1]?.textContent).toContain("Pull request opened on");
    expect(tasks[4]?.textContent).toContain("First session on");
    const burn = within(drill).getByTestId("burn");
    expect(burn.querySelectorAll("polyline")).toHaveLength(2);
    expect(burn.getAttribute("aria-label")).toMatch(/^Tasks in scope and tasks done per day, from /);
  });

  it("says so when the project has no initiative", async () => {
    show({ ...VIEW, initiatives: [] });
    expect((await screen.findByTestId("no-initiatives")).textContent).toBe("This project has no initiatives yet.");
  });

  it("speaks Spanish and Portuguese", async () => {
    show(VIEW, "es");
    expect((await screen.findAllByTestId("percent"))[1]?.textContent).toBe("34 % completado");
    cleanup();
    show(VIEW, "pt-BR");
    expect((await screen.findAllByTestId("percent"))[1]?.textContent).toBe("34% concluído");
  });
});

describe("progress link", () => {
  it("opens the initiative a link names", async () => {
    const i = VIEW.initiatives[1];
    const info: NodeInfo = { node: "n", version: "0", teams: [TEAM], kinds: { [TEAM]: "project" }, persons: {}, web: true };
    const api = new Api("tok", async (path) =>
      path === "/api" ? Response.json(info) : path.includes("/progress?") ? Response.json(VIEW) : Response.json({ team: TEAM, name: "", members: [] }),
    );
    render(<ProgressPage api={api} locale="en" t={translator("en")} search={`?initiative=${encodeURIComponent(i?.id ?? "")}`} utcOffset={0} />);
    const drills = await screen.findAllByTestId("drill-down");
    expect(drills.map((d) => (d as HTMLDetailsElement).open)).toEqual([false, true]);
  });
});
