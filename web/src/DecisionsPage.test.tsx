// @vitest-environment happy-dom
// The Decisions map draws what core computes: `fixtures/decision-graph.json` and
// `fixtures/decision-after.json` are `agatha_core.decision_graph` on the Map log
// of core/tests/test_decision_graph.py (GET /api/t/{team}/decision-graph and
// /decisions/{id}/after; a test there checks the files are core's output).
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { Api, type DecisionAfterView, type DecisionGraphView, type NodeInfo } from "./api";
import { DecisionsPage } from "./DecisionsPage";
import AFTER from "./fixtures/decision-after.json";
import LINEAGE from "./fixtures/decision-graph-lineage.json";
import FIXTURE from "./fixtures/decision-graph.json";
import RETURNED from "./fixtures/decision-graph-return.json";
import LED_TO from "./fixtures/decision-led-to.json";
import { type Locale, translator } from "./i18n";

const TEAM = "tm_test";
// The Map log as an older node drew it, before areas and lineage (record 0198):
// one column per initiative. The by-area suite at the end reads core's graph as is.
function legacy(view: DecisionGraphView): DecisionGraphView {
  return {
    ...view,
    areas: undefined,
    present: undefined,
    edges: view.edges.filter((edge) => edge.kind !== "builds_on"),
    decisions: view.decisions.map((d) => ({ ...d, area: undefined, files: undefined, in_force: undefined, on_path: undefined })),
  };
}
const VIEW = legacy(FIXTURE as DecisionGraphView);
const AFTERS = AFTER as Record<string, DecisionAfterView>;
const idOf = (subject: string) => VIEW.decisions.find((d) => d.subject === subject)?.id ?? "";
const decision = (subject: string) => VIEW.decisions.find((d) => d.subject === subject)!;
const NEWEST = ["Weekly releases", "Sidebar", "Theme", "Store v2", "Late", "Rejected", "Store", "Cache", "Pick"];
const enc = encodeURIComponent;
const date = (ms: number, locale = "en") => new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(ms));
// A subject as long as the real ones: a question, then its details.
const LONG = "Spec question 0013: conflicts in the inbox — what resolves a queue conflict, who sees it, role conflicts that never close, one item per pair";

interface Shown {
  asked: string[];
  urls: string[];
}

function show(
  options: {
    view?: DecisionGraphView;
    locale?: Locale;
    search?: string;
    after?: (id: string) => Response;
    led?: (id: string) => Response;
    members?: () => Promise<Response>;
  } = {},
): Shown {
  const { view = VIEW, locale = "en", search = "" } = options;
  const shown: Shown = { asked: [], urls: [] };
  const info: NodeInfo = { node: "n_server", version: "0", teams: [TEAM], kinds: { [TEAM]: "project" }, persons: {}, web: true };
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    shown.asked.push(`${method} ${path}`);
    if (path === "/api") {
      return Response.json(info);
    }
    if (path === `/api/t/${TEAM}/members`) {
      return options.members?.() ?? Response.json({ team: TEAM, name: "Globex", members: [] });
    }
    if (path === `/api/t/${TEAM}/decision-graph` && method === "GET") {
      return Response.json(view);
    }
    const led = /^\/api\/t\/tm_test\/decisions\/([^/]+)\/led-to$/.exec(path);
    if (led !== null && method === "GET") {
      if (options.led !== undefined) {
        return options.led(decodeURIComponent(led[1] ?? ""));
      }
      const body = (LED_TO as Record<string, unknown>)[decodeURIComponent(led[1] ?? "")];
      return body === undefined ? Response.json({ detail: "unknown decision" }, { status: 404 }) : Response.json(body);
    }
    const after = /^\/api\/t\/tm_test\/decisions\/([^/]+)\/after$/.exec(path);
    if (after !== null && method === "GET") {
      const decision = decodeURIComponent(after[1] ?? "");
      if (options.after !== undefined) {
        return options.after(decision);
      }
      const body = AFTERS[decision];
      return body === undefined ? Response.json({ detail: "no point" }, { status: 409 }) : Response.json(body);
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  render(<DecisionsPage api={api} locale={locale} t={translator(locale)} search={search} replace={(url) => shown.urls.push(url)} />);
  return shown;
}

const nodes = () => screen.getAllByTestId("dmap-node");
const nodeOf = (subject: string) => nodes().find((node) => node.getAttribute("data-id") === idOf(subject)) as HTMLElement;
const markOf = (subject: string) => document.querySelector(`.dmap-mark[data-id="${idOf(subject)}"]`) as Element;
const shownSubjects = () => nodes().map((node) => VIEW.decisions.find((d) => d.id === node.getAttribute("data-id"))?.subject);
// A row's text, the aria-hidden ellipsis aside (its accessible name puts a space
// between its title and its meta); what it shows, without the visually hidden parts.
const without = (el: Element, selector: string) => {
  const copy = el.cloneNode(true) as Element;
  copy.querySelectorAll(selector).forEach((each) => each.remove());
  return copy.textContent ?? "";
};
const nameOf = (el: Element) => without(el, "[aria-hidden=true]");
const shownOf = (el: Element | null) => (el === null ? "" : without(el, ".visually-hidden, [aria-hidden=true]"));
const heads = () => [...screen.getByTestId("dmap-heads").querySelectorAll("li")].map((li) => li.textContent);
const withSubject = (subject: string, long: string): DecisionGraphView => ({
  ...VIEW,
  decisions: VIEW.decisions.map((d) => (d.subject === subject ? { ...d, subject: long } : d)),
});

afterEach(() => {
  cleanup();
});

describe("decisions map", () => {
  it("draws every decision as a row, newest first, in one column per initiative", async () => {
    show();
    const map = await screen.findByTestId("dmap");
    expect(map.getAttribute("aria-label")).toBe("Decision map: 9 decisions in 3 columns");
    expect(shownSubjects()).toEqual(NEWEST);
    const lane = (subject: string) => nodeOf(subject).getAttribute("data-lane");
    expect(lane("Pick")).toBe("team");
    expect(lane("Store")).toBe(decision("Store").initiatives[0]);
    expect(lane("Sidebar")).toBe(decision("Sidebar").initiatives[0]);
    // The columns' names above the rails, the Team column first; one mark per row on the rails.
    expect(heads()).toEqual(["Team (no task)", "I", "Web"]);
    expect(document.querySelectorAll(".dmap-mark")).toHaveLength(9);
    expect(document.querySelectorAll(".dmap-rail")).toHaveLength(3);
    expect(screen.getByTestId("dmap-count").textContent).toBe("9 of 9 decisions shown");
    // Nothing is selected: on a wide screen the panel's place says what it is for.
    expect(screen.getByTestId("dmap-panel-empty").textContent).toBe(
      "Select a decision to see its facts, what led to it, what came after it and whether you can return to it.",
    );
  });

  it("shows each decision's short title, state and date beside its node, and the full subject in its name and tooltip", async () => {
    show({ view: withSubject("Store", LONG) });
    await screen.findByTestId("dmap");
    const store = nodes().find((node) => node.getAttribute("data-id") === idOf("Store")) as HTMLElement;
    // Shown: the short title, its state and its day; hover gives the subject.
    expect(shownOf(store.querySelector(".dmap-node-title"))).toBe("Spec question 0013: conflicts in the inbox");
    const day = new Intl.DateTimeFormat("en", { month: "short", day: "numeric" }).format(new Date(decision("Store").decided_at ?? 0));
    expect(shownOf(store.querySelector(".dmap-node-meta"))).toBe(`Superseded · ${day}`);
    expect(store.getAttribute("title")).toBe(LONG);
    // Its name holds what it shows (WCAG 2.5.3): the whole subject, its state and day, its column.
    expect(store.getAttribute("aria-label")).toBeNull();
    expect(nameOf(store)).toBe(`${LONG}.Superseded · ${day}. Column: I`);
    // happy-dom spaces every span when it computes a name; a browser keeps inline text together.
    const named = (expected: string) => (name: string) => name.replace(/ \./g, ".") === expected;
    expect(screen.getByRole("button", { name: named(`${LONG}. Superseded · ${day}. Column: I`) })).toBe(store);
    expect(nameOf(nodeOf("Weekly releases"))).toMatch(/^Weekly releases\.Proposed · .*\. Column: Team \(no task\)$/);
    expect(screen.getByRole("button", { name: /^Rejected ?\. Rejected · / })).toBe(nodeOf("Rejected"));
  });

  it("never tells state by color alone: each state has its own shape", async () => {
    show();
    await screen.findByTestId("dmap");
    const shape = (subject: string) => markOf(subject).querySelector(".dmap-shape");
    expect(shape("Weekly releases")?.classList.contains("proposed")).toBe(true);
    expect(shape("Pick")?.classList.contains("signed")).toBe(true);
    expect(shape("Rejected")?.querySelector("path")?.getAttribute("d")).toMatch(/^M .* M /);
    expect(shape("Store")?.querySelector("path")).not.toBeNull();
  });

  it("opens each day with its date and its merges", async () => {
    show();
    await screen.findByTestId("dmap");
    const days = [...document.querySelectorAll(".dmap-day")];
    const dayOf = (ms: number) => new Date(ms).toDateString();
    const first = decision("Weekly releases");
    expect(days[0]?.querySelector(".dmap-day-date")?.textContent).toBe(date(first.decided_at ?? first.proposed_at));
    const merges = (ms: number) => VIEW.timeline.filter((entry) => dayOf(entry.merged_at) === dayOf(ms)).length;
    const counted = [...VIEW.decisions].map((d) => d.decided_at ?? d.proposed_at).find((ms) => merges(ms) === 1);
    expect(counted).toBeDefined();
    const day = days.find((li) => li.querySelector(".dmap-day-date")?.textContent === date(counted ?? 0));
    expect(day?.querySelector(".dmap-day-merges")?.textContent).toBe("1 merge");
  });

  it("names every column in full, however long", async () => {
    const initiative = decision("Sidebar").initiatives[0] ?? "";
    const title = "Phase 15 — UI/UX of the open web app: design system, sign-in, signing, inbox, onboarding";
    show({ view: { ...VIEW, initiatives: { ...VIEW.initiatives, [initiative]: { title, state: "in_progress" } } } });
    await screen.findByTestId("dmap");
    expect(heads()).toEqual(["Team (no task)", "I", title]);
    expect(within(screen.getByTestId("dmap-heads")).getByText(title).className).not.toMatch(/clamp/);
  });

  it("draws supersessions as arrows and shared tasks as lines", async () => {
    show();
    await screen.findByTestId("dmap");
    const edges = screen.getAllByTestId("dmap-edge");
    expect(edges.map((edge) => edge.getAttribute("data-kind")).sort()).toEqual(["shares_task", "shares_task", "supersedes"]);
    const arrow = edges.find((edge) => edge.getAttribute("data-kind") === "supersedes");
    expect(arrow?.getAttribute("marker-end")).toBe("url(#dmap-arrow)");
  });

  it("filters by state, initiative and subject", async () => {
    show();
    await screen.findByTestId("dmap");
    fireEvent.click(screen.getByRole("checkbox", { name: "Proposed (3)" }));
    expect(nodes().map((node) => node.getAttribute("data-state"))).not.toContain("proposed");
    expect(screen.getByTestId("dmap-count").textContent).toBe("6 of 9 decisions shown");
    fireEvent.click(screen.getByRole("checkbox", { name: "Proposed (3)" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Initiative" }), { target: { value: decision("Sidebar").initiatives[0] } });
    expect(shownSubjects()).toEqual(["Sidebar", "Theme"]);
    expect(heads()).toEqual(["Web"]);
    fireEvent.change(screen.getByRole("combobox", { name: "Initiative" }), { target: { value: "team" } });
    expect(shownSubjects()).toEqual(["Weekly releases", "Late", "Rejected", "Pick"]);
    fireEvent.change(screen.getByRole("combobox", { name: "Initiative" }), { target: { value: "" } });
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), { target: { value: "STORE" } });
    expect(shownSubjects()).toEqual(["Store v2", "Store"]);
    fireEvent.change(screen.getByRole("searchbox", { name: "Search" }), { target: { value: "nothing like this" } });
    expect(screen.getByTestId("no-match").textContent).toBe("No decision matches these filters.");
    expect(screen.queryByTestId("dmap")).toBeNull();
  });

  it("moves between rows by arrow keys, one Tab stop, and opens the panel from the keyboard", async () => {
    const shown = show();
    await screen.findByTestId("dmap");
    // One Tab stop for the map: the newest decision.
    expect(nodes().filter((node) => node.getAttribute("tabindex") === "0")).toEqual([nodeOf("Weekly releases")]);
    act(() => nodeOf("Weekly releases").focus());
    fireEvent.keyDown(nodeOf("Weekly releases"), { key: "ArrowDown" });
    expect(document.activeElement).toBe(nodeOf("Sidebar"));
    expect(nodeOf("Sidebar").getAttribute("tabindex")).toBe("0");
    expect(nodeOf("Weekly releases").getAttribute("tabindex")).toBe("-1");
    fireEvent.keyDown(nodeOf("Sidebar"), { key: "End" });
    expect(document.activeElement).toBe(nodeOf("Pick"));
    fireEvent.keyDown(nodeOf("Pick"), { key: "ArrowLeft" });
    expect(document.activeElement).toBe(nodeOf("Pick"));
    fireEvent.keyDown(nodeOf("Pick"), { key: "ArrowRight" });
    expect(document.activeElement).toBe(nodeOf("Cache"));
    fireEvent.keyDown(nodeOf("Cache"), { key: "Enter" });
    const panel = await screen.findByTestId("dmap-panel");
    expect(within(panel).getByRole("heading", { level: 2 }).textContent).toBe("Cache");
    expect(nodeOf("Cache").getAttribute("aria-pressed")).toBe("true");
    expect(markOf("Cache").querySelector(".dmap-selected")).not.toBeNull();
    expect(screen.queryByTestId("dmap-panel-empty")).toBeNull();
    expect(shown.urls.at(-1)).toBe(`/decisions?project=${TEAM}&decision=${enc(idOf("Cache"))}`);
    // Escape closes it and the focus stays on the row.
    fireEvent.keyDown(within(panel).getByRole("button", { name: "Close" }), { key: "Escape" });
    expect(screen.queryByTestId("dmap-panel")).toBeNull();
    expect(document.activeElement).toBe(nodeOf("Cache"));
    // Space opens one too, and so does a click.
    fireEvent.keyDown(nodeOf("Sidebar"), { key: " " });
    expect(within(await screen.findByTestId("dmap-panel")).getByRole("heading", { level: 2 }).textContent).toBe("Sidebar");
    fireEvent.click(nodeOf("Late"));
    expect(within(await screen.findByTestId("dmap-panel")).getByRole("heading", { level: 2 }).textContent).toBe("Late");
  });

  it("titles the panel with a link to the decision's page, and gives the full subject under it", async () => {
    show({ view: withSubject("Store", LONG) });
    await screen.findByTestId("dmap");
    fireEvent.click(nodes().find((node) => node.getAttribute("data-id") === idOf("Store")) as HTMLElement);
    const panel = await screen.findByTestId("dmap-panel");
    const title = within(within(panel).getByRole("heading", { level: 2 })).getByRole("link");
    expect([title.textContent, title.getAttribute("href")]).toEqual(["Spec question 0013: conflicts in the inbox", `/t/${TEAM}/decisions/${enc(idOf("Store"))}`]);
    expect(within(panel).getByTestId("panel-subject").textContent).toBe(LONG);
    // A short subject is its own title: not twice.
    fireEvent.click(nodeOf("Late"));
    expect(within(await screen.findByTestId("dmap-panel")).queryByTestId("panel-subject")).toBeNull();
  });

  it("shows a decision's facts and what came after it, by decision, read from the node", async () => {
    const shown = show();
    await screen.findByTestId("dmap");
    fireEvent.click(nodeOf("Store"));
    const panel = await screen.findByTestId("dmap-panel");
    expect(within(panel).getByTestId("panel-state").textContent).toContain("Superseded");
    expect(within(panel).getByTestId("panel-chosen").textContent).toContain("Postgres");
    const tasks = within(within(panel).getByTestId("panel-tasks")).getAllByRole("link");
    expect(tasks.map((a) => a.textContent)).toEqual(["C", "E"]);
    expect(tasks[0]?.getAttribute("href")).toBe(`/t/${TEAM}/tasks/${enc(decision("Store").implemented_by[0] ?? "")}`);
    // Its merges: C's pull requests; E was cancelled, so its PR 4 does not count.
    const merges = within(within(panel).getByTestId("panel-merges")).getAllByRole("link");
    expect(merges.map((a) => a.textContent)).toEqual(["github.com/org/api#5", "github.com/org/api#6"]);
    expect(merges[0]?.getAttribute("href")).toBe("https://github.com/org/api/pull/5");
    expect(within(panel).getByTestId("panel-point").textContent).toMatch(/^github\.com\/org\/api#6 · merged on .* · commit m6$/);
    const groups = await within(panel).findAllByTestId("after-decision");
    expect(shown.asked).toContain(`GET /api/t/${TEAM}/decisions/${enc(idOf("Store"))}/after`);
    // By decision, in the order of its newest merge: PR 10 carries Sidebar and Theme, PR 9 Store v2.
    const group = (li: HTMLElement) => within(li).getAllByRole("link").map((a) => a.textContent);
    expect(groups.map(group)).toEqual([
      ["Sidebar", "web#10"],
      ["Theme", "web#10"],
      ["Store v2", "api#9"],
    ]);
    expect(within(groups[0] as HTMLElement).getAllByRole("link")[0]?.getAttribute("href")).toBe(`/t/${TEAM}/decisions/${enc(idOf("Sidebar"))}`);
    expect(groups[0]?.textContent).toContain("1 merge");
    // Every merge carries a decision here: nothing is folded.
    expect(within(panel).queryByTestId("after-plain")).toBeNull();
    // The merge without a merge commit cannot be reverted.
    const unrevertable = within(panel).getByTestId("after-unrevertable");
    expect(unrevertable.textContent).toContain("github.com/org/api#8");
    expect(unrevertable.textContent).toContain("merged without a merge commit, so there is no commit to revert");
    // The map marks its point and shades the rows after it (above, newest first).
    expect(screen.getByTestId("dmap-point").textContent).toMatch(/^Point of the selected decision: github\.com\/org\/api#6, merged on .*\. What came after it is above\.$/);
    const after = [...document.querySelectorAll(".dmap-item[data-after] [data-testid=dmap-node]")].map((n) => n.getAttribute("data-id"));
    expect(after).toEqual(["Weekly releases", "Sidebar", "Theme", "Store v2", "Late"].map(idOf));
    expect(nameOf(nodeOf("Late"))).toMatch(/\. After the selected decision's point$/);
  });

  it("folds the merges that carry no decision into a count", async () => {
    const store = AFTERS[idOf("Store")]!;
    const plain = (number: number) => ({ ...store.merges[1]!, number, tasks: [], decisions: [] });
    const merges = [store.merges[0]!, plain(12), plain(11), store.merges[1]!];
    show({ after: (id) => Response.json({ ...AFTERS[id], merges }) });
    await screen.findByTestId("dmap");
    fireEvent.click(nodeOf("Store"));
    const folded = await within(screen.getByTestId("dmap-panel")).findByTestId("after-plain");
    expect(folded.querySelector("summary")?.textContent).toBe("2 merges that carry no decision");
    expect(within(folded).getAllByRole("link").map((a) => a.textContent)).toEqual(["github.com/org/api#12", "github.com/org/api#11"]);
    expect(screen.getAllByTestId("after-decision")).toHaveLength(3);
  });

  it("asks nothing for a decision without a point, and says so", async () => {
    const shown = show();
    await screen.findByTestId("dmap");
    fireEvent.click(nodeOf("Weekly releases"));
    const panel = await screen.findByTestId("dmap-panel");
    expect(within(panel).getByTestId("panel-point").textContent).toBe(
      "No point yet: it is not signed, or nothing was merged before its signature.",
    );
    expect(within(panel).queryByTestId("panel-after")).toBeNull();
    expect(within(panel).getByTestId("panel-chosen").textContent).toContain("None yet");
    expect(shown.asked.some((call) => call.includes("/after"))).toBe(false);
    expect(screen.queryByTestId("dmap-point")).toBeNull();
  });

  it("says when nothing came after, and reports a failed read", async () => {
    show({ after: (id) => (id === idOf("Sidebar") ? Response.json(AFTERS[id]) : Response.json({ detail: "unknown decision" }, { status: 404 })) });
    await screen.findByTestId("dmap");
    fireEvent.click(nodeOf("Sidebar"));
    expect((await screen.findByTestId("after-none")).textContent).toBe("Nothing was merged after this point.");
    fireEvent.click(nodeOf("Pick"));
    expect((await within(screen.getByTestId("dmap-panel")).findByTestId("message")).textContent).toBe("Something went wrong: unknown decision");
  });

  it("gives the same decisions as a list, in the same order", async () => {
    const shown = show();
    await screen.findByTestId("dmap");
    const onMap = nodes().map((node) => node.getAttribute("data-id"));
    fireEvent.click(screen.getByRole("button", { name: "List" }));
    expect(shown.urls.at(-1)).toBe(`/decisions?project=${TEAM}&view=list`);
    expect(screen.queryByTestId("dmap")).toBeNull();
    expect(screen.getByRole("table", { name: "Decisions, newest first" })).toBeTruthy();
    const rows = screen.getAllByTestId("dmap-row");
    expect(rows.map((row) => row.getAttribute("data-id"))).toEqual(onMap);
    const pick = rows.at(-1) as HTMLElement;
    expect(within(pick).getByRole("button").textContent).toBe("Pick");
    expect(pick.textContent).toContain("Signed");
    expect(pick.textContent).toContain("Team (no task)");
    const point = within(pick).getByRole("link", { name: "api#2" });
    expect([point.getAttribute("href"), point.getAttribute("title")]).toEqual(["https://github.com/org/api/pull/2", "github.com/org/api#2"]);
    // The merges, newest first, as text.
    const timeline = within(screen.getByTestId("dmap-timeline")).getAllByRole("row");
    expect(timeline).toHaveLength(1 + VIEW.timeline.length);
    expect(within(timeline[1] as HTMLElement).getAllByRole("link")[0]?.textContent).toBe("github.com/org/web#10");
    // A row opens the same panel; Escape gives the focus back to the row.
    const button = within(rows[6] as HTMLElement).getByRole("button");
    fireEvent.click(button);
    const panel = await screen.findByTestId("dmap-panel");
    expect(within(panel).getByRole("heading", { level: 2 }).textContent).toBe("Store");
    fireEvent.keyDown(panel, { key: "Escape" });
    expect(document.activeElement).toBe(button);
    // Filters apply to the list too.
    fireEvent.click(screen.getByRole("checkbox", { name: "Signed (4)" }));
    expect(screen.getAllByTestId("dmap-row")).toHaveLength(5);
  });

  it("opens the view and decision a link names", async () => {
    show({ search: `?project=${TEAM}&view=list&decision=${enc(idOf("Store v2"))}` });
    expect(await screen.findByTestId("dmap-list")).toBeTruthy();
    expect(within(await screen.findByTestId("dmap-panel")).getByRole("heading", { level: 2 }).textContent).toBe("Store v2");
    expect(screen.getByRole("button", { name: "List" }).getAttribute("aria-pressed")).toBe("true");
  });

  // Record 0201: an initiative's title runs to a sentence; the list shows its
  // short name, as the map's tag does, and takes the whole width until a decision
  // is open.
  it("names each initiative by its short name, in full on hover and to screen readers, with no empty panel beside", async () => {
    const initiative = decision("Store").initiatives[0] ?? "";
    const title = "Phase 15 — UI/UX of the open web app: design system, sign-in, signing, inbox, onboarding";
    const view = { ...VIEW, initiatives: { ...VIEW.initiatives, [initiative]: { title, state: "in_progress" } } };
    show({ view, search: `?project=${TEAM}&view=list` });
    await screen.findByTestId("dmap-list");
    expect(screen.queryByTestId("dmap-panel-empty")).toBeNull();
    const row = screen.getAllByTestId("dmap-row").find((r) => r.getAttribute("data-id") === idOf("Store")) as HTMLElement;
    const cell = row.querySelector(".dmap-col-initiative") as HTMLElement;
    expect(shownOf(cell)).toBe("Phase 15");
    expect(nameOf(cell)).toBe(title);
    expect(cell.querySelector("[title]")?.getAttribute("title")).toBe(title);
    const team = screen.getAllByTestId("dmap-row").find((r) => r.getAttribute("data-id") === idOf("Pick")) as HTMLElement;
    expect(shownOf(team.querySelector(".dmap-col-initiative"))).toBe("Team (no task)");
  });

  it("marks the open decision's row, and only it", async () => {
    show({ search: `?project=${TEAM}&view=list&decision=${enc(idOf("Store v2"))}` });
    await screen.findByTestId("dmap-panel");
    const marked = () => screen.getAllByTestId("dmap-row").filter((row) => row.hasAttribute("data-selected"));
    expect(marked().map((row) => row.getAttribute("data-id"))).toEqual([idOf("Store v2")]);
    const store = screen.getAllByTestId("dmap-row").find((row) => row.getAttribute("data-id") === idOf("Store")) as HTMLElement;
    fireEvent.click(within(store).getByRole("button"));
    await waitFor(() => expect(marked().map((row) => row.getAttribute("data-id"))).toEqual([idOf("Store")]));
    fireEvent.click(within(await screen.findByTestId("dmap-panel")).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(marked()).toEqual([]));
  });

  it("never shows the project's id before its name, on a link that names it", async () => {
    let answer: () => void = () => undefined;
    const named = new Promise<void>((resolve) => (answer = resolve));
    show({
      search: `?project=${TEAM}`,
      members: async () => {
        await named;
        return Response.json({ team: TEAM, name: "Globex", members: [] });
      },
    });
    await screen.findByTestId("dmap");
    const project = screen.getByTestId("project");
    expect(project.textContent).not.toContain(TEAM);
    expect(project.getAttribute("aria-busy")).toBe("true");
    answer();
    await waitFor(() => expect(project.textContent).toBe("Project Globex"));
    expect(project.getAttribute("aria-busy")).toBeNull();
    cleanup();
    // Without a name to show, the id.
    show({ search: `?project=${TEAM}`, members: async () => Response.json({ detail: "no" }, { status: 403 }) });
    await screen.findByTestId("dmap");
    await waitFor(() => expect(screen.getByTestId("project").textContent).toBe(`Project ${TEAM}`));
  });

  it("has no control that writes for a person who may not return to a decision", async () => {
    const shown = show();
    await screen.findByTestId("dmap");
    fireEvent.click(nodeOf("Store"));
    await screen.findAllByTestId("after-decision");
    for (const box of screen.getAllByRole("checkbox")) {
      fireEvent.click(box);
      fireEvent.click(box);
    }
    fireEvent.click(screen.getByRole("button", { name: "List" }));
    fireEvent.click(screen.getByRole("button", { name: "Map" }));
    expect(document.querySelectorAll("form")).toHaveLength(0);
    expect(document.querySelectorAll("button[type=submit], input[type=submit]")).toHaveLength(0);
    // Buttons: the two views, the panel's Close, and one per decision on the map.
    const buttons = screen.getAllByRole("button").map((b) => b.getAttribute("data-testid") ?? b.textContent);
    expect(buttons.filter((b) => b !== "dmap-node")).toEqual(["Map", "List", "Close"]);
    expect(shown.asked.length).toBeGreaterThan(0);
    expect(shown.asked.every((call) => call.startsWith("GET "))).toBe(true);
    // A graph without lineage (an older node) has no path and asks nothing about it.
    expect(screen.queryByRole("checkbox", { name: "Path to the present" })).toBeNull();
    expect(shown.asked.some((call) => call.endsWith("/led-to"))).toBe(false);
  });

  it("names a task by its short id when the graph gives no title", async () => {
    show({ view: { ...VIEW, tasks: undefined } });
    await screen.findByTestId("dmap");
    fireEvent.click(nodeOf("Store"));
    const panel = await screen.findByTestId("dmap-panel");
    const first = decision("Store").implemented_by[0] ?? "";
    expect(within(within(panel).getByTestId("panel-tasks")).getAllByRole("link")[0]?.textContent).toBe(`Task ${first.slice(7, 15)}`);
  });

  it("shows a conflicted decision as a diamond, and a point without a merge commit", async () => {
    const late = decision("Late");
    const eight = VIEW.timeline.find((entry) => entry.number === 8)!;
    const point = { repo: eight.repo, number: 8, merge_commit: null, merged_at: eight.merged_at };
    const conflicted = { ...late, state: "conflicted" as const, point };
    show({ view: { ...VIEW, decisions: VIEW.decisions.map((d) => (d.id === late.id ? conflicted : d)) } });
    await screen.findByTestId("dmap");
    expect(markOf("Late").querySelector(".dmap-shape.conflicted")?.tagName.toLowerCase()).toBe("path");
    expect(nameOf(nodeOf("Late"))).toMatch(/\.Conflicted · /);
    // Its filter appears only when a decision is conflicted, and is on.
    const box = screen.getByRole("checkbox", { name: "Conflicted (1)" }) as HTMLInputElement;
    expect(box.checked).toBe(true);
    fireEvent.click(box);
    expect(shownSubjects()).not.toContain("Late");
    fireEvent.click(box);
    fireEvent.click(nodeOf("Late"));
    const panel = await screen.findByTestId("dmap-panel");
    expect(within(panel).getByTestId("panel-point").textContent).toMatch(/^github\.com\/org\/api#8 · merged on [^·]*$/);
    cleanup();
    show();
    await screen.findByTestId("dmap");
    expect(screen.queryByRole("checkbox", { name: /^Conflicted/ })).toBeNull();
  });

  it("draws a return: its arrow to the decision it returns to, and what it reverted", async () => {
    // core's graph of a return to Late whose task is done (core/tests/test_decision_graph.py, Returned).
    const view = legacy(RETURNED as DecisionGraphView);
    const named = (subject: string) => view.decisions.find((d) => d.subject === subject)?.id ?? "";
    const node = (subject: string) => nodes().find((n) => n.getAttribute("data-id") === named(subject)) as HTMLElement;
    const mark = (subject: string) => document.querySelector(`.dmap-mark[data-id="${named(subject)}"]`) as Element;
    show({ view });
    await screen.findByTestId("dmap");
    const edges = screen.getAllByTestId("dmap-edge");
    expect(edges.map((edge) => edge.getAttribute("data-kind")).sort()).toEqual(["returns_to", "reverts", "shares_task", "supersedes"]);
    const returning = edges.find((edge) => edge.getAttribute("data-kind") === "returns_to");
    expect(returning?.getAttribute("class")).toBe("dmap-edge returns_to");
    expect(returning?.getAttribute("marker-end")).toBe("url(#dmap-return-arrow)");
    expect(edges.find((edge) => edge.getAttribute("data-kind") === "reverts")?.getAttribute("class")).toBe("dmap-edge reverts");
    // Neither is told by color alone: a mark on the return, a ring on what it reverted, and words.
    expect(mark("Return to Late").querySelector(".dmap-return-mark")).not.toBeNull();
    expect(nameOf(node("Return to Late"))).toMatch(/^Return to Late\.Signed · .* · Returns to Late\. Column: I$/);
    expect(shownOf(node("Return to Late").querySelector(".dmap-node-meta"))).toMatch(/ · Returns to Late$/);
    expect(mark("Store v2").querySelector(".dmap-reverted")).not.toBeNull();
    expect(nameOf(node("Store v2"))).toMatch(/ · Reverted by a return\. Column: I$/);
    expect(mark("Late").querySelector(".dmap-reverted")).toBeNull();
    const legend = screen.getByTestId("dmap-legend");
    expect(within(legend).getByText(/^Returns to:/)).toBeTruthy();
    expect(within(legend).getByText(/^Reverts:/)).toBeTruthy();
    expect(within(legend).getByText(/^Reverted:/)).toBeTruthy();
    // The panel names both ends.
    fireEvent.click(node("Return to Late"));
    const panel = await screen.findByTestId("dmap-panel");
    const target = within(within(panel).getByTestId("panel-returns-to")).getByRole("link");
    expect([target.textContent, target.getAttribute("href")]).toEqual(["Late", `/t/${TEAM}/decisions/${enc(named("Late"))}`]);
    fireEvent.click(node("Store v2"));
    const reverted = within(within(await screen.findByTestId("dmap-panel")).getByTestId("panel-reverted-by")).getByRole("link");
    expect(reverted.textContent).toBe("Return to Late");
    cleanup();
    // A graph without returns keeps its legend as it was.
    show();
    await screen.findByTestId("dmap");
    expect(within(screen.getByTestId("dmap-legend")).queryByText(/^Returns to:/)).toBeNull();
  });

  it("says so when the project has no decision", async () => {
    show({ view: { ...VIEW, decisions: [], edges: [] } });
    expect((await screen.findByTestId("no-decisions")).textContent).toBe("This project has no decisions yet.");
  });

  it("speaks Spanish and Portuguese", async () => {
    show({ locale: "es" });
    expect((await screen.findByTestId("dmap")).getAttribute("aria-label")).toBe("Mapa de decisiones: 9 decisiones en 3 columnas");
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Decisiones");
    expect(heads()[0]).toBe("Equipo (sin tarea)");
    expect(nameOf(nodeOf("Late"))).toMatch(/\.Firmada · .*\. Columna: Equipo \(sin tarea\)$/);
    fireEvent.click(nodeOf("Store"));
    expect((await screen.findByTestId("dmap-point")).textContent).toMatch(/^Punto de la decisión seleccionada: .*\. Lo que vino después está encima\.$/);
    cleanup();
    show({ locale: "pt-BR" });
    expect((await screen.findByTestId("dmap-count")).textContent).toBe("9 de 9 decisões à vista");
    expect(screen.getByRole("checkbox", { name: "Assinada (4)" })).toBeTruthy();
    expect(screen.getByTestId("dmap").getAttribute("aria-label")).toBe("Mapa de decisões: 9 decisões em 3 colunas");
    expect(screen.getByTestId("dmap-panel-empty").textContent).toMatch(/^Selecione uma decisão/);
  });
});

// Areas and lineage: `fixtures/decision-graph-lineage.json` and
// `decision-led-to.json` are core's graph of the Lineage log and what led to each
// of its decisions (core/tests/test_decision_graph.py, record 0198).
describe("decisions map by area", () => {
  const VIEWED = LINEAGE as DecisionGraphView;
  const named = (subject: string) => VIEWED.decisions.find((d) => d.subject === subject)?.id ?? "";
  const row = (subject: string) => nodes().find((node) => node.getAttribute("data-id") === named(subject)) as HTMLElement;
  const item = (subject: string) => row(subject).closest("li") as HTMLElement;
  const mark = (subject: string) => document.querySelector(`.dmap-mark[data-id="${named(subject)}"]`) as Element;
  const subjectOf = (node: Element) => VIEWED.decisions.find((d) => d.id === node.getAttribute("data-id"))?.subject;
  const dimmed = () => nodes().filter((node) => node.closest("li")?.hasAttribute("data-dim")).map(subjectOf);

  it("draws one column per area with its count, and the initiatives as a filter and a tag", async () => {
    const board = named("Board");
    const view = {
      ...VIEWED,
      initiatives: { "sha256:i": { title: "Phase 15 — UI/UX of the open web app: design system", state: "in_progress" } },
      decisions: VIEWED.decisions.map((d) => (d.id === board ? { ...d, initiatives: ["sha256:i"] } : d)),
    };
    show({ view });
    await screen.findByTestId("dmap");
    expect(heads()).toEqual(["spec/ · 2", "core/ · 5", "node/ · 2", "docs/ · 1", "Repository root · 1", "web/ · 1", "Other (no file) · 1"]);
    expect(row("Store v2").getAttribute("data-lane")).toBe("core");
    expect(nameOf(row("Store"))).toMatch(/\. Column: core\/\./);
    // The initiative a decision belongs to, as a short tag on its row.
    expect(shownOf(row("Board").querySelector(".dmap-node-tag"))).toBe("Phase 15");
    expect(row("Store").querySelector(".dmap-node-tag")).toBeNull();
    fireEvent.change(screen.getByRole("combobox", { name: "Initiative" }), { target: { value: "sha256:i" } });
    expect(heads()).toEqual(["web/ · 1"]);
  });

  it("highlights the path to the present by default: core's on_path", async () => {
    show({ view: VIEWED });
    await screen.findByTestId("dmap");
    const toggle = screen.getByRole("checkbox", { name: "Path to the present" }) as HTMLInputElement;
    expect(toggle.checked).toBe(true);
    expect(dimmed()).toEqual(["Drop the cache", "Web inbox"]);
    // Not by color alone: words on the row and in its name.
    expect(shownOf(row("Board").querySelector(".dmap-node-meta"))).toMatch(/ · In force$/);
    expect(shownOf(row("Store").querySelector(".dmap-node-meta"))).not.toMatch(/In force/);
    expect(nameOf(row("Store"))).toMatch(/\. On the path to the present$/);
    expect(nameOf(row("Web inbox"))).not.toMatch(/path/);
    expect(mark("Web inbox").classList.contains("dim")).toBe(true);
    const lit = screen.getAllByTestId("dmap-edge").filter((edge) => edge.classList.contains("on"));
    expect(lit.map((edge) => edge.getAttribute("data-kind")).sort()).toEqual(["builds_on", "builds_on", "builds_on", "builds_on", "builds_on", "supersedes"]);
    expect(within(screen.getByTestId("dmap-legend")).getByText(/^On the path to the present:/)).toBeTruthy();
    fireEvent.click(toggle);
    expect(dimmed()).toEqual([]);
    expect(nameOf(row("Store"))).not.toMatch(/path/);
  });

  it("highlights what led to a selected decision and what came after it, and lists what led to it", async () => {
    const shown = show({ view: VIEWED });
    await screen.findByTestId("dmap");
    fireEvent.click(row("Store v2"));
    const panel = await screen.findByTestId("dmap-panel");
    expect(item("Store").getAttribute("data-lineage")).toBe("before");
    expect(item("Tune the store").getAttribute("data-lineage")).toBe("after");
    expect(dimmed()).toEqual(["Weekly releases", "Board", "Spec wording", "Workspace layout", "Node guide", "Web inbox", "Node API", "Event format"]);
    expect(nameOf(row("Store"))).toMatch(/\. Led to the selected decision$/);
    expect(nameOf(row("Tune the store"))).toMatch(/\. Came after the selected decision$/);
    const led = await within(panel).findAllByTestId("led-to-decision");
    expect(shown.asked).toContain(`GET /api/t/${TEAM}/decisions/${enc(named("Store v2"))}/led-to`);
    // Nearest first; each edge that reaches it, with the nearer decision it comes through.
    expect(led.map((li) => li.textContent)).toEqual([
      "Projection order · builds on: core/projection.py",
      "Store · supersedes · builds on: core/store.py, core/events.py · builds on: core/projection.py (through Projection order)",
    ]);
    expect(within(led[0] as HTMLElement).getByRole("link").getAttribute("href")).toBe(`/t/${TEAM}/decisions/${enc(named("Projection order"))}`);
    // Closing the panel brings the path back.
    fireEvent.click(within(panel).getByRole("button", { name: "Close" }));
    expect(dimmed()).toEqual(["Drop the cache", "Web inbox"]);
  });

  it("lists the nearest of a long lineage and folds the rest", async () => {
    const ancestors = VIEWED.decisions.slice(0, 12).map((d) => ({ id: d.id, subject: d.subject, via: [{ from: named("Weekly releases"), kind: "builds_on", files: ["x"] }] }));
    show({ view: VIEWED, led: (id) => Response.json({ decision: id, led_to: ancestors }) });
    await screen.findByTestId("dmap");
    fireEvent.click(row("Weekly releases"));
    const list = await within(screen.getByTestId("dmap-panel")).findByTestId("led-to");
    expect(within(list).getAllByTestId("led-to-decision")).toHaveLength(8);
    const more = screen.getByTestId("led-to-more");
    expect(more.querySelector("summary")?.textContent).toBe("4 earlier decisions");
    expect(within(more).getAllByTestId("led-to-decision")).toHaveLength(4);
  });

  it("says when nothing led to a decision, and reports a failed read", async () => {
    show({ view: VIEWED, led: (id) => (id === named("Event format") ? Response.json(LED_TO[id as keyof typeof LED_TO]) : Response.json({ detail: "unknown decision" }, { status: 404 })) });
    await screen.findByTestId("dmap");
    fireEvent.click(row("Event format"));
    expect((await screen.findByTestId("led-to-none")).textContent).toBe("No earlier decision of this project led to it.");
    fireEvent.click(row("Board"));
    expect((await within(screen.getByTestId("dmap-panel")).findAllByTestId("message"))[0]?.textContent).toBe("Something went wrong: unknown decision");
  });

  it("speaks Spanish and Portuguese", async () => {
    show({ view: VIEWED, locale: "es" });
    await screen.findByTestId("dmap");
    expect(heads().at(-1)).toBe("Otros (sin archivo) · 1");
    expect(screen.getByRole("checkbox", { name: "Camino al presente" })).toBeTruthy();
    fireEvent.click(row("Store v2"));
    const led = await screen.findAllByTestId("led-to-decision");
    expect(led[1]?.textContent).toMatch(/^Store · reemplaza · se basa en: .* \(a través de Projection order\)$/);
    cleanup();
    show({ view: VIEWED, locale: "pt-BR" });
    await screen.findByTestId("dmap");
    expect(screen.getByRole("checkbox", { name: "Caminho até o presente" })).toBeTruthy();
    expect(shownOf(row("Board").querySelector(".dmap-node-meta"))).toMatch(/ · Em vigor$/);
  });
});
