// The layout of the Decisions map: short titles, rows newest first with day
// separators, columns, edges and arrow keys. `fixtures/decision-graph.json` is
// `agatha_core.decision_graph` on the Map log of core/tests/test_decision_graph.py
// (a test there checks the file is core's output).
import { describe, expect, it } from "vitest";

import type { DecisionGraphView } from "./api";
import {
  GEOMETRY,
  NO_FILTERS,
  TEAM_LANE,
  edgePath,
  groupAfter,
  inTime,
  initiativeLanes,
  layout,
  lineage,
  matches,
  newestFirst,
  pathToPresent,
  prHref,
  railX,
  rails,
  shortLabel,
  shortTitle,
  step,
} from "./decisionMap";
import AFTER from "./fixtures/decision-after.json";
import LINEAGE from "./fixtures/decision-graph-lineage.json";
import FIXTURE from "./fixtures/decision-graph.json";

// The Map log as an older node drew it, before areas and lineage (record 0198):
// one column per initiative.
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
const idOf = (subject: string) => VIEW.decisions.find((d) => d.subject === subject)?.id ?? "";
const subjectOf = (id: string) => VIEW.decisions.find((d) => d.id === id)?.subject;
const initiativeNamed = (title: string) => Object.entries(VIEW.initiatives).find(([, i]) => i.title === title)?.[0] ?? "";
const I = initiativeNamed("I");
const WEB = initiativeNamed("Web");
const IN_TIME = ["Pick", "Cache", "Store", "Rejected", "Late", "Store v2", "Theme", "Sidebar", "Weekly releases"];
const NEWEST = [...IN_TIME].reverse();
const decisionRows = (placed: ReturnType<typeof layout>) => placed.rows.flatMap((row) => (row.kind === "decision" ? [row] : []));

describe("short titles", () => {
  it("keeps a subject of 60 characters or fewer as it is", () => {
    expect(shortTitle("Drafts follow the person, not the machine")).toBe("Drafts follow the person, not the machine");
    expect(shortTitle("  P15.2:   how long a local web session lasts ")).toBe("P15.2: how long a local web session lasts");
  });

  it("cuts a long subject at its first colon or dash", () => {
    expect(shortTitle("core must not depend on node: the event format, signatures and the projection stay free of the node (CLAUDE.md, invariant 1)")).toBe(
      "core must not depend on node",
    );
    expect(shortTitle("P15.16: information architecture of the web app — main navigation, Board, Settings and Organizations")).toBe(
      "P15.16: information architecture of the web app",
    );
  });

  it("keeps a short label before the colon with the clause after it", () => {
    expect(shortTitle("Spec question 0013: conflicts in the inbox — what resolves a queue conflict, who sees it, role conflicts that never close")).toBe(
      "Spec question 0013: conflicts in the inbox",
    );
    expect(shortTitle("Hosted MVP (C0.3): the server node's identity and custody of encrypted content (briefs, rationale, summaries)")).toBe(
      "Hosted MVP (C0.3): the server node's identity and custody…",
    );
    expect(shortTitle("Sign-in: passkey only; access without a passkey comes from a link the admin copies and sends")).toBe("Sign-in: passkey only");
    // A comma does not end the clause: cut there, the ellipsis says so.
    expect(shortTitle('ClickUp connector: when a task counts as "worked in Agatha", so the poll stops updating it from ClickUp')).toBe(
      'ClickUp connector: when a task counts as "worked in Agatha"…',
    );
    expect(shortTitle("First customers: regulated companies, and consultancies and freelancers working for several companies")).toBe(
      "First customers: regulated companies…",
    );
    expect(shortTitle("Portal for clients and auditors is proprietary; roles observer and client and scope-read rules stay in the open spec")).toBe(
      "Portal for clients and auditors is proprietary",
    );
  });

  it("cuts at the first sentence, never inside brackets or code, and at a word with an ellipsis", () => {
    expect(
      shortTitle("Trust model of the agatha-gate GitHub Action on agathaOS (private repo, Free plan). On pull_request, a same-repository PR runs the workflow"),
    ).toBe("Trust model of the agatha-gate GitHub Action on agathaOS…");
    expect(shortTitle("Where the inbox (GET /inbox/{person}: one route) is computed: items, recipients and order, and what else")).toBe(
      "Where the inbox (GET /inbox/{person}: one route) is computed",
    );
    expect(shortTitle("What `agatha-scan index --repo DIR --commit SHA` indexes (phase 5 T2): the checkout in place")).toBe(
      "What `agatha-scan index --repo DIR --commit SHA` indexes…",
    );
    const long = shortTitle("Cryptographic identity of an agent session, beyond its person's node key (future version)");
    expect(long).toBe("Cryptographic identity of an agent session…");
    expect(long.length).toBeLessThanOrEqual(61);
  });

  it("gives an initiative a short label for a tag: its part before the colon or dash", () => {
    expect(shortLabel("Phase 15 — UI/UX of the open web app: design system, sign-in, signing, inbox, onboarding")).toBe("Phase 15");
    expect(shortLabel("Hosted MVP (phase 8 slice): sign at a domain, server node, deploy")).toBe("Hosted MVP (phase 8 slice)");
    expect(shortLabel("Web")).toBe("Web");
    expect(shortLabel("Pilot repository baseline and everything that a pilot needs first")).toBe("Pilot repository baseline…");
  });

  it("is always the start of the subject, so the full subject names it", () => {
    for (const decision of VIEW.decisions) {
      const short = shortTitle(decision.subject).replace(/…$/, "");
      expect(decision.subject.replace(/\s+/g, " ").trim().startsWith(short)).toBe(true);
    }
  });
});

describe("decision map layout", () => {
  it("orders decisions by when they were decided, else proposed", () => {
    expect(inTime(VIEW.decisions).map((d) => d.subject)).toEqual(IN_TIME);
    expect(newestFirst(VIEW.decisions).map((d) => d.subject)).toEqual(NEWEST);
    const pick = VIEW.decisions.find((d) => d.subject === "Pick")!;
    const later = { ...pick, decided_at: Date.UTC(2027, 0, 1) };
    expect(inTime(VIEW.decisions.map((d) => (d === pick ? later : d))).at(-1)?.subject).toBe("Pick");
  });

  it("gives one row per decision, newest first, under a separator per day with its merges", () => {
    const placed = layout(VIEW, VIEW.decisions, NO_FILTERS);
    expect(decisionRows(placed).map((row) => row.decision.subject)).toEqual(NEWEST);
    // A day separator opens each day; it counts the merges of that day.
    expect(placed.rows[0]?.kind).toBe("day");
    const days = placed.rows.flatMap((row) => (row.kind === "day" ? [row] : []));
    const dayOf = (ms: number) => new Date(ms).toDateString();
    expect(days.map((day) => dayOf(day.at))).toEqual([...new Set(NEWEST.map((s) => dayOf(VIEW.decisions.find((d) => d.subject === s)!.decided_at ?? VIEW.decisions.find((d) => d.subject === s)!.proposed_at)))]);
    for (const day of days) {
      expect(day.merges).toBe(VIEW.timeline.filter((entry) => dayOf(entry.merged_at) === dayOf(day.at)).length);
    }
  });

  it("puts each decision in the column of its first initiative, the Team column first", () => {
    const placed = layout(VIEW, VIEW.decisions, NO_FILTERS);
    expect(placed.columns).toEqual([TEAM_LANE, I, WEB]);
    expect(initiativeLanes(VIEW)).toEqual([I, WEB]);
    const column = Object.fromEntries(decisionRows(placed).map((row) => [row.decision.subject, placed.columns[row.column]]));
    expect(IN_TIME.map((s) => column[s])).toEqual([TEAM_LANE, I, I, TEAM_LANE, TEAM_LANE, I, WEB, WEB, TEAM_LANE]);
    expect(railX(0)).toBe(GEOMETRY.railPad);
    expect(railX(2)).toBe(GEOMETRY.railPad + 2 * GEOMETRY.rail);
    expect(placed.railsWidth).toBe(2 * GEOMETRY.railPad + 2 * GEOMETRY.rail);
  });

  it("keeps only the columns and edges of the decisions shown", () => {
    const signed = { ...NO_FILTERS, states: new Set(["signed"]) };
    const placed = layout(VIEW, VIEW.decisions.filter((d) => matches(d, signed)), signed);
    expect(decisionRows(placed).map((row) => row.decision.subject)).toEqual(["Sidebar", "Store v2", "Late", "Pick"]);
    // Store (superseded) is filtered out: the supersession goes with it.
    expect(placed.edges).toEqual([]);
    const both = { ...NO_FILTERS, states: new Set(["signed", "superseded"]) };
    const kept = layout(VIEW, VIEW.decisions.filter((d) => matches(d, both)), both);
    expect(kept.edges.map((edge) => edge.edge.kind)).toEqual(["supersedes"]);
    const web = { ...NO_FILTERS, lane: WEB };
    const one = layout(VIEW, VIEW.decisions.filter((d) => matches(d, web)), web);
    expect(one.columns).toEqual([WEB]);
    expect(decisionRows(one).map((row) => row.decision.subject)).toEqual(["Sidebar", "Theme"]);
  });

  it("marks where the selected decision's point falls, and the rows after it", () => {
    const store = VIEW.decisions.find((d) => d.subject === "Store")!;
    const placed = layout(VIEW, VIEW.decisions, NO_FILTERS, store);
    const at = placed.rows.findIndex((row) => row.kind === "point");
    expect(at).toBeGreaterThan(0);
    const point = placed.rows[at];
    expect(point?.kind === "point" && point.merge.number).toBe(store.point?.number);
    // Newest first: what came after the point is above it.
    const above = placed.rows.slice(0, at).flatMap((row) => (row.kind === "decision" ? [row.decision.subject] : []));
    expect(above).toEqual(["Weekly releases", "Sidebar", "Theme", "Store v2", "Late"]);
    expect(decisionRows(placed).filter((row) => row.after).map((row) => row.decision.subject)).toEqual(above);
    expect(layout(VIEW, VIEW.decisions, NO_FILTERS).rows.some((row) => row.kind === "point")).toBe(false);
  });

  it("searches subjects without case or accents", () => {
    const decision = { ...VIEW.decisions[0]!, subject: "Decisión sobre el servidor" };
    expect(matches(decision, { ...NO_FILTERS, text: "DECISION" })).toBe(true);
    expect(matches(decision, { ...NO_FILTERS, text: "servidor" })).toBe(true);
    expect(matches(decision, { ...NO_FILTERS, text: "postgres" })).toBe(false);
    const team = { ...NO_FILTERS, lane: TEAM_LANE };
    expect(VIEW.decisions.filter((d) => matches(d, team)).map((d) => d.subject)).toEqual(["Pick", "Rejected", "Late", "Weekly releases"]);
  });

  it("never filters out a state it does not know yet", () => {
    const later = { ...VIEW.decisions[0]!, state: "returned" as never };
    expect(matches(later, { ...NO_FILTERS, states: new Set<string>() })).toBe(true);
    expect(matches({ ...later, state: "conflicted" }, { ...NO_FILTERS, states: new Set<string>() })).toBe(false);
  });

  it("narrows the rails when many columns would take the text's room", () => {
    // Room for them (or not measured yet): the full spacing.
    expect(rails(0, 10)).toEqual({ rail: GEOMETRY.rail, pad: GEOMETRY.railPad });
    expect(rails(680, 10)).toEqual({ rail: GEOMETRY.rail, pad: GEOMETRY.railPad });
    expect(rails(340, 5)).toEqual({ rail: GEOMETRY.rail, pad: GEOMETRY.railPad });
    // tm_example's ten areas on a phone: closer rails, never under 14 px.
    const phone = rails(340, 10);
    expect(phone).toEqual({ rail: 14, pad: 14 });
    expect(railX(9, phone)).toBe(14 + 9 * 14);
    expect(rails(560, 10).rail).toBeGreaterThan(14);
    expect(rails(560, 10).rail).toBeLessThan(GEOMETRY.rail);
    // An edge within one column bows no further left than the margin allows.
    const bowed = edgePath({ x: 14, y: 400 }, { x: 14, y: 0 }, "supersedes", phone);
    const xs = [...bowed.matchAll(/(-?[\d.]+) -?[\d.]+/g)].map((m) => Number(m[1]));
    expect(Math.min(...xs)).toBeGreaterThanOrEqual(1);
  });

  it("draws an edge between rails, an arrow ending outside the decision it points to", () => {
    const r = GEOMETRY.radius;
    // Across columns: down from one node, then over to the other's rail.
    expect(edgePath({ x: 10, y: 100 }, { x: 54, y: 20 }, "supersedes")).toBe(`M 10 100 C 10 60, 54 60, 54 ${20 + r + 3}`);
    expect(edgePath({ x: 54, y: 20 }, { x: 10, y: 100 }, "supersedes")).toBe(`M 54 20 C 54 60, 10 60, 10 ${100 - r - 3}`);
    // In one column: a bow beside the rail, so it is never read as the rail itself.
    expect(edgePath({ x: 32, y: 100 }, { x: 32, y: 20 }, "supersedes")).toMatch(new RegExp(`^M ${32 - r} 100 C \\S+ 100, \\S+ 20, ${32 - r - 3} 20$`));
    // A link without a direction (a shared task, what a return reverted) ends on the node.
    expect(edgePath({ x: 10, y: 100 }, { x: 54, y: 20 }, "shares_task")).toBe("M 10 100 C 10 60, 54 60, 54 20");
  });

  it("moves by arrow keys: up and down the rows, sideways to the nearest decision of the next column, to the ends", () => {
    const placed = layout(VIEW, VIEW.decisions, NO_FILTERS);
    const move = (from: string, key: string) => {
      const to = step(placed, idOf(from), key);
      return to === null ? null : subjectOf(to);
    };
    expect(move("Store", "ArrowDown")).toBe("Cache");
    expect(move("Store", "ArrowUp")).toBe("Rejected");
    expect(move("Weekly releases", "ArrowUp")).toBe("Weekly releases");
    expect(move("Pick", "ArrowDown")).toBe("Pick");
    expect(move("Store", "Home")).toBe("Weekly releases");
    expect(move("Store", "End")).toBe("Pick");
    // Right to the nearest decision of the column on the right.
    expect(move("Rejected", "ArrowRight")).toBe("Store");
    expect(move("Store v2", "ArrowRight")).toBe("Theme");
    expect(move("Store v2", "ArrowLeft")).toBe("Late");
    expect(move("Pick", "ArrowLeft")).toBe("Pick");
    expect(move("Store", "a")).toBeNull();
  });

  it("groups what came after by the decisions its merges carry, and counts the merges that carry none", () => {
    const core = (AFTER as Record<string, { merges: DecisionGraphView["timeline"] }>)[idOf("Pick")]!;
    // Most merges of a real log carry no decision: one between two that do.
    const plain = { ...core.merges[1]!, number: 7, tasks: [], decisions: [] };
    const after = { merges: [core.merges[0]!, plain, ...core.merges.slice(1)] };
    const groups = groupAfter(after.merges);
    // In the order of each decision's newest merge; a merge carrying two decisions is under both.
    expect(groups.decisions.map((group) => [subjectOf(group.id), group.merges.map((m) => m.number)])).toEqual(
      after.merges
        .flatMap((m) => m.decisions)
        .filter((id, n, all) => all.indexOf(id) === n)
        .map((id) => [subjectOf(id), after.merges.filter((m) => m.decisions.includes(id)).map((m) => m.number)]),
    );
    expect(groups.plain.map((m) => m.number)).toEqual(after.merges.filter((m) => m.decisions.length === 0).map((m) => m.number));
    expect(groups.plain.map((m) => m.number)).toEqual([7]);
    expect(groupAfter([])).toEqual({ decisions: [], plain: [] });
  });

  it("links a pull request on GitHub, and names one elsewhere", () => {
    expect(prHref("github.com/acme/api", 12)).toBe("https://github.com/acme/api/pull/12");
    expect(prHref("gitlab.com/acme/api", 12)).toBeNull();
  });
});

// Areas and lineage: `fixtures/decision-graph-lineage.json` is core's graph of
// the Lineage log (core/tests/test_decision_graph.py, record 0198).
describe("decision map by area", () => {
  const VIEWED = LINEAGE as DecisionGraphView;
  const named = (subject: string) => VIEWED.decisions.find((d) => d.subject === subject)?.id ?? "";
  const subjects = (ids: Iterable<string>) => [...ids].map((id) => VIEWED.decisions.find((d) => d.id === id)?.subject).sort();

  it("draws one column per area, in core's order, when the graph has areas", () => {
    const placed = layout(VIEWED, VIEWED.decisions, NO_FILTERS);
    expect(placed.columns).toEqual((VIEWED.areas ?? []).map((area) => area.id));
    expect(placed.columns).toEqual(["spec", "core", "node", "docs", "(root)", "web", "other"]);
    const column = Object.fromEntries(decisionRows(placed).map((row) => [row.decision.subject, placed.columns[row.column]]));
    expect(column).toMatchObject({ "Event format": "spec", Store: "core", "Store v2": "core", "Node guide": "docs", "Workspace layout": "(root)" });
    // Filtered to one initiative, its decisions keep their areas.
    const board = VIEWED.decisions.find((d) => d.subject === "Board")!;
    const tagged = { ...VIEWED, decisions: VIEWED.decisions.map((d) => (d === board ? { ...d, initiatives: ["sha256:i"] } : d)) };
    const filters = { ...NO_FILTERS, lane: "sha256:i" };
    expect(layout(tagged, tagged.decisions.filter((d) => matches(d, filters)), filters).columns).toEqual(["web"]);
  });

  it("takes the path to the present from core's on_path", () => {
    expect(subjects(pathToPresent(VIEWED) ?? [])).toEqual(
      VIEWED.decisions.filter((d) => d.on_path === true).map((d) => d.subject).sort(),
    );
    expect(subjects(pathToPresent(VIEWED) ?? [])).not.toContain("Web inbox");
    // A graph without lineage (an older node) has no path.
    expect(pathToPresent(VIEW)).toBeNull();
  });

  it("finds what led to a decision and what came after it, through builds_on and supersedes", () => {
    const v2 = lineage(VIEWED, named("Store v2"));
    expect(subjects(v2.before)).toEqual(["Projection order", "Store"]);
    expect(subjects(v2.after)).toEqual(["Drop the cache", "Tune the store"]);
    expect(subjects(lineage(VIEWED, named("Node API")).after)).toEqual(["Node guide", "Web inbox"]);
    expect(subjects(lineage(VIEWED, named("Event format")).after)).toEqual([]);
  });
});
