// The layout of the Decisions map (tasks "Decision graph (2/4)" and "(6/6)"):
// where each decision and edge goes. Everything here is drawn from the graph core
// computes (`agatha_core.decision_graph`); this only places it, it decides
// nothing about the log.
//
// A vertical graph, as `git log --graph` draws one (docs/decisions/0200): one row
// per decision, newest first, under a separator per day; one column (a rail) per
// area where the graph has task 5/6's areas, in core's order; else per
// initiative, the Team column (decisions no task implements) first, then the
// initiatives in the order their first decision appears; a decision implemented in
// several initiatives sits in the first one's. Order, not a time scale: a day's
// decisions would pile up on a scale, and order is what a return is about (what
// came after a decision). Each row carries the decision's short title, state and
// date beside its node, so the graph reads without hovering. The rows' heights
// come from the page (titles wrap on a phone); this module gives the columns, the
// rows and the edges, and the shape of an edge between two points.

import type { DecisionGraphView, DecisionNodeState, GraphDecision, GraphEdge, GraphMerge, GraphTimelineEntry } from "./api";

export const STATES: readonly DecisionNodeState[] = ["proposed", "signed", "rejected", "superseded", "conflicted"];
// The states the filter always offers; `conflicted` only when a decision is.
export const USUAL_STATES: readonly DecisionNodeState[] = ["proposed", "signed", "rejected", "superseded"];

// The column of decisions that no task implements.
export const TEAM_LANE = "team";

// The horizontal geometry of the rails, in px; rows are as tall as their text.
export const GEOMETRY = {
  rail: 22,
  // Room left of the first rail and right of the last: an edge between two
  // decisions of one column bows out to the left of its rail.
  railPad: 20,
  radius: 6,
} as const;

// A short title is the start of the subject, at most this many characters.
export const SHORT_TITLE = 60;
// A part before the first colon shorter than this is a label ("Spec question
// 0013", "P15.2", "Hosted MVP (C0.1)"): the short title keeps the clause after it.
const LABEL = 28;

export interface Filters {
  states: ReadonlySet<string>;
  // null: every column; TEAM_LANE or an initiative id.
  lane: string | null;
  text: string;
}

export const NO_FILTERS: Filters = { states: new Set(STATES), lane: null, text: "" };

export function when(decision: GraphDecision): number {
  return decision.decided_at ?? decision.proposed_at;
}

/** The decisions in time order; ties keep core's order (proposal order). */
export function inTime(decisions: readonly GraphDecision[]): GraphDecision[] {
  return decisions
    .map((decision, index) => ({ decision, index }))
    .sort((a, b) => when(a.decision) - when(b.decision) || a.index - b.index)
    .map((each) => each.decision);
}

/** The decisions newest first: the order of the map and of the list. */
export function newestFirst(decisions: readonly GraphDecision[]): GraphDecision[] {
  return inTime(decisions).reverse();
}

// Where `text` may be cut at one of `marks`: never inside brackets, quotes or code.
function cuts(text: string, marks: readonly string[]): number[] {
  const found: number[] = [];
  let depth = 0;
  let quoted = false;
  let code = false;
  for (let i = 0; i < text.length; i += 1) {
    const c = text[i];
    if (c === "`") {
      code = !code;
    } else if (!code && c === '"') {
      quoted = !quoted;
    } else if (!code && !quoted && (c === "(" || c === "[" || c === "{")) {
      depth += 1;
    } else if (!code && !quoted && (c === ")" || c === "]" || c === "}")) {
      depth = Math.max(0, depth - 1);
    } else if (depth === 0 && !quoted && !code && marks.some((mark) => text.startsWith(mark, i))) {
      found.push(i);
    }
  }
  return found;
}

function upTo(text: string, marks: readonly string[]): string {
  const at = cuts(text, marks)[0];
  return at === undefined ? text : text.slice(0, at);
}

// At most SHORT_TITLE characters and an ellipsis: cut at the last comma or
// semicolon that keeps half of it, else at a word; no dangling punctuation,
// opening bracket, quote or code span.
function fit(text: string, max = SHORT_TITLE): string {
  if (text.length <= max) {
    return text;
  }
  const clause = cuts(text, [", ", "; "]).filter((at) => at >= max / 2 && at < max).at(-1);
  let cut = text.slice(0, clause ?? max - 1);
  const space = cut.lastIndexOf(" ");
  if (clause === undefined && space > 0) {
    cut = cut.slice(0, space);
  }
  const count = (c: string) => cut.split(c).length - 1;
  for (const mark of ["`", '"']) {
    if (count(mark) % 2 === 1) {
      cut = cut.slice(0, cut.lastIndexOf(mark));
    }
  }
  if (count("(") > count(")")) {
    cut = cut.slice(0, cut.lastIndexOf("("));
  }
  return `${cut.replace(/[\s,;:.—–(\[{-]+$/u, "")}…`;
}

/** A decision's short title (docs/decisions/0200): the subject when it is short;
 * else its part before the first colon, dash, semicolon or sentence end, and
 * after a label ("Spec question 0013: …") the clause that follows it; at most
 * SHORT_TITLE characters, with an ellipsis when cut inside a clause. Always the start of the subject, so the full subject, which the
 * row's name, its tooltip and the panel give, contains it. */
export function shortTitle(subject: string): string {
  const text = subject.replace(/\s+/g, " ").trim();
  if (text.length <= SHORT_TITLE) {
    return text;
  }
  const head = upTo(text, [": ", " — ", " – ", "; ", ". ", "? "]);
  const separator = [": ", " — ", " – "].find((mark) => text.startsWith(mark, head.length));
  // A long part, or a whole sentence, stands on its own.
  if (head.length >= LABEL || separator === undefined) {
    return fit(text.startsWith("? ", head.length) ? `${head}?` : head);
  }
  const clause = upTo(text.slice(head.length + separator.length), [": ", " — ", " – ", "; ", ". ", "? "]);
  return fit(`${head}${separator}${clause}`.trimEnd());
}

/** A short label for a tag (an initiative on a row): the part of `text` before
 * its first colon or dash, at most 28 characters. */
export function shortLabel(text: string): string {
  const clean = text.replace(/\s+/g, " ").trim();
  return fit(upTo(clean, [": ", " — ", " – "]), 28);
}

export function laneOf(decision: GraphDecision): string {
  return decision.initiatives[0] ?? TEAM_LANE;
}

// Case and accents aside: "decisión" matches "decision".
function folded(text: string): string {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

export function matches(decision: GraphDecision, filters: Filters): boolean {
  // A state the page does not know yet is never filtered out.
  if ((STATES as readonly string[]).includes(decision.state) && !filters.states.has(decision.state)) {
    return false;
  }
  if (filters.lane !== null) {
    const inLane = filters.lane === TEAM_LANE ? laneOf(decision) === TEAM_LANE : decision.initiatives.includes(filters.lane);
    if (!inLane) {
      return false;
    }
  }
  const text = folded(filters.text.trim());
  return text === "" || folded(decision.subject).includes(text);
}

/** The column a decision is drawn in: the initiative a filter names, else its own. */
export function laneFor(decision: GraphDecision, filters: Filters): string {
  return filters.lane ?? laneOf(decision);
}

/** Whether the graph has task 5/6's areas: then the columns are areas, and
 * initiatives only a filter. */
export function byArea(view: DecisionGraphView): boolean {
  return view.areas !== undefined;
}

/** A decision's column: its area where the graph has areas, else its lane. */
export function columnFor(view: DecisionGraphView, decision: GraphDecision, filters: Filters): string {
  return byArea(view) ? (decision.area ?? "other") : laneFor(decision, filters);
}

// The edges of lineage: a decision builds on, or supersedes, an earlier one.
const LINEAGE = new Set(["builds_on", "supersedes"]);

function walk(view: DecisionGraphView, from: Iterable<string>, up: boolean): Set<string> {
  const next = new Map<string, string[]>();
  for (const edge of view.edges) {
    if (LINEAGE.has(edge.kind)) {
      const [a, b] = up ? [edge.from, edge.to] : [edge.to, edge.from];
      next.set(a, [...(next.get(a) ?? []), b]);
    }
  }
  const seen = new Set<string>();
  const queue = [...from];
  while (queue.length > 0) {
    for (const id of next.get(queue.shift() as string) ?? []) {
      if (!seen.has(id)) {
        seen.add(id);
        queue.push(id);
      }
    }
  }
  return seen;
}

/** The path to the present (decision 22aa7fc0): the decisions core marks
 * `on_path` (in force, or an ancestor of one); null for a graph without lineage
 * (an older node). */
export function pathToPresent(view: DecisionGraphView): Set<string> | null {
  if (view.decisions.every((d) => d.on_path === undefined)) {
    return null;
  }
  return new Set(view.decisions.filter((d) => d.on_path === true).map((d) => d.id));
}

/** What led to a selected decision (its ancestors) and what came after it (its
 * descendants), through the `builds_on` and `supersedes` edges core draws, to
 * light them on the graph; the panel's list is core's (`.../led-to`). */
export function lineage(view: DecisionGraphView, id: string): { before: Set<string>; after: Set<string> } {
  return { before: walk(view, [id], true), after: walk(view, [id], false) };
}

/** The initiatives the graph names, in the order their first decision appears. */
export function initiativeLanes(view: DecisionGraphView): string[] {
  const seen: string[] = [];
  for (const decision of inTime(view.decisions)) {
    for (const initiative of decision.initiatives) {
      if (!seen.includes(initiative)) {
        seen.push(initiative);
      }
    }
  }
  return seen;
}

export interface DayRow {
  kind: "day";
  // An instant of the day.
  at: number;
  // The merges of that day, decisions or not.
  merges: number;
}

export interface DecisionRow {
  kind: "decision";
  decision: GraphDecision;
  // Index in `columns`.
  column: number;
  // After the selected decision's point: what a return to it would undo.
  after: boolean;
}

// Where the selected decision's point falls among the rows.
export interface PointRow {
  kind: "point";
  merge: GraphMerge;
}

export type Row = DayRow | DecisionRow | PointRow;

export interface PlacedEdge {
  edge: GraphEdge;
  from: DecisionRow;
  to: DecisionRow;
}

export interface MapLayout {
  // Lane ids: TEAM_LANE or an initiative.
  columns: string[];
  // Newest first.
  rows: Row[];
  edges: PlacedEdge[];
  // The width of the rails, from the left edge to the text.
  railsWidth: number;
}

function dayKey(ms: number): string {
  return new Date(ms).toDateString();
}

// The spacing of the rails and the room left of the first one.
export interface Rails {
  rail: number;
  pad: number;
}

export const FULL_RAILS: Rails = { rail: GEOMETRY.rail, pad: GEOMETRY.railPad };

/** The rails for a graph `width` px wide: full spacing while they take at most
 * 40% of it (or before the page is measured), else closer, never under 14 px, so
 * ten areas on a phone leave the titles their room. */
export function rails(width: number, columns: number): Rails {
  const room = width * 0.4;
  if (width === 0 || columns <= 1 || 2 * FULL_RAILS.pad + (columns - 1) * FULL_RAILS.rail <= room) {
    return FULL_RAILS;
  }
  const pad = 14;
  return { pad, rail: Math.min(FULL_RAILS.rail, Math.max(14, Math.floor((room - 2 * pad) / (columns - 1)))) };
}

/** The x of a column's rail. */
export function railX(column: number, r: Rails = FULL_RAILS): number {
  return r.pad + column * r.rail;
}

/** The width of the rails, from the left edge to the text. */
export function railsWidth(columns: number, r: Rails = FULL_RAILS): number {
  return 2 * r.pad + Math.max(0, columns - 1) * r.rail;
}

/** Places the decisions `shown` (any order); `selected` adds its point. */
export function layout(view: DecisionGraphView, shown: readonly GraphDecision[], filters: Filters, selected: GraphDecision | null = null): MapLayout {
  const decisions = newestFirst(shown);
  const column = (d: GraphDecision) => columnFor(view, d, filters);
  const present = new Set(decisions.map(column));
  const order = byArea(view) ? (view.areas ?? []).map((area) => area.id) : [TEAM_LANE, ...initiativeLanes(view)];
  for (const id of byArea(view) ? present : filters.lane === null ? [] : [filters.lane]) {
    if (!order.includes(id)) {
      order.push(id);
    }
  }
  const columns = order.filter((id) => present.has(id));
  const merges = new Map<string, number>();
  for (const entry of view.timeline) {
    const key = dayKey(entry.merged_at);
    merges.set(key, (merges.get(key) ?? 0) + 1);
  }
  const point = selected?.point ?? null;
  const rows: Row[] = [];
  let day: string | null = null;
  let pointPlaced = point === null;
  for (const decision of decisions) {
    const at = when(decision);
    const key = dayKey(at);
    const opensDay = key !== day;
    const reachesPoint = !pointPlaced && point !== null && at <= point.merged_at;
    if (reachesPoint && !(opensDay && dayKey(point.merged_at) === key)) {
      rows.push({ kind: "point", merge: point });
      pointPlaced = true;
    }
    if (opensDay) {
      rows.push({ kind: "day", at, merges: merges.get(key) ?? 0 });
      day = key;
    }
    if (reachesPoint && !pointPlaced && point !== null) {
      rows.push({ kind: "point", merge: point });
      pointPlaced = true;
    }
    rows.push({ kind: "decision", decision, column: columns.indexOf(column(decision)), after: !pointPlaced });
  }
  if (!pointPlaced && point !== null) {
    rows.push({ kind: "point", merge: point });
  }
  const byId = new Map(rows.flatMap((row) => (row.kind === "decision" ? [[row.decision.id, row] as const] : [])));
  const edges: PlacedEdge[] = [];
  for (const edge of view.edges) {
    const from = byId.get(edge.from);
    const to = byId.get(edge.to);
    if (from !== undefined && to !== undefined) {
      edges.push({ edge, from, to });
    }
  }
  return { columns, rows, edges, railsWidth: railsWidth(columns.length) };
}

// Edge kinds with a direction: an arrow ends just outside the decision it points
// to (the one replaced, returned to, built on).
const DIRECTED = new Set(["supersedes", "returns_to", "builds_on"]);

/** The SVG path of an edge from one node to another. Across columns, an S from
 * one rail to the other; within a column, a bow left of the rail, so it is never
 * read as the rail itself. */
export function edgePath(from: { x: number; y: number }, to: { x: number; y: number }, kind: string, spacing: Rails = FULL_RAILS): string {
  const r = GEOMETRY.radius;
  const gap = DIRECTED.has(kind) ? 3 : 0;
  if (from.x === to.x) {
    // Within the room left of the first rail.
    const bow = r + 2 + Math.min(Math.max(0, spacing.pad - r - 6), Math.abs(to.y - from.y) / 30);
    const x = from.x;
    const round = (n: number) => Math.round(n * 10) / 10;
    return `M ${x - r} ${from.y} C ${round(x - bow)} ${from.y}, ${round(x - bow)} ${to.y}, ${x - r - gap} ${to.y}`;
  }
  const mid = (from.y + to.y) / 2;
  const end = gap === 0 ? to.y : to.y + (to.y < from.y ? 1 : -1) * (r + gap);
  return `M ${from.x} ${from.y} C ${from.x} ${mid}, ${to.x} ${mid}, ${to.x} ${end}`;
}

/** Where an arrow key moves the focus on the map: up and down the rows, left and
 * right to the nearest decision of the column beside, Home and End to the first
 * and last. null: the key does not move it. */
export function step(placed: MapLayout, current: string, key: string): string | null {
  const rows = placed.rows.flatMap((row) => (row.kind === "decision" ? [row] : []));
  const at = rows.findIndex((row) => row.decision.id === current);
  if (at < 0 || rows.length === 0) {
    return rows[0]?.decision.id ?? null;
  }
  const here = rows[at] as DecisionRow;
  switch (key) {
    case "ArrowDown":
      return rows[Math.min(at + 1, rows.length - 1)]?.decision.id ?? null;
    case "ArrowUp":
      return rows[Math.max(at - 1, 0)]?.decision.id ?? null;
    case "Home":
      return rows[0]?.decision.id ?? null;
    case "End":
      return rows[rows.length - 1]?.decision.id ?? null;
    case "ArrowLeft":
    case "ArrowRight": {
      const column = here.column + (key === "ArrowLeft" ? -1 : 1);
      let best: number | null = null;
      rows.forEach((row, index) => {
        if (row.column === column && (best === null || Math.abs(index - at) < Math.abs(best - at))) {
          best = index;
        }
      });
      return best === null ? current : (rows[best] as DecisionRow).decision.id;
    }
    default:
      return null;
  }
}

export interface AfterGroups {
  // Each decision the merges carry, in the order of its newest merge, with them.
  decisions: { id: string; merges: GraphTimelineEntry[] }[];
  // The merges that carry no decision, newest first.
  plain: GraphTimelineEntry[];
}

/** "What came after" a decision, by the decisions its merges (newest first) carry;
 * a merge that carries two decisions is under both. */
export function groupAfter(merges: readonly GraphTimelineEntry[]): AfterGroups {
  const decisions: AfterGroups["decisions"] = [];
  const plain: GraphTimelineEntry[] = [];
  for (const merge of merges) {
    if (merge.decisions.length === 0) {
      plain.push(merge);
    }
    for (const id of merge.decisions) {
      const group = decisions.find((each) => each.id === id);
      if (group === undefined) {
        decisions.push({ id, merges: [merge] });
      } else {
        group.merges.push(merge);
      }
    }
  }
  return { decisions, plain };
}

/** A pull request's page, where its host is known (GitHub); else null. */
export function prHref(repo: string, number: number): string | null {
  return repo.startsWith("github.com/") ? `https://${repo}/pull/${number}` : null;
}
