// @vitest-environment happy-dom
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Api, type InboxItem } from "./api";
import recorded from "./fixtures/inbox-tm_example-2026-10-29.json";
import { translator } from "./i18n";
import { InboxLink, inboxCount } from "./inboxCount";
import { NO_FILTER, STALE_DAYS, isStale, loadFilter, needOf, saveFilter, triaged } from "./inboxGroups";
import { InboxPage } from "./InboxPage";

const id = (c: string) => `sha256:${c.repeat(64)}`;
const MS = 1792569600000;
const DAY = 24 * 60 * 60 * 1000;
const PHASE = id("1");
const OTHER_PHASE = id("2");

function item(fields: Partial<InboxItem> & Pick<InboxItem, "kind" | "subject">): InboxItem {
  return { scope: "team", severity: 0, opened_by: fields.subject, ms: MS, to: ["p_luis"], anchors: [], evidence: [], drafts: [], ...fields };
}

const signal = (c: string, severity: number, reason: string, ms = MS) =>
  item({ kind: "signal", subject: id(c), severity, ms, entity: { reason, severity, state: "raised" } });
const decision = (c: string, subject: string, scope = "team") =>
  item({ kind: "decision", subject: id(c), scope, entity: { subject, alternatives: ["Yes", "No"], recommended: 0 } });
const task = (c: string, title: string, scope = PHASE, scopeTitle = "Phase 15") =>
  item({
    kind: "task_proposal",
    subject: id(c),
    scope,
    scope_title: scopeTitle,
    entity: { title, initiative: scope },
    actions: ["task.created", "proposal.dismissed"],
  });

// A node with one inbox per team, its person p_luis in each.
function node(inboxes: Record<string, InboxItem[]>) {
  const teams = Object.keys(inboxes);
  return new Api("tok", async (path) => {
    if (path === "/api") {
      const persons = Object.fromEntries(teams.map((team) => [team, "p_luis"]));
      return Response.json({ node: "n_luis_mac", version: "0.1.0", teams, persons, web: true });
    }
    const team = teams.find((name) => path === `/api/t/${name}/inbox/p_luis`);
    if (team !== undefined) {
      return Response.json({ person: "p_luis", at: null, items: inboxes[team] });
    }
    return Response.json({ detail: `unexpected ${path}` }, { status: 500 });
  });
}

function show(inboxes: Record<string, InboxItem[]>, locale: "en" | "es" | "pt-BR" = "en") {
  render(<InboxPage api={node(inboxes)} locale={locale} t={translator(locale)} navigate={vi.fn()} />);
}

const kinds = async () => (await screen.findAllByTestId("inbox-item")).map((card) => card.dataset.kind);
const titles = () => screen.getAllByTestId("group-title").map((h) => h.textContent);
const groupFilters = () => screen.getAllByTestId("group-filter").map((b) => b.textContent);

beforeEach(() => {
  window.localStorage.clear();
  // The items are opened at MS: pin the clock there, or a signal turns stale as
  // the calendar moves on. Only Date is faked; timers stay real for findBy/waitFor.
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(MS);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("inbox by what to do", () => {
  it("groups the items by the action they need, with a count per group, signatures first", async () => {
    const conflictWithAction = item({
      kind: "conflict",
      subject: id("d"),
      conflict: "queue_concurrent",
      conflict_events: [],
      resolution: "queue.confirmed",
      actions: ["queue.confirmed"],
    });
    show({
      tm_acme: [
        signal("a", 3, "Secret in a log"),
        signal("b", 1, "Flaky test"),
        decision("c", "Where drafts live"),
        task("d", "Write the runbook"),
        item({ kind: "queue_proposal", subject: id("e"), entity: { person: "p_luis", tasks: [] } }),
        item({ kind: "conflict", subject: id("c"), conflict: "decision_concurrent", conflict_events: [] }),
        conflictWithAction,
        item({ kind: "rule_violation", subject: id("f"), gate: id("9"), result: "failed" }),
      ],
    });
    expect(await kinds()).toEqual(["decision", "signal", "signal", "task_proposal", "conflict"]);
    expect(titles()).toEqual([
      "1 item waits for your signature",
      "4 items wait for your answer",
      "3 items to know about",
    ]);
    expect(groupFilters()).toEqual(["Sign or choose 1", "Answer or confirm 4", "For your information 3"]);
    // What needs the person is mostaza; what is only to know is not.
    expect(
      screen.getAllByTestId("group-filter").map((button) => button.querySelector(".badge")?.getAttribute("data-tone")),
    ).toEqual(["signal", "signal", "neutral"]);
    // Folded while something needs the person, it opens on request.
    const toggle = screen.getByRole("button", { name: "Show: For your information" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(toggle);
    expect((await kinds()).slice(5)).toEqual(["queue_proposal", "conflict", "rule_violation"]);
    fireEvent.click(screen.getByRole("button", { name: "Hide: Answer or confirm" }));
    expect(await kinds()).toEqual(["decision", "queue_proposal", "conflict", "rule_violation"]);
  });

  it("triages each kind by what core lets the person do", () => {
    const of = (fields: Partial<InboxItem> & Pick<InboxItem, "kind">) => needOf(item({ subject: id("a"), ...fields }));
    expect(of({ kind: "decision" })).toBe("sign");
    expect(of({ kind: "signal", drafts: [{ id: id("f"), short: "ffffffff", type: "signal.handled" }] })).toBe("sign");
    expect(of({ kind: "signal" })).toBe("answer");
    expect(of({ kind: "task_proposal" })).toBe("answer");
    expect(of({ kind: "queue_proposal", actions: ["queue.confirmed"] })).toBe("answer");
    expect(of({ kind: "queue_proposal", actions: [] })).toBe("info");
    expect(of({ kind: "dependency_proposal", actions: ["proposal.dismissed"] })).toBe("answer");
    expect(of({ kind: "conflict", resolution: "queue.confirmed", actions: ["queue.confirmed"] })).toBe("answer");
    expect(of({ kind: "conflict", resolution: "queue.confirmed", actions: [] })).toBe("info");
    expect(of({ kind: "conflict" })).toBe("info");
    expect(of({ kind: "rule_violation" })).toBe("info");
    expect(of({ kind: "something_new" })).toBe("info");
  });

  it("speaks the brandbook voice in Spanish and Portuguese", async () => {
    const three = [decision("a", "Uno"), decision("b", "Dos"), decision("c", "Tres")];
    show({ tm_acme: [...three, task("d", "Runbook")] }, "es");
    await kinds();
    expect(titles()).toEqual(["3 elementos esperan tu firma", "1 elemento espera tu respuesta"]);
    cleanup();
    show({ tm_acme: [decision("a", "Um"), signal("b", 1, "Sinal")] }, "pt-BR");
    await kinds();
    expect(titles()).toEqual(["1 item espera sua assinatura", "1 item espera sua resposta"]);
  });

  it("keeps the node's order inside a group: severity first, then the oldest (decision d6d1cea9)", async () => {
    // The node returns signals by severity descending, then oldest first; the
    // page never sorts again, so a newer severe signal stays above an older mild one.
    const severe = signal("a", 3, "Severe, newer", MS + 5 * DAY);
    const mildOld = signal("b", 1, "Mild, older", MS);
    const mildNew = signal("c", 1, "Mild, newer", MS + DAY);
    show({ tm_acme: [severe, mildOld, mildNew, decision("d", "Late decision")] });
    const cards = await screen.findAllByTestId("inbox-item");
    expect(cards.map((card) => card.dataset.subject)).toEqual(["dddddddd", "aaaaaaaa", "bbbbbbbb", "cccccccc"]);
    expect(triaged([severe, mildOld, mildNew], (i) => i).map(([need, items]) => [need, items.map((i) => i.entity?.reason)])).toEqual([
      ["answer", ["Severe, newer", "Mild, older", "Mild, newer"]],
    ]);
  });
});

describe("inbox filters", () => {
  const items = [
    decision("a", "Team decision"),
    decision("b", "Phase decision", PHASE),
    task("c", "Phase task"),
    task("d", "Other task", OTHER_PHASE, "Phase 16"),
    signal("e", 1, "A signal"),
  ];

  it("filters by group, and the filter is kept in this browser", async () => {
    show({ tm_acme: items });
    await kinds();
    fireEvent.click(screen.getByRole("button", { name: /^Answer or confirm/ }));
    expect(await kinds()).toEqual(["task_proposal", "task_proposal", "signal"]);
    expect(screen.getByRole("button", { name: /^Answer or confirm/ }).getAttribute("aria-pressed")).toBe("true");
    expect(loadFilter()).toEqual({ ...NO_FILTER, group: "answer" });

    // Back on the inbox later: the last filter still applies.
    cleanup();
    show({ tm_acme: items });
    expect(await kinds()).toEqual(["task_proposal", "task_proposal", "signal"]);
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await kinds()).toEqual(["decision", "decision", "task_proposal", "task_proposal", "signal"]);
    expect(loadFilter()).toEqual(NO_FILTER);
  });

  it("filters by initiative, by its title", async () => {
    show({ tm_acme: items });
    await kinds();
    const select = screen.getByRole("combobox", { name: "Initiative" });
    expect([...select.querySelectorAll("option")].map((o) => o.textContent)).toEqual([
      "All initiatives",
      "Phase 15",
      "Phase 16",
    ]);
    fireEvent.change(select, { target: { value: PHASE } });
    await waitFor(() => expect(screen.getAllByTestId("inbox-item")).toHaveLength(2));
    expect(screen.getAllByTestId("inbox-item").map((c) => c.dataset.subject)).toEqual(["bbbbbbbb", "cccccccc"]);
    // The counts follow the project and initiative, and still show every group.
    expect(groupFilters()).toEqual(["Sign or choose 1", "Answer or confirm 1"]);
  });

  it("says so when nothing matches a saved filter, and clears it", async () => {
    saveFilter({ ...NO_FILTER, team: "tm_gone" });
    show({ tm_acme: items });
    expect((await screen.findByTestId("filtered")).textContent).toBe(
      "Nothing matches these filters. 5 items are hidden. These filters were kept from your last visit.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await kinds()).toHaveLength(5);
    expect(screen.queryByTestId("filtered")).toBeNull();
  });

  // 2026-11-01: a filter kept from an earlier visit hid a task proposal, and
  // nothing on the page said so; Luis created the task from the CLI instead.
  it("counts what a filter hides while it shows other items, with Clear next to it", async () => {
    show({ tm_acme: items });
    await kinds();
    expect(screen.queryByTestId("filtered")).toBeNull();
    fireEvent.change(screen.getByRole("combobox", { name: "Initiative" }), { target: { value: OTHER_PHASE } });
    await waitFor(() => expect(screen.getAllByTestId("inbox-item")).toHaveLength(1));
    const hidden = screen.getByTestId("filtered");
    expect(hidden.textContent).toBe("4 more items are hidden by these filters.");
    expect(hidden.closest("[role=status]")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /^Everything/ }));
    fireEvent.change(screen.getByRole("combobox", { name: "Initiative" }), { target: { value: PHASE } });
    await waitFor(() => expect(screen.getByTestId("filtered").textContent).toBe("3 more items are hidden by these filters."));
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await kinds()).toHaveLength(5);
    expect(screen.queryByTestId("filtered")).toBeNull();
  });

  it("counts a single hidden item in the singular", async () => {
    saveFilter({ ...NO_FILTER, group: "sign" });
    show({ tm_acme: [task("c", "Phase task")] });
    expect((await screen.findByTestId("filtered")).textContent).toBe(
      "Nothing matches these filters. 1 item is hidden. These filters were kept from your last visit.",
    );
  });

  it("says a filter was kept from the last visit, until the person changes it", async () => {
    saveFilter({ ...NO_FILTER, group: "sign" });
    show({ tm_acme: items });
    expect(await kinds()).toEqual(["decision", "decision"]);
    expect(screen.getByTestId("filtered").textContent).toBe(
      "3 more items are hidden by these filters. These filters were kept from your last visit.",
    );
    fireEvent.click(screen.getByRole("button", { name: /^Answer or confirm/ }));
    await waitFor(() => expect(screen.getByTestId("filtered").textContent).toBe("2 more items are hidden by these filters."));
  });

  it("says the same in Spanish and Portuguese", async () => {
    saveFilter({ ...NO_FILTER, initiative: OTHER_PHASE });
    show({ tm_acme: items }, "es");
    await kinds();
    expect(screen.getByTestId("filtered").textContent).toBe(
      "Estos filtros ocultan 4 elementos más. Estos filtros se guardaron de tu última visita.",
    );
    cleanup();
    show({ tm_acme: items }, "pt-BR");
    await kinds();
    expect(screen.getByTestId("filtered").textContent).toBe(
      "Estes filtros ocultam mais 4 itens. Estes filtros foram mantidos da sua última visita.",
    );
  });

  it("ignores a saved filter it cannot read, or storage that throws", () => {
    window.localStorage.setItem("agatha.inbox.filter", "{not json");
    expect(loadFilter()).toEqual(NO_FILTER);
    // A group saved before the inbox was triaged by action reads as none.
    window.localStorage.setItem("agatha.inbox.filter", JSON.stringify({ group: "proposals", team: "tm_acme" }));
    expect(loadFilter()).toEqual({ ...NO_FILTER, team: "tm_acme" });
    window.localStorage.setItem("agatha.inbox.filter", JSON.stringify({ group: "nonsense", team: 3 }));
    expect(loadFilter()).toEqual(NO_FILTER);
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(loadFilter()).toEqual(NO_FILTER);
    expect(() => saveFilter(NO_FILTER)).not.toThrow();
  });
});

describe("several projects in one inbox", () => {
  it("triages every project's items together, names each card's project, and filters by project", async () => {
    show({
      tm_api: [signal("a", 1, "API signal"), decision("b", "API decision")],
      tm_web: [task("c", "Web task")],
    });
    const cards = await screen.findAllByTestId("inbox-item");
    expect(cards.map((c) => c.dataset.kind)).toEqual(["decision", "signal", "task_proposal"]);
    expect(cards.map((c) => within(c).getByTestId("item-meta").textContent)).toEqual(["tm_api", "tm_api", "tm_web"]);
    expect(titles()).toEqual(["1 item waits for your signature", "2 items wait for your answer"]);

    fireEvent.change(screen.getByRole("combobox", { name: "Project" }), { target: { value: "tm_web" } });
    expect(await kinds()).toEqual(["task_proposal"]);
    expect(loadFilter().team).toBe("tm_web");
  });
});

describe("signals that may no longer matter", () => {
  it(`asks whether a signal open more than ${STALE_DAYS} days is still relevant, and never closes it`, async () => {
    const now = MS + 30 * DAY;
    vi.spyOn(Date, "now").mockReturnValue(now);
    const old = signal("a", 1, "Old signal", MS);
    const fresh = signal("b", 1, "Fresh signal", now - DAY);
    const oldDecision = decision("c", "Old decision");
    show({ tm_acme: [oldDecision, old, fresh] });
    const [d, o, f] = await screen.findAllByTestId("inbox-item");
    expect(within(o!).getByTestId("item-meta").textContent).toBe("still relevant?");
    fireEvent.click(within(o!).getByRole("button", { name: "Details" }));
    expect(within(o!).getByTestId("stale").textContent).toBe(
      "Open for more than 14 days. Is it still relevant? It never closes by itself: mark it as handled once it is.",
    );
    // Handling it stays the person's act: the same action as any signal.
    expect(within(o!).getByRole("button", { name: "Mark as handled" })).toBeTruthy();
    expect(within(f!).queryByTestId("item-meta")).toBeNull();
    expect(within(d!).queryByTestId("item-meta")).toBeNull();
    expect(isStale(old, now)).toBe(true);
    expect(isStale(old, MS + STALE_DAYS * DAY)).toBe(false);
  });
});

describe("the inbox count in the navigation", () => {
  it("counts every open item of every project, as a mostaza badge", async () => {
    const api = node({ tm_api: [signal("a", 1, "S"), decision("b", "D")], tm_web: [task("c", "T")] });
    expect(await inboxCount(api)).toBe(3);
    render(<InboxLink api={api} current={false} t={translator("es")} />);
    const link = await screen.findByTestId("nav-inbox");
    await waitFor(() => expect(link.querySelector(".badge")?.textContent).toBe("3"));
    expect(link.querySelector(".badge")?.getAttribute("data-tone")).toBe("signal");
    expect(link.getAttribute("aria-label")).toBe("Bandeja de entrada, 3 elementos necesitan tu atención");
    expect(link.getAttribute("href")).toBe("/");
  });

  it("shows no badge when nothing waits, or when the count cannot be read", async () => {
    render(<InboxLink api={node({ tm_api: [] })} current t={translator("en")} />);
    const link = await screen.findByTestId("nav-inbox");
    expect(link.getAttribute("aria-current")).toBe("page");
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(link.querySelector(".badge")).toBeNull();
    cleanup();
    const broken = new Api("tok", async () => Response.json({ detail: "down" }, { status: 500 }));
    render(<InboxLink api={broken} current={false} t={translator("en")} />);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(screen.getByTestId("nav-inbox").textContent).toBe("Inbox");
  });
});

describe("the tm_example inbox of 2026-10-29", () => {
  // Recorded from the node: the inbox Luis opened when he could not find the two
  // task proposals, under two older signals and three decisions.
  it("names both task proposals in one line each, and counts them on the first screen", async () => {
    show({ tm_example: recorded.items as InboxItem[] });
    await kinds();
    expect(titles()).toEqual(["3 items wait for your signature", "4 items wait for your answer"]);
    expect(groupFilters()).toEqual(["Sign or choose 3", "Answer or confirm 4"]);
    const proposals = screen
      .getAllByTestId("inbox-item")
      .filter((card) => card.dataset.kind === "task_proposal")
      .map((card) => within(card).getByTestId("item-ask").textContent);
    expect(proposals).toEqual([
      "Create the task “Sign from a second computer: a node learns a passkey registered through another node”?",
      "Create the task “Spec after the hosted MVP: open core, organizations and projects, managed service, Codex hooks, phases”?",
    ]);
  });
});
