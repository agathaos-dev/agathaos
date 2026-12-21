// @vitest-environment happy-dom
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { Api, type ConflictEvent, type DraftSummary, type InboxItem } from "./api";
import { translator } from "./i18n";
import { InboxPage } from "./InboxPage";
import { type Planned, batchChangeText, countText } from "./inboxPreview";
import { alternatives, anchorText } from "./items";
import { PEOPLE, membersView, visibleText } from "./testing/technical";

const TEAM = "tm_acme";
const id = (c: string) => `sha256:${c.repeat(64)}`;
const DECISION = id("d");
const SIGNAL = id("5");
const PROPOSAL = id("7");
const INITIATIVE = id("1");
const EVIDENCE = id("e");
const QUEUE = id("9");
const TASK = id("2");
const FILE = { kind: "file", repo: "github.com/acme/api", path: "src/pay.py", commit: "c0ffee1234" };
const MS = 1792569600000;

function item(fields: Partial<InboxItem> & Pick<InboxItem, "kind" | "subject">): InboxItem {
  return {
    scope: "team",
    severity: 0,
    opened_by: fields.subject,
    ms: MS,
    to: ["p_luis"],
    anchors: [],
    evidence: [],
    drafts: [],
    ...fields,
  };
}

const SIGNAL_ITEM = item({
  kind: "signal",
  subject: SIGNAL,
  severity: 3,
  anchors: [FILE],
  evidence: [{ id: EVIDENCE, kind: "tests", result: "failed" }],
  entity: {
    severity: 3,
    reason: "Secret in a log",
    scope: "team",
    state: "raised",
    raised_by: { kind: "agent", person: "p_ana", tool: "claude-code" },
  },
});
const DECISION_ITEM = item({
  kind: "decision",
  subject: DECISION,
  anchors: [FILE],
  entity: {
    subject: "Where drafts live",
    scope: "team",
    alternatives: [
      { id: "a", title: "Files" },
      { id: "b", title: "SQLite" },
    ],
    recommended: "a",
    proposed_by: { kind: "agent", person: "p_luis", tool: "claude-code" },
    state: "proposed",
  },
});
const PROPOSAL_ITEM = item({
  kind: "task_proposal",
  subject: PROPOSAL,
  scope: INITIATIVE,
  scope_title: "Phase 4",
  entity: {
    initiative: INITIATIVE,
    title: "Write the runbook",
    proposed_by: { person: "p_luis", tool: "claude-code" },
    state: "proposed",
  },
});
const QUEUE_ITEM = item({ kind: "queue_proposal", subject: QUEUE, entity: { person: "p_ana", tasks: [TASK] } });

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

// Whether the node answered the members view that names the team's people (P15.22).
let named = false;

// A node that answers the inbox routes; `onDraft` answers POST /drafts.
function fakeNode(items: InboxItem[], onDraft?: (body: { type: string; data: Record<string, unknown> }) => Response) {
  const calls: Call[] = [];
  const api = new Api("tok", async (path, init) => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ method, path, body });
    if (path === "/api") {
      return Response.json({ node: "n_luis_mac", version: "0.1.0", teams: [TEAM], persons: { [TEAM]: "p_luis" }, web: true });
    }
    if (path === `/api/t/${TEAM}/inbox/p_luis`) {
      return Response.json({ person: "p_luis", at: null, items });
    }
    if (path === `/api/t/${TEAM}/members`) {
      named = true;
      return Response.json(membersView(TEAM, { ...PEOPLE, p_bea: "Bea" }));
    }
    if (path === `/api/t/${TEAM}/drafts` && method === "POST") {
      return onDraft?.(body) ?? Response.json({ draft: draftOf(body.type, body.data) }, { status: 201 });
    }
    return Response.json({ detail: `unexpected ${method} ${path}` }, { status: 500 });
  });
  return { api, calls };
}

function show(items: InboxItem[], locale: "en" | "es" | "pt-BR" = "en", onDraft?: Parameters<typeof fakeNode>[1]) {
  named = false;
  const node = fakeNode(items, onDraft);
  const navigate = vi.fn<(url: string) => void>();
  render(<InboxPage api={node.api} locale={locale} t={translator(locale)} navigate={navigate} />);
  return { ...node, navigate };
}

// The cards, once the team's people are named.
async function cards(): Promise<HTMLElement[]> {
  await screen.findAllByTestId("inbox-item");
  await waitFor(() => expect(named).toBe(true));
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)));
  return screen.getAllByTestId("inbox-item");
}

function posted(calls: Call[]): unknown[] {
  return calls.filter((c) => c.method === "POST").map((c) => c.body);
}

const DETAILS = /^(Details|Detalles|Detalhes)$/;
const CONTINUE = /^(Continue to sign|Continuar a la firma|Continuar para assinar)$/;

// Opens a card's details and queries inside the card.
function details(card: HTMLElement) {
  const c = within(card);
  fireEvent.click(c.getByRole("button", { name: DETAILS }));
  return c;
}

// The buttons of a card besides the one that opens its details.
function actionButtons(card: HTMLElement): string[] {
  return within(card)
    .queryAllByRole("button")
    .map((b) => b.textContent ?? "")
    .filter((name) => !DETAILS.test(name) && !/^(Hide details|Ocultar detalles)$/.test(name));
}

// Accepts the preview shown before any draft is made.
async function proceed(): Promise<void> {
  fireEvent.click(await screen.findByRole("button", { name: CONTINUE }));
}

// What a card shows before its details are opened.
function compactText(card: HTMLElement): string {
  const copy = card.cloneNode(true) as HTMLElement;
  copy.querySelector("[data-testid=item-details]")?.remove();
  return copy.textContent ?? "";
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("inbox view", () => {
  it("triages the items by the action they need, in the node's order inside each group", async () => {
    show([SIGNAL_ITEM, DECISION_ITEM, PROPOSAL_ITEM, QUEUE_ITEM]);
    const shown = await cards();
    // A queue proposal the person cannot act on is for information, folded at first.
    expect(shown.map((c) => c.dataset.kind)).toEqual(["decision", "signal", "task_proposal"]);
    expect(shown.map((c) => c.dataset.need)).toEqual(["sign", "answer", "answer"]);
    expect(screen.getAllByTestId("group-title").map((h) => h.textContent)).toEqual([
      "1 item waits for your signature",
      "2 items wait for your answer",
      "1 item to know about",
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Show: For your information" }));
    expect((await cards()).map((c) => c.dataset.subject)).toEqual(["dddddddd", "55555555", "77777777", "99999999"]);
  });

  it("shows one line, who asked, the recommendation and the main action; the rest in details", async () => {
    show([SIGNAL_ITEM, DECISION_ITEM, PROPOSAL_ITEM]);
    const [decision, signal, proposal] = await cards();
    const d = within(decision!);
    expect(d.getByTestId("item-ask").textContent).toBe("Choose: Where drafts live");
    expect(d.getByTestId("item-meta").textContent).toBe("from claude-code for Luis");
    expect(d.getByTestId("recommended").textContent).toBe("Recommended: Files");
    expect(actionButtons(decision!)).toEqual(["Sign: Files"]);
    expect(d.queryByTestId("item-details")).toBeNull();
    expect(d.queryByTestId("severity")).toBeNull();
    expect(d.getByRole("button", { name: "Details" }).getAttribute("aria-expanded")).toBe("false");

    const s = details(signal!);
    expect(s.getByTestId("item-ask").textContent).toBe("Handle: Secret in a log");
    expect(s.getByText("Signal")).toBeTruthy();
    expect(s.getByTestId("severity").textContent).toBe("High urgency");
    expect(s.getByText("whole project")).toBeTruthy();
    expect(s.getByText("Raised by")).toBeTruthy();
    expect(s.getByText("claude-code for Ana")).toBeTruthy();
    expect(s.getByRole("heading", { name: "Where in the code" })).toBeTruthy();
    expect(s.getByText("file github.com/acme/api src/pay.py @c0ffee12")).toBeTruthy();
    expect(s.getByRole("heading", { name: "Checks and results" })).toBeTruthy();
    expect(s.getByText("tests: failed")).toBeTruthy();
    expect(s.getByRole("button", { name: "Hide details" }).getAttribute("aria-expanded")).toBe("true");

    const dd = details(decision!);
    expect(dd.getByText("Decision to take")).toBeTruthy();
    expect(dd.getByTestId("severity").textContent).toBe("No urgency given");
    expect(dd.getByText("No evidence attached.")).toBeTruthy();

    const p = details(proposal!);
    expect(p.getByTestId("item-ask").textContent).toBe("Create the task “Write the runbook”?");
    expect(p.getByText("Task proposal")).toBeTruthy();
    expect(p.getByText("Phase 4")).toBeTruthy();
    expect(p.getByText("No anchors.")).toBeTruthy();
  });

  it("shows no event type, internal state or full hash before the details", async () => {
    const waiting = { ...DECISION_ITEM, subject: id("c"), drafts: [{ id: id("f"), short: "ffffffff", type: "decision.signed" }] };
    show([SIGNAL_ITEM, DECISION_ITEM, PROPOSAL_ITEM, waiting, QUEUE_ITEM]);
    fireEvent.click(await screen.findByRole("button", { name: "Show: For your information" }));
    const all = await cards();
    expect(all).toHaveLength(5);
    for (const card of all) {
      const text = compactText(card);
      expect(text).not.toMatch(/sha256:|[0-9a-f]{16}/);
      expect(text).not.toMatch(/\b(decision|signal|task|queue|proposal)\.[a-z_]+\b/);
      expect(text).not.toMatch(/\b(proposed|raised|task_proposal|queue_proposal)\b/);
      expect(text).not.toMatch(/\b[0-9a-f]{8}\b/);
    }
    // Opened, the details keep the ids in Technical details.
    expect(within(details(all[0]!).getByTestId("technical")).getByText(DECISION)).toBeTruthy();
  });

  it("previews one signature, then drafts it and goes to the Sign page", async () => {
    const { calls, navigate } = show([DECISION_ITEM]);
    const [decision] = await cards();
    fireEvent.click(within(decision!).getByRole("button", { name: "Sign: Files" }));
    const preview = within(await screen.findByTestId("sign-preview"));
    expect(preview.getByTestId("preview-change").textContent).toBe(
      "The decision “Where drafts live” comes into force with “Files”.",
    );
    expect(preview.getByTestId("preview-count").textContent).toBe(
      "You sign 1 event, with one passkey prompt, on the next page.",
    );
    expect(document.activeElement?.textContent).toBe("Continue to sign");
    expect(posted(calls)).toEqual([]);
    fireEvent.click(preview.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByTestId("sign-preview")).toBeNull();
    expect(posted(calls)).toEqual([]);
    fireEvent.click(within(decision!).getByRole("button", { name: "Sign: Files" }));
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=ffffffff"));
    expect(posted(calls)).toEqual([{ type: "decision.signed", data: { proposal: DECISION, choice: "a" } }]);
  });

  it("signs another alternative from the details", async () => {
    const { calls, navigate } = show([DECISION_ITEM]);
    const d = details((await cards())[0]!);
    expect(d.getByRole("button", { name: "Sign: Files (recommended)" })).toBeTruthy();
    fireEvent.click(d.getByRole("button", { name: "Sign: SQLite" }));
    expect(d.getByTestId("preview-change").textContent).toBe("The decision “Where drafts live” comes into force with “SQLite”.");
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=ffffffff"));
    expect(posted(calls)).toEqual([{ type: "decision.signed", data: { proposal: DECISION, choice: "b" } }]);
  });

  it("opens the details to choose when no alternative is recommended", async () => {
    show([{ ...DECISION_ITEM, entity: { ...DECISION_ITEM.entity, recommended: undefined } }]);
    const [decision] = await cards();
    const d = within(decision!);
    expect(d.queryByTestId("recommended")).toBeNull();
    expect(d.queryByLabelText("Add to the batch")).toBeNull();
    fireEvent.click(d.getByRole("button", { name: "Choose" }));
    expect(d.getAllByTestId("alternative").map((li) => li.textContent)).toEqual(["Sign: Files", "Sign: SQLite"]);
  });

  it("lists the rule each alternative carries when its rules are on its alternatives", async () => {
    const rule = { kind: "must_not_depend", from: "src/drafts/**", to: "src/db/**" };
    const ruled = item({
      ...DECISION_ITEM,
      subject: id("6"),
      entity: {
        ...DECISION_ITEM.entity,
        alternatives: [
          { id: "a", title: "Files", rule },
          { id: "b", title: "SQLite" },
        ],
      },
    });
    const { calls, navigate } = show([ruled, DECISION_ITEM]);
    const [decision, plain] = await cards();
    const d = details(decision!);
    expect(d.getByRole("heading", { name: "All choices" })).toBeTruthy();
    const [files, sqlite] = d.getAllByTestId("alternative");
    expect(within(files!).getByRole("button", { name: "Sign: Files (recommended)" })).toBeTruthy();
    expect(within(files!).getByTestId("alternative-rule").textContent).toBe(
      "Signing it puts a rule in force.Technical detailsRulemust_not_depend from=src/drafts/** to=src/db/**",
    );
    expect(within(sqlite!).queryByTestId("alternative-rule")).toBeNull();
    // A decision without rules lists its alternatives without any.
    expect(within(details(plain!).getAllByTestId("alternative")[0]!).queryByTestId("alternative-rule")).toBeNull();
    fireEvent.click(within(sqlite!).getByRole("button", { name: "Sign: SQLite" }));
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=ffffffff"));
    expect(posted(calls)).toEqual([{ type: "decision.signed", data: { proposal: id("6"), choice: "b" } }]);
  });

  it("rejects a decision only after confirming", async () => {
    const confirm = vi.fn<(message?: string) => boolean>().mockReturnValueOnce(false).mockReturnValueOnce(true);
    window.confirm = confirm; // happy-dom has no dialogs
    const { calls, navigate } = show([DECISION_ITEM]);
    const d = details((await cards())[0]!);
    const reject = d.getByRole("button", { name: "Reject" });
    fireEvent.click(reject);
    expect(confirm).toHaveBeenCalledWith("Reject the decision “Where drafts live”?");
    expect(screen.queryByTestId("sign-preview")).toBeNull();
    fireEvent.click(reject);
    expect(d.getByTestId("preview-change").textContent).toBe("The proposed decision “Where drafts live” is rejected and closes.");
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=ffffffff"));
    expect(posted(calls)).toEqual([{ type: "decision.rejected", data: { proposal: DECISION } }]);
  });

  it("handles a signal with what was done", async () => {
    const { calls, navigate } = show([SIGNAL_ITEM]);
    const [signal] = await cards();
    const s = within(signal!);
    const button = s.getByRole("button", { name: "Mark as handled" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.change(s.getByLabelText("What was done"), { target: { value: "Rotated the key" } });
    expect(button.disabled).toBe(false);
    fireEvent.click(button);
    expect(s.getByTestId("preview-change").textContent).toBe("The signal “Secret in a log” closes as handled: “Rotated the key”.");
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=ffffffff"));
    expect(posted(calls)).toEqual([{ type: "signal.handled", data: { signal: SIGNAL, action: "Rotated the key" } }]);
  });

  it("turns a task proposal into a task, its title editable in the details", async () => {
    const { calls, navigate } = show([PROPOSAL_ITEM]);
    const [proposal] = await cards();
    expect(within(proposal!).queryByLabelText("Task title")).toBeNull();
    const p = details(proposal!);
    const title = p.getByLabelText("Task title") as HTMLInputElement;
    expect(title.value).toBe("Write the runbook");
    fireEvent.change(title, { target: { value: "Write the ops runbook" } });
    fireEvent.click(p.getByRole("button", { name: "Create task" }));
    expect(p.getByTestId("preview-change").textContent).toBe("The task “Write the ops runbook” is created.");
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=ffffffff"));
    expect(posted(calls)).toEqual([
      { type: "task.created", data: { initiative: INITIATIVE, title: "Write the ops runbook", proposal: PROPOSAL } },
    ]);
  });

  it("dismisses a task proposal when core says the person may", async () => {
    const { calls, navigate } = show([{ ...PROPOSAL_ITEM, actions: ["proposal.dismissed", "task.created"] }]);
    const [proposal] = await cards();
    fireEvent.click(within(proposal!).getByRole("button", { name: "Dismiss" }));
    expect(within(proposal!).getByTestId("preview-change").textContent).toBe(
      "The proposal “Write the runbook” is dismissed and leaves the inbox.",
    );
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=ffffffff"));
    expect(posted(calls)).toEqual([{ type: "proposal.dismissed", data: { proposal: PROPOSAL } }]);
  });

  it("reorders another person's queue proposal in the details and confirms it, or dismisses it", async () => {
    const other = id("3");
    const queue = {
      ...QUEUE_ITEM,
      entity: { person: "p_ana", tasks: [TASK, other] },
      actions: ["proposal.dismissed", "queue.confirmed"],
      task_titles: { [TASK]: "Inbox view", [other]: "Board view" },
    };
    const { calls, navigate } = show([queue]);
    const [card] = await cards();
    expect(within(card!).getByTestId("item-ask").textContent).toBe("Confirm the order of 2 tasks in the queue of Ana");
    const q = details(card!);
    expect(q.getByText("Inbox view, Board view")).toBeTruthy();
    fireEvent.click(q.getByRole("button", { name: "Move Board view up" }));
    expect(q.getAllByTestId("queued").map((li) => li.dataset.task)).toEqual(["33333333", "22222222"]);
    fireEvent.click(q.getByRole("button", { name: "Confirm this order" }));
    expect(q.getByTestId("preview-change").textContent).toBe("The queue of Ana takes this order: Board view, Inbox view.");
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=ffffffff"));
    expect(posted(calls)).toEqual([{ type: "queue.confirmed", data: { proposal: QUEUE, tasks: [other, TASK] } }]);
    cleanup();
    const dismissed = show([queue]);
    fireEvent.click(within((await cards())[0]!).getByRole("button", { name: "Dismiss" }));
    await proceed();
    await waitFor(() => expect(dismissed.navigate).toHaveBeenCalled());
    expect(posted(dismissed.calls)).toEqual([{ type: "proposal.dismissed", data: { proposal: QUEUE } }]);
  });

  it("confirms or dismisses a dependency proposal, in Spanish too", async () => {
    const other = id("3");
    const dependency = item({
      kind: "dependency_proposal",
      subject: id("4"),
      entity: { from: TASK, to: other, origin: "code", state: "proposed" },
      actions: ["dependency.confirmed", "proposal.dismissed"],
      task_titles: { [TASK]: "Refunds", [other]: "Charges" },
    });
    const { calls, navigate } = show([dependency], "es");
    const [card] = await cards();
    expect(within(card!).getByTestId("item-ask").textContent).toBe("Confirma que «Refunds» espera a «Charges»");
    const d = details(card!);
    expect(d.getByText("Refunds")).toBeTruthy();
    expect(d.getByText("Charges")).toBeTruthy();
    expect(d.getByRole("button", { name: "Descartar" })).toBeTruthy();
    fireEvent.click(d.getByRole("button", { name: "Confirmar dependencia" }));
    expect(d.getByTestId("preview-change").textContent).toBe("«Refunds» espera a «Charges» desde ahora.");
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([{ type: "dependency.confirmed", data: { proposal: id("4") } }]);
    cleanup();
    show([{ ...dependency, actions: [] }]);
    const [readOnly] = await cards();
    expect(readOnly!.dataset.need).toBe("info");
    expect(actionButtons(readOnly!)).toEqual([]);
    expect(within(readOnly!).getByText("This item cannot be acted on from the web yet.")).toBeTruthy();
  });

  it("confirms every dependency a proposer proposed in an initiative, or dismisses those picked", async () => {
    const [schema, api, charts] = [id("2"), id("3"), id("6")];
    const proposals = [id("a"), id("b"), id("c")];
    const entity = (from: string, to: string) => ({ from, to, origin: "declared", state: "proposed" });
    const group = item({
      kind: "dependency_proposals",
      subject: proposals[0]!,
      scope: INITIATIVE,
      scope_title: "Reports",
      proposals,
      proposed_by: { kind: "agent", person: "p_luis", tool: "claude-code" },
      entities: {
        [proposals[0]!]: entity(api, schema),
        [proposals[1]!]: entity(charts, schema),
        [proposals[2]!]: entity(charts, api),
      },
      actions: ["dependency.confirmed", "proposal.dismissed"],
      task_titles: { [schema]: "Schema", [api]: "API", [charts]: "Charts" },
    });
    const { calls, navigate } = show([group]);
    const [card] = await cards();
    expect(card!.dataset.need).toBe("answer");
    expect(within(card!).getByTestId("item-ask").textContent).toBe("Confirm 3 dependencies proposed in Reports");
    fireEvent.click(within(card!).getByRole("button", { name: "Confirm all 3" }));
    expect(within(card!).getByTestId("preview-change").textContent).toBe("3 dependencies are confirmed: their tasks wait.");
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(posted(calls)).toEqual([{ type: "dependency.confirmed", data: { proposals } }]);
    cleanup();

    const picked = show([group], "es");
    const [again] = await cards();
    const d = details(again!);
    expect(d.getAllByTestId("listed-dependency").map((li) => li.textContent)).toEqual([
      "API → Schema",
      "Charts → Schema",
      "Charts → API",
    ]);
    fireEvent.click(d.getByRole("checkbox", { name: "Charts → Schema" }));
    fireEvent.click(d.getByRole("button", { name: "Descartar las 2 elegidas" }));
    expect(d.getByTestId("preview-change").textContent).toBe("2 dependencias propuestas se descartan y salen de la bandeja.");
    await proceed();
    await waitFor(() => expect(picked.navigate).toHaveBeenCalled());
    expect(posted(picked.calls)).toEqual([
      { type: "proposal.dismissed", data: { proposals: [proposals[0], proposals[2]] } },
    ]);
  });

  it("shows the node's refusal and stays on the inbox", async () => {
    const refuse = () => Response.json({ detail: "decision dddddddd is not open in p_luis's inbox" }, { status: 409 });
    const { navigate } = show([DECISION_ITEM], "en", refuse);
    const [decision] = await cards();
    fireEvent.click(within(decision!).getByRole("button", { name: "Sign: Files" }));
    await proceed();
    const message = await screen.findByTestId("message");
    expect(message.textContent).toContain("decision dddddddd is not open in p_luis's inbox");
    expect(navigate).not.toHaveBeenCalled();
    expect(screen.queryByTestId("sign-preview")).toBeNull();
  });

  it("points to the waiting draft instead of making another", async () => {
    const waiting = { ...DECISION_ITEM, drafts: [{ id: id("f"), short: "ffffffff", type: "decision.signed" }] };
    show([waiting]);
    const [decision] = await cards();
    const d = within(decision!);
    expect(decision!.dataset.need).toBe("sign");
    expect(d.getByText("Your signature is prepared and waits for your passkey.")).toBeTruthy();
    expect(d.getByRole("link", { name: "Sign it" }).getAttribute("href")).toBe("/sign?draft=ffffffff");
    expect(actionButtons(decision!)).toEqual([]);
    expect(d.queryByLabelText("Add to the batch")).toBeNull();
    expect(screen.getByTestId("prepared").textContent).toBe("1 prepared signature waits for your passkey in Drafts.");
    expect(details(decision!).getByText("Draft ffffffff waits for your signature.")).toBeTruthy();
    expect(actionButtons(decision!)).toEqual([]);
  });

  it("links a decision and a decision conflict to the Decision view, in the details", async () => {
    const conflict = item({
      kind: "conflict",
      subject: DECISION,
      severity: 1,
      conflict: "decision_concurrent",
      events: [],
      conflict_events: [],
      actions: [],
    });
    const queueConflict = item({
      kind: "conflict",
      subject: "p_ana",
      conflict: "queue_concurrent",
      events: [],
      conflict_events: [],
      actions: [],
    });
    show([conflict, DECISION_ITEM, queueConflict, SIGNAL_ITEM]);
    fireEvent.click(await screen.findByRole("button", { name: "Show: For your information" }));
    const [decision, signal, decisionConflict, otherConflict] = await cards();
    const path = `/t/${TEAM}/decisions/sha256%3A${"d".repeat(64)}`;
    expect(within(decision!).queryByRole("link", { name: "Open decision" })).toBeNull();
    for (const card of [decisionConflict!, decision!]) {
      expect(details(card).getByRole("link", { name: "Open decision" }).getAttribute("href")).toBe(path);
    }
    expect(details(otherConflict!).queryByRole("link", { name: "Open decision" })).toBeNull();
    expect(details(signal!).queryByRole("link", { name: "Open decision" })).toBeNull();
  });

  it("links the tasks an item names to the Task view, in the details", async () => {
    const other = id("3");
    const dependency = item({
      kind: "dependency_proposal",
      subject: id("4"),
      entity: { from: TASK, to: other, origin: "declared", state: "proposed" },
      task_titles: { [TASK]: "Refunds", [other]: "Charges" },
    });
    const pr = { kind: "pr", repo: "github.com/acme/api", number: 7 };
    const onTask = item({ kind: "rule_violation", subject: id("6"), gate: id("8"), target: TASK, result: "failed" });
    const onPr = item({ kind: "rule_violation", subject: id("c"), gate: id("8"), target: pr, result: "failed" });
    show([QUEUE_ITEM, dependency, onTask, onPr, SIGNAL_ITEM]);
    fireEvent.click(await screen.findByRole("button", { name: "Show: For your information" }));
    const [signal, queue, depends, violation, prViolation] = await cards();
    const href = (card: HTMLElement) =>
      details(card)
        .queryAllByRole("link", { name: /^Open / })
        .filter((a) => a.getAttribute("href")?.includes("/tasks/"))
        .map((a) => [a.textContent, a.getAttribute("href")]);
    const task = [`Open Refunds`, `/t/${TEAM}/tasks/sha256%3A${"2".repeat(64)}`];
    expect(href(queue!)).toEqual([[`Open a task`, task[1]]]);
    expect(href(depends!)).toEqual([task, [`Open Charges`, `/t/${TEAM}/tasks/sha256%3A${"3".repeat(64)}`]]);
    expect(href(violation!)).toEqual([[`Open a task`, task[1]]]);
    expect(href(prViolation!)).toEqual([]);
    expect(href(signal!)).toEqual([]);
  });

  it("lists items it cannot act on yet without actions", async () => {
    show([QUEUE_ITEM]);
    const [queue] = await cards();
    const q = within(queue!);
    expect(q.getByText("This item cannot be acted on from the web yet.")).toBeTruthy();
    expect(actionButtons(queue!)).toEqual([]);
    details(queue!);
    expect(q.getByText("Queue proposal")).toBeTruthy();
    expect(q.getByText("Ana")).toBeTruthy();
  });

  it("says when the inbox is empty, in the person's language", async () => {
    show([], "es");
    expect((await screen.findByTestId("empty")).textContent).toBe("No hay nada en tu bandeja.");
    expect(screen.getByRole("heading", { name: "Bandeja de entrada" })).toBeTruthy();
  });

  it("names a next step when the inbox is empty: Next and queue (P15.24)", async () => {
    show([]);
    await screen.findByTestId("empty");
    const next = screen.getByTestId("empty-next");
    expect(next.textContent).toBe(
      "Decisions, questions and proposals for you show up here. Until then, your work is in Next and queue.",
    );
    expect(within(next).getByRole("link", { name: "Next and queue" }).getAttribute("href")).toBe("/board?view=queue");
  });

  it("confirms the viewer's own queue in one place: it links to Next and queue (P15.24)", async () => {
    const own = { ...QUEUE_ITEM, entity: { person: "p_luis", tasks: [TASK] }, actions: ["proposal.dismissed", "queue.confirmed"] };
    const { calls } = show([own]);
    const [card] = await cards();
    const c = within(card!);
    expect(c.getByRole("link", { name: "Reorder and confirm in Next and queue" }).getAttribute("href")).toBe("/board?view=queue");
    expect(c.queryByRole("button", { name: "Confirm this order" })).toBeNull();
    details(card!);
    expect(c.queryByRole("button", { name: "Confirm this order" })).toBeNull();
    expect(c.queryAllByTestId("queued")).toEqual([]);
    expect(c.getByRole("button", { name: "Dismiss" })).toBeTruthy();
    expect(posted(calls)).toEqual([]);
  });

  it("translates the card, its details and the preview", async () => {
    show([DECISION_ITEM, SIGNAL_ITEM], "pt-BR");
    const [decision, signal] = await cards();
    expect(within(decision!).getByTestId("item-ask").textContent).toBe("Escolha: Where drafts live");
    expect(within(decision!).getByTestId("recommended").textContent).toBe("Recomendada: Files");
    expect(details(decision!).getByRole("button", { name: "Assinar: Files (recomendada)" })).toBeTruthy();
    const s = details(signal!);
    expect(s.getByText("Sinal")).toBeTruthy();
    expect(s.getByTestId("severity").textContent).toBe("Urgência alta");
    fireEvent.click(within(decision!).getByRole("button", { name: "Assinar: Files" }));
    expect(within(decision!).getByTestId("preview-count").textContent).toBe(
      "Você assina 1 evento, com uma solicitação de passkey, na próxima página.",
    );
  });
});

const BATCH_A = item({ ...DECISION_ITEM, subject: id("a"), entity: { ...DECISION_ITEM.entity, subject: "Keep drafts in SQLite" } });
const BATCH_B = item({ ...DECISION_ITEM, subject: id("b"), entity: { ...DECISION_ITEM.entity, subject: "Core stays alone" } });

describe("the project filter (P15.25 fix)", () => {
  it("offers projects by name, never the organization's log, whose items still show", async () => {
    const logs = { org_acme: "Acme", tm_api: "Acme API", tm_web: "Acme Web" };
    const teams = Object.keys(logs);
    const api = new Api("tok", async (path) => {
      if (path === "/api") {
        const kinds = { org_acme: "organization", tm_api: "project", tm_web: "project" };
        return Response.json({ node: "n", version: "0", teams, kinds, persons: Object.fromEntries(teams.map((t) => [t, "p_luis"])), web: true });
      }
      const inbox = /^\/api\/t\/([^/]+)\/inbox\/p_luis$/.exec(path)?.[1];
      if (inbox !== undefined) {
        return Response.json({ person: "p_luis", at: null, items: [{ ...SIGNAL_ITEM, subject: `sha256:${inbox.padEnd(64, "0")}` }] });
      }
      const members = /^\/api\/t\/([^/]+)\/members$/.exec(path)?.[1];
      if (members !== undefined) {
        return Response.json({ ...membersView(members, PEOPLE), name: logs[members as keyof typeof logs] });
      }
      return Response.json({ detail: `unexpected ${path}` }, { status: 500 });
    });
    render(<InboxPage api={api} locale="en" t={translator("en")} navigate={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId("inbox-item")).toHaveLength(3));
    const project = screen.getByRole("combobox", { name: "Project" }) as HTMLSelectElement;
    await waitFor(() => expect([...project.options].map((o) => o.textContent)).toEqual(["All projects", "Acme API", "Acme Web"]));
    expect([...project.options].map((o) => o.value)).not.toContain("org_acme");
  });
});

describe("a batch of recommended choices", () => {
  it("previews a batch, drafts each recommended choice and goes to the Sign page", async () => {
    const { calls, navigate } = show([BATCH_A, SIGNAL_ITEM, BATCH_B]);
    const [a, b] = await cards();
    expect(within(a!).getByTestId("item-ask").textContent).toBe("Choose: Keep drafts in SQLite");
    expect(within(b!).getByTestId("item-ask").textContent).toBe("Choose: Core stays alone");
    fireEvent.click(within(a!).getByLabelText("Add to the batch"));
    fireEvent.click(within(b!).getByLabelText("Add to the batch"));
    expect(screen.getByTestId("batch-count").textContent).toBe("2 decisions in the batch");
    fireEvent.click(screen.getByRole("button", { name: "Review the batch" }));
    const preview = within(screen.getByTestId("sign-preview"));
    expect(preview.getByTestId("preview-change").textContent).toBe("The recommended choice of 2 decisions comes into force.");
    expect(preview.getAllByRole("listitem").map((li) => li.textContent)).toEqual(["Keep drafts in SQLite", "Core stays alone"]);
    expect(preview.getByTestId("preview-count").textContent).toBe(
      "2 items: you sign 2 events together, with one passkey prompt, on the next page.",
    );
    expect(posted(calls)).toEqual([]);
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign"));
    expect(posted(calls)).toEqual([
      { type: "decision.signed", data: { proposal: id("a"), choice: "a" } },
      { type: "decision.signed", data: { proposal: id("b"), choice: "a" } },
    ]);
  });

  it("says when a batch covers several projects, and in Spanish", async () => {
    const t = translator("es");
    const planned = (team: string, it: InboxItem): Planned => ({
      team,
      item: it,
      type: "decision.signed",
      data: { proposal: it.subject, choice: "a" },
    });
    expect(countText([planned(TEAM, BATCH_A), planned("tm_other", BATCH_B)], translator("en"))).toBe(
      "2 items in 2 projects: you sign 2 events, with one passkey prompt per project, on the next page.",
    );
    expect(countText([planned(TEAM, BATCH_A), planned(TEAM, BATCH_B)], t)).toBe(
      "2 elementos: firmas 2 eventos juntos, con una solicitud de passkey, en la página siguiente.",
    );
    expect(batchChangeText([planned(TEAM, BATCH_A)], t)).toBe("La decisión «Keep drafts in SQLite» entra en vigor con «Files».");
    expect(countText([planned(TEAM, BATCH_A)], t)).toBe("Firmas 1 evento, con una solicitud de passkey, en la página siguiente.");
  });

  it("moves with j and k, opens details with o and batches with x", async () => {
    show([BATCH_A, SIGNAL_ITEM, BATCH_B]);
    const [a, b, signal] = await cards();
    // The first item that needs the person is in focus.
    expect(a!.getAttribute("aria-current")).toBe("true");
    fireEvent.keyDown(document, { key: "x" });
    fireEvent.keyDown(document, { key: "j" });
    expect(b!.getAttribute("aria-current")).toBe("true");
    expect(document.activeElement).toBe(b);
    fireEvent.keyDown(document, { key: "x" });
    expect(screen.getByTestId("batch-count").textContent).toBe("2 decisions in the batch");
    fireEvent.keyDown(document, { key: "j" });
    fireEvent.keyDown(document, { key: "o" });
    expect(within(signal!).getByTestId("item-details")).toBeTruthy();
    // A signal cannot join a batch; typing in a field moves nothing.
    fireEvent.keyDown(document, { key: "x" });
    expect(screen.getByTestId("batch-count").textContent).toBe("2 decisions in the batch");
    fireEvent.keyDown(within(signal!).getByLabelText("What was done"), { key: "k" });
    expect(signal!.getAttribute("aria-current")).toBe("true");
    fireEvent.keyDown(document, { key: "k" });
    expect(b!.getAttribute("aria-current")).toBe("true");
    fireEvent.click(screen.getByRole("button", { name: "Clear the batch" }));
    expect(screen.queryByTestId("batch-count")).toBeNull();
  });
});

const FIRST = id("a");
const SECOND = id("b");
const OTHER_TASK = id("3");
const LUIS = { kind: "person", person: "p_luis" };
const BEA = { kind: "person", person: "p_bea" };

function event(fields: Partial<ConflictEvent> & Pick<ConflictEvent, "id" | "type" | "data">): ConflictEvent {
  return { actor: LUIS, ms: MS, ...fields };
}

function conflictItem(
  conflict: string,
  subject: string,
  conflictEvents: ConflictEvent[],
  fields: Partial<InboxItem> = {},
): InboxItem {
  return item({
    kind: "conflict",
    subject,
    conflict,
    events: conflictEvents.map((e) => e.id),
    conflict_events: conflictEvents,
    actions: [],
    ...fields,
  });
}

const DECISION_CONFLICT = conflictItem(
  "decision_concurrent",
  DECISION,
  [
    event({ id: FIRST, type: "decision.signed", data: { proposal: DECISION, choice: "a" } }),
    event({ id: SECOND, type: "decision.signed", actor: BEA, data: { proposal: DECISION, choice: "b" } }),
  ],
  {
    anchors: [FILE],
    entity: DECISION_ITEM.entity,
    resolution: "decision.superseded",
    actions: ["decision.superseded"],
  },
);
const QUEUE_CONFLICT = conflictItem(
  "queue_concurrent",
  "p_ana",
  [
    event({
      id: FIRST,
      type: "queue.confirmed",
      actor: { kind: "person", person: "p_ana" },
      data: { proposal: QUEUE, tasks: [TASK, OTHER_TASK] },
      titles: { [TASK]: "Inbox", [OTHER_TASK]: "Board" },
    }),
    event({
      id: SECOND,
      type: "queue.confirmed",
      actor: BEA,
      data: { proposal: QUEUE, tasks: [OTHER_TASK, TASK] },
      titles: { [TASK]: "Inbox", [OTHER_TASK]: "Board" },
    }),
  ],
  { resolution: "queue.confirmed", actions: ["queue.confirmed"] },
);
const ROLE_CONFLICT = conflictItem("role_revoked_concurrently", "p_bea", [
  event({ id: FIRST, type: "role.revoked", data: { person: "p_bea", role: "decider", scope: "team" } }),
  event({ id: SECOND, type: "signal.handled", actor: BEA, data: { signal: SIGNAL, action: "Retried" } }),
]);
const GATE_CONFLICT = conflictItem("gate_disputed", id("9"), [
  event({
    id: FIRST,
    type: "gate.evaluated",
    actor: { kind: "system", node: "n_ci", source: "agatha" },
    data: { gate: id("9"), commit: "c1c1c1c1c1", result: "passed", violations: [] },
  }),
  event({
    id: SECOND,
    type: "gate.evaluated",
    actor: { kind: "system", node: "n_luis_mac", source: "agatha" },
    data: { gate: id("9"), commit: "c1c1c1c1c1", result: "failed", violations: [] },
  }),
]);

describe("conflicts in the inbox", () => {
  it("shows the events of a decision conflict and sends to its page to supersede it", async () => {
    const { calls } = show([DECISION_CONFLICT]);
    const [card] = await cards();
    const c = details(card!);
    expect(c.getByTestId("item-ask").textContent).toBe("Two signatures on “Where drafts live” disagree");
    expect(c.getByText("Conflict")).toBeTruthy();
    expect(c.getByTestId("conflict-kind").textContent).toBe("Concurrent decision transitions");
    expect(c.getByText("Where drafts live")).toBeTruthy();
    const events = c.getAllByTestId("conflict-event");
    expect(events.map((e) => e.dataset.type)).toEqual(["decision.signed", "decision.signed"]);
    expect(within(events[0]!).getByText("Signed by Luis.")).toBeTruthy();
    expect(within(events[0]!).getByText("a: Files")).toBeTruthy();
    expect(within(events[1]!).getByText("Signed by Bea.")).toBeTruthy();
    expect(within(events[1]!).getByText("b: SQLite")).toBeTruthy();
    // The new decision that replaces it is proposed on the decision's page.
    expect(c.getByTestId("resolution").textContent).toContain("superseding the decision with a new one");
    expect(c.getByRole("link", { name: "Open decision" }).getAttribute("href")).toBe(
      `/t/${TEAM}/decisions/${encodeURIComponent(DECISION)}`,
    );
    expect(actionButtons(card!)).toEqual([]);
    expect(posted(calls)).toEqual([]);
  });

  it("shows which decision a concurrent supersession names", async () => {
    const superseded = conflictItem(
      "decision_concurrent",
      DECISION,
      [
        event({ id: FIRST, type: "decision.superseded", data: { original: DECISION, by: id("7") } }),
        event({ id: SECOND, type: "decision.superseded", actor: BEA, data: { original: DECISION, by: id("8") } }),
      ],
      { entity: DECISION_ITEM.entity, resolution: "decision.superseded", actions: ["decision.superseded"] },
    );
    show([superseded]);
    const [card] = await cards();
    const events = details(card!).getAllByTestId("conflict-event");
    // Which decision each names waits in Technical details.
    expect(within(events[0]!).getByText("another decision")).toBeTruthy();
    expect(within(within(events[0]!).getByTestId("technical")).getByText(id("7"))).toBeTruthy();
    expect(within(within(events[1]!).getByTestId("technical")).getByText(id("8"))).toBeTruthy();
  });

  it("says plainly when only rejections leave a decision conflict without an action", async () => {
    const rejected = conflictItem(
      "decision_concurrent",
      DECISION,
      [
        event({ id: FIRST, type: "decision.rejected", data: { proposal: DECISION } }),
        event({ id: SECOND, type: "decision.rejected", actor: BEA, data: { proposal: DECISION } }),
      ],
      { entity: DECISION_ITEM.entity },
    );
    show([rejected]);
    const [card] = await cards();
    const c = details(card!);
    const resolution = c.getByTestId("resolution").textContent ?? "";
    expect(resolution).toContain("No action resolves this conflict yet");
    expect(resolution).toContain("rejections only");
    expect(c.getAllByTestId("conflict-event").map((e) => e.dataset.type)).toEqual([
      "decision.rejected",
      "decision.rejected",
    ]);
    expect(actionButtons(card!)).toEqual([]);
  });

  it("tells an admin who cannot sign the resolution who can", async () => {
    show([{ ...DECISION_CONFLICT, actions: [] }]);
    const [card] = await cards();
    const c = details(card!);
    expect(c.getByTestId("resolution").textContent).toContain("Only a decider of its scope");
    expect(actionButtons(card!)).toEqual([]);
  });

  it("resolves a queue conflict by confirming one of its queues again", async () => {
    const { calls, navigate } = show([QUEUE_CONFLICT]);
    const [card] = await cards();
    const c = details(card!);
    expect(c.getByTestId("conflict-kind").textContent).toBe("Concurrent queue confirmations");
    const events = c.getAllByTestId("conflict-event");
    expect(within(events[0]!).getByText("Inbox, Board")).toBeTruthy();
    expect(within(events[1]!).getByText("Board, Inbox")).toBeTruthy();
    expect(c.getByTestId("resolution").textContent).toContain("confirming one of these queues");
    fireEvent.click(c.getByRole("button", { name: "Keep: Board, Inbox" }));
    expect(c.getByTestId("preview-change").textContent).toBe("The queue of Ana takes this order: Board, Inbox.");
    await proceed();
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/sign?draft=ffffffff"));
    expect(posted(calls)).toEqual([{ type: "queue.confirmed", data: { proposal: QUEUE, tasks: [OTHER_TASK, TASK] } }]);
    expect(c.queryByRole("link", { name: "Open decision" })).toBeNull();
  });

  it("shows role and gate conflicts with their events and no action", async () => {
    show([ROLE_CONFLICT, GATE_CONFLICT]);
    const [role, gate] = await cards();
    const r = details(role!);
    expect(r.getByTestId("conflict-kind").textContent).toBe("Role revoked while in use");
    const [revoked, used] = r.getAllByTestId("conflict-event");
    expect(r.getByText("A role was taken away from Bea while it was in use")).toBeTruthy();
    expect(within(revoked!).getByText("Role revoked by Luis.")).toBeTruthy();
    expect(within(revoked!).getByText("Bea")).toBeTruthy();
    expect(within(revoked!).getByText("decider")).toBeTruthy();
    expect(within(used!).getByText("Signal handled by Bea.")).toBeTruthy();
    expect(within(used!).getByText("Retried")).toBeTruthy();
    expect(r.getByTestId("resolution").textContent).toContain("No action resolves this conflict yet");
    const g = details(gate!);
    expect(g.getByTestId("conflict-kind").textContent).toBe("Disputed gate evaluation");
    const results = g.getAllByTestId("conflict-event");
    expect(within(results[0]!).getByText("passed")).toBeTruthy();
    expect(within(results[1]!).getByText("Gate evaluated by agatha on n_luis_mac.")).toBeTruthy();
    expect(within(results[1]!).getByText("failed")).toBeTruthy();
    expect(g.getByTestId("resolution").textContent).toContain("No person event resolves this conflict");
    expect(actionButtons(role!)).toEqual([]);
    expect(actionButtons(gate!)).toEqual([]);
  });

  it("shows who signed each disputed evaluation, its violations and what closes the dispute", async () => {
    const line = { kind: "file", repo: "github.com/acme/api", path: "core/src/state.py", commit: "c1c1c1c1c1", line: 7 };
    const violation = { rule: DECISION, kind: "layers", reason: "reference", from: "core/src/state.py", to: "node/src/api.py", references: 3, anchors: [line] };
    const [passed, failed] = GATE_CONFLICT.conflict_events!;
    const disputed = {
      ...GATE_CONFLICT,
      target: TASK,
      target_title: "Pay without stock",
      gate_doc: { point: "close", strict: false, rules: [DECISION], evaluators: ["k_ci"] },
      keys: {
        k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false },
        k_luis_mac: { person: "p_luis", node: "n_luis_mac", active: true, this_node: true },
      },
      conflict_events: [
        { ...passed!, key: "k_ci", trusted: true },
        { ...failed!, key: "k_luis_mac", trusted: false, data: { ...failed!.data, violations: [violation] } },
      ],
    };
    show([disputed]);
    const [card] = await cards();
    const c = details(card!);
    expect(c.getByText("Pay without stock")).toBeTruthy();
    expect(c.getByRole("link", { name: "Open Pay without stock" })).toBeTruthy();
    const [first, second] = c.getAllByTestId("conflict-event");
    expect(within(first!).getByText("Signed by the key of n_ci (Luis)")).toBeTruthy();
    expect(within(first!).getByText("trusted evaluator")).toBeTruthy();
    expect(within(second!).getByText("not a trusted evaluator")).toBeTruthy();
    const link = within(second!).getByRole("link", { name: "core/src/state.py:7 @c1c1c1c1" });
    expect(link.getAttribute("href")).toBe("https://github.com/acme/api/blob/c1c1c1c1c1/core/src/state.py#L7");
    expect(c.getByTestId("dispute-closing").textContent).toBe(
      "Open. A later evaluation of this gate and target, signed after these by one of its trusted evaluators (the key of n_ci (Luis)), closes it.",
    );
    cleanup();
    show([{ ...disputed, gate_doc: { point: "close", strict: false, rules: [] } }], "pt-BR");
    const [none] = await cards();
    expect(details(none!).getByTestId("dispute-closing").textContent).toBe(
      "Aberta. Este controle não lista avaliadores confiáveis, então nenhuma avaliação a encerra.",
    );
  });

  it("lists a rule violation's violations with the rules they break", async () => {
    const line = { kind: "file", repo: "gitlab.com/acme/api", path: "core/src/state.py", commit: "c1c1c1c1c1", line: 7 };
    const violations = [
      { rule: DECISION, kind: "must_not_depend", reason: "reference", from: "core/src/state.py", to: "node/src/api.py", references: 1, anchors: [line] },
      { rule: id("4"), kind: "requires_evidence", reason: "result", found: "failure", evidence: id("e"), anchors: [] },
    ];
    const violated = item({
      kind: "rule_violation",
      subject: id("6"),
      gate: id("8"),
      target: TASK,
      target_title: "Pay without stock",
      result: "failed",
      violations,
      rules: [DECISION, id("4")],
      rule_docs: {
        [DECISION]: { version: DECISION, subject: "Core stays independent", in_force: true },
        [id("4")]: { version: id("4"), rule: { kind: "requires_evidence", evidence_kind: "ci", result: "success" }, in_force: true },
      },
    });
    show([violated]);
    const [card] = await cards();
    const c = details(card!);
    expect(c.getByText("Pay without stock")).toBeTruthy();
    const [structural, evidence] = c.getAllByTestId("violation");
    expect(within(structural!).getByText(/core\/src\/state\.py references node\/src\/api\.py \(1 references\)/)).toBeTruthy();
    const rule = within(structural!).getByRole("link", { name: "Core stays independent" });
    expect(rule.getAttribute("href")).toBe(`/t/${TEAM}/decisions/${encodeURIComponent(DECISION)}`);
    // Not on GitHub: shown, not linked.
    expect(within(structural!).queryByRole("link", { name: /state\.py/ })).toBeNull();
    expect(within(structural!).getByText("core/src/state.py:7 @c1c1c1c1")).toBeTruthy();
    expect(within(evidence!).getByText(/The latest evidence is failure\./)).toBeTruthy();
    // A rule no decision names reads "a rule"; its code is its title.
    expect(within(evidence!).getByText("a rule").getAttribute("title")).toBe("requires_evidence evidence_kind=ci result=success");
  });

  it("points to the draft that waits to resolve it", async () => {
    show([{ ...QUEUE_CONFLICT, drafts: [{ id: id("f"), short: "ffffffff", type: "queue.confirmed" }] }]);
    const [card] = await cards();
    const c = details(card!);
    expect(c.getByText("Draft ffffffff waits for your signature.")).toBeTruthy();
    expect(actionButtons(card!)).toEqual([]);
  });

  it("lists every pair of a conflict among three events", async () => {
    const third = id("c");
    const pair = (a: string, b: string) =>
      conflictItem("decision_concurrent", DECISION, [
        event({ id: a, type: "decision.signed", data: { proposal: DECISION, choice: "a" } }),
        event({ id: b, type: "decision.signed", data: { proposal: DECISION, choice: "b" } }),
      ]);
    show([pair(FIRST, SECOND), pair(FIRST, third), pair(SECOND, third)]);
    expect(await cards()).toHaveLength(3);
  });

  it("translates conflict kinds and resolutions", async () => {
    show([GATE_CONFLICT, QUEUE_CONFLICT], "es");
    fireEvent.click(await screen.findByRole("button", { name: "Mostrar: Para tu información" }));
    const [queue, gate] = await cards();
    expect(within(queue!).getByTestId("item-ask").textContent).toBe("Se confirmaron a la vez dos órdenes de la misma cola");
    expect(details(gate!).getByTestId("conflict-kind").textContent).toBe("Evaluación de control disputada");
    expect(within(gate!).getByTestId("resolution").textContent).toContain("Ningún evento de una persona resuelve");
    expect(within(queue!).getByRole("button", { name: "Mantener: Board, Inbox" })).toBeTruthy();
  });
});

describe("inbox presentation", () => {
  it("describes anchors of every kind", () => {
    expect(anchorText(FILE)).toBe("file github.com/acme/api src/pay.py @c0ffee12");
    expect(anchorText({ kind: "symbol", repo: "github.com/acme/api", symbol: "pay.retry", commit: "abc" })).toBe(
      "symbol github.com/acme/api pay.retry @abc",
    );
    expect(anchorText({ kind: "commit", repo: "github.com/acme/api", sha: "0123456789abcdef" })).toBe(
      "commit github.com/acme/api @01234567",
    );
    expect(anchorText({ repo: "github.com/acme/api", number: 12 })).toBe("github.com/acme/api #12");
    expect(anchorText("plain")).toBe("plain");
  });

  it("offers each alternative with the choice the node expects", () => {
    expect(alternatives({ alternatives: ["backoff", "queue"], recommended: 0 })).toEqual([
      { choice: 0, title: "backoff", recommended: true },
      { choice: 1, title: "queue", recommended: false },
    ]);
    expect(alternatives({ alternatives: ["backoff", "queue"], recommended: "queue" })[1]?.recommended).toBe(true);
    expect(
      alternatives({
        alternatives: [
          { id: "a", title: "Files" },
          { title: "No id" },
        ],
        recommended: 1,
      }),
    ).toEqual([
      { choice: "a", title: "Files", recommended: false },
      { choice: 1, title: "No id", recommended: true },
    ]);
    // An alternative given as an object may carry its rule.
    const rule = { kind: "layers", layers: ["web/**"] };
    expect(alternatives({ alternatives: [{ title: "Files", rule }, { title: "SQLite", rule: "odd" }], recommended: 0 })).toEqual([
      { choice: 0, title: "Files", recommended: true, rule },
      { choice: 1, title: "SQLite", recommended: false },
    ]);
    expect(alternatives({})).toEqual([]);
  });
});

// P15.22: in the details, people by name and plain labels; ids only in Technical details.
describe("inbox details: technical details", () => {
  it("shows no raw id, person id, sha256 or key id outside Technical details", async () => {
    const [passed, failed] = GATE_CONFLICT.conflict_events!;
    const disputed = {
      ...GATE_CONFLICT,
      target: TASK,
      target_title: "Pay without stock",
      gate_doc: { point: "close", strict: false, rules: [DECISION], evaluators: ["k_ci"] },
      keys: { k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false } },
      conflict_events: [
        { ...passed!, key: "k_ci", trusted: true },
        { ...failed!, key: "k_ci", trusted: true },
      ],
    };
    const queue = { ...QUEUE_ITEM, task_titles: { [TASK]: "Inbox view" } };
    show([SIGNAL_ITEM, DECISION_ITEM, PROPOSAL_ITEM, queue, ROLE_CONFLICT, disputed]);
    fireEvent.click(await screen.findByRole("button", { name: "Show: For your information" }));
    const all = await cards();
    all.forEach((card) => details(card));
    const outside = visibleText(document.body).replaceAll("@c0ffee12", ""); // an anchor names its commit
    const shortIds = [DECISION, SIGNAL, PROPOSAL, INITIATIVE, EVIDENCE, QUEUE, TASK, FIRST, SECOND, id("9")].map((i) => i.slice(7, 15));
    for (const hidden of [/p_[a-z]/, /sha256/, /\bk_ci\b/, /c1c1c1c1/, ...shortIds]) {
      const at = outside.search(hidden);
      expect(at === -1 ? "" : outside.slice(Math.max(0, at - 120), at + 20)).toBe("");
    }
    const folds = screen.getAllByTestId("technical") as HTMLDetailsElement[];
    expect(folds.every((fold) => !fold.open)).toBe(true);
    const inside = folds.map((fold) => fold.textContent).join(" ");
    for (const shown of [DECISION, SIGNAL, PROPOSAL, INITIATIVE, EVIDENCE, QUEUE, TASK, FIRST, "k_ci", "p_bea", "c1c1c1c1c1"]) {
      expect(inside).toContain(shown);
    }
  });
});
