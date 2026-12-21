// The Decisions map (tasks "Decision graph (2/4)" and "(6/6)", docs/decisions/0200):
// a project's decisions as a vertical graph, as `git log --graph` draws one. One
// row per decision, newest first, under a separator per day with its merges; one
// column (a rail) per initiative and one for the decisions no task implements,
// named in a staircase above the rails, so no name is cut. Each row shows the
// decision's short title, state and date beside its node; the full subject is its
// name, its tooltip and the panel's. A node's shape says its state (proposed
// hollow, signed filled, rejected crossed, superseded struck), so state is never
// told by color alone; an arrow goes from a decision to the one it superseded, a
// thin line joins two decisions that share a task.
// Selecting a decision opens a panel beside the graph (sticky on a wide screen,
// under it on a narrow one): its title links to its page, then its dates, chosen
// alternative, tasks, merges and point, and "What came after": the merges after
// its point, which a return to it would undo (`/decisions/{id}/after`), by the
// decisions they carry, the merges that carry none folded into a count. The graph
// marks its point and shades the rows after it.
// A return (task "Decision graph (4/4)", record 0196) is a decision too: a dashed
// arrow to the decision it returns to, a dotted line to each decision whose merges
// it reverted (once its task is done), a back arrow inside it and a dashed ring
// around what it reverted. The panel offers "Return to this decision" to a person
// who may sign one (ReturnToDecision.tsx), its only control that writes.
// Filters by state, initiative and subject; a list view is the text alternative
// of the map. Arrow keys move between rows (one Tab stop for the whole map).
// Everything comes from `GET /api/t/{team}/decision-graph` (core's
// `agatha_core.decision_graph`). Links: `?project=`, `?view=list`, `?decision=<id>`.

import {
  type KeyboardEvent,
  type ReactNode,
  type RefObject,
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { type Api, ApiError, type DecisionAfterView, type DecisionGraphView, type GraphDecision, type LedToView } from "./api";
import {
  type DecisionRow,
  type Filters,
  GEOMETRY,
  type MapLayout,
  NO_FILTERS,
  STATES,
  byArea,
  TEAM_LANE,
  USUAL_STATES,
  edgePath,
  groupAfter,
  initiativeLanes,
  laneFor,
  layout,
  lineage,
  matches,
  newestFirst,
  pathToPresent,
  type Rails,
  railX,
  rails,
  railsWidth,
  shortLabel,
  shortTitle,
  step,
  when,
} from "./decisionMap";
import { Message, describe } from "./feedback";
import { type Locale, type Translate, stateTitle } from "./i18n";
import { Merged, PrLink, formatDate, prName, reasonText } from "./mergeLinks";
import { shortId } from "./present";
import { WorkHead, useProjectView } from "./project";
import type { Refreshable } from "./refresh";
import { type ReturnApi, ReturnSection } from "./ReturnToDecision";
import { DECISIONS_PATH, decisionPath, initiativePath, taskPath } from "./routes";
import { implementationTitle } from "./tasks";
import { Button, EmptyState, NoTeam } from "./ui";
import type { Credentials } from "./webauthn";

export type DecisionsApi = Pick<Api, "info" | "members" | "decisionGraph" | "decisionAfter" | "decisionLedTo"> & ReturnApi & Refreshable;

export type Mode = "map" | "list";

// From this width the panel sits beside the graph (styles.css).
const WIDE = "(min-width: 72rem)";

function formatDay(ms: number, locale: Locale): string {
  return new Intl.DateTimeFormat(locale, { month: "short", day: "numeric" }).format(new Date(ms));
}

/** A state's shape, centered on 0,0: proposed hollow, signed filled, rejected
 * crossed and dashed, superseded faded and struck through, conflicted a diamond;
 * a state not known yet is hollow. */
function Shape(props: { state: string; r: number }) {
  const { state, r } = props;
  const k = r * 0.55;
  switch (state) {
    case "signed":
      return <circle className="dmap-shape signed" r={r} />;
    case "rejected":
      return (
        <g className="dmap-shape rejected">
          <circle r={r} />
          <path d={`M ${-k} ${-k} L ${k} ${k} M ${k} ${-k} L ${-k} ${k}`} />
        </g>
      );
    case "superseded":
      return (
        <g className="dmap-shape superseded">
          <circle r={r} />
          <path d={`M ${-r - 3} 0 L ${r + 3} 0`} />
        </g>
      );
    case "conflicted":
      return <path className="dmap-shape conflicted" d={`M 0 ${-r - 1} L ${r + 1} 0 L 0 ${r + 1} L ${-r - 1} 0 z`} />;
    default:
      return <circle className="dmap-shape proposed" r={r} />;
  }
}

// A return's mark: a back arrow inside its shape.
function ReturnMark() {
  return <path className="dmap-return-mark" d="M 2 -2.5 L -1.5 0 L 2 2.5" />;
}

// A subject as a row shows it: its short title, the rest hidden for screen
// readers, so the row's name is the whole subject.
function Subject(props: { subject: string }) {
  return <Shortened text={props.subject} short={shortTitle} />;
}

// A text by its short form, which is always its start (shortTitle, shortLabel):
// the rest visually hidden, so what screen readers read holds what is shown
// (WCAG 2.5.3).
function Shortened(props: { text: string; short: (text: string) => string }) {
  const text = props.text.replace(/\s+/g, " ").trim();
  const short = props.short(text);
  const cut = short.endsWith("…") ? short.slice(0, -1) : short;
  if (cut === text) {
    return <>{text}</>;
  }
  return (
    <>
      {cut}
      {short !== cut && <span aria-hidden="true">…</span>}
      <span className="visually-hidden">{text.slice(cut.length)}</span>
    </>
  );
}

function Glyph(props: { state: string }) {
  return (
    <svg className="dmap-glyph" viewBox="-11 -11 22 22" width="18" height="18" aria-hidden="true" focusable="false">
      <Shape state={props.state} r={7} />
    </svg>
  );
}

// What a return does to a decision: "Returns to Late", "Reverted by a return".
function extras(decision: GraphDecision, names: Names, t: Translate): string[] {
  const parts: string[] = [];
  if (decision.returns_to !== null) {
    parts.push(t("decisions.nodeReturn", { subject: names.short(decision.returns_to) }));
  }
  if (decision.reverted_by.length > 0) {
    parts.push(t("decisions.nodeReverted"));
  }
  return parts;
}

// Edge kinds drawn with a style of their own; any other kind is drawn dotted, as "other".
const EDGE_KINDS = ["supersedes", "shares_task", "returns_to", "reverts", "builds_on"];

const ARROWS: Record<string, string> = {
  supersedes: "url(#dmap-arrow)",
  returns_to: "url(#dmap-return-arrow)",
  builds_on: "url(#dmap-thin-arrow)",
};

// The edges of lineage, lit with the decisions they join.
const LINEAGE = new Set(["builds_on", "supersedes"]);

// What the graph lights up (decision 22aa7fc0): the path to the present, or what
// led to the selected decision and what came after it; the rest is dimmed.
type Light = { kind: "path"; ids: Set<string> } | { kind: "lineage"; self: string; before: Set<string>; after: Set<string> };

function lit(light: Light | null, id: string): boolean {
  if (light === null) {
    return true;
  }
  return light.kind === "path" ? light.ids.has(id) : id === light.self || light.before.has(id) || light.after.has(id);
}

// Why a row is lit, in words, for its name: never told by the dimming alone.
function lightText(light: Light | null, id: string, t: Translate): string | null {
  if (light === null) {
    return null;
  }
  if (light.kind === "path") {
    return light.ids.has(id) ? t("decisions.nodePath") : null;
  }
  return light.before.has(id) ? t("decisions.nodeBefore") : light.after.has(id) ? t("decisions.nodeLater") : null;
}

interface Names {
  lane: (id: string) => string;
  // A column: an area ("web/") where the graph has areas, else a lane.
  column: (id: string) => string;
  subject: (id: string) => string;
  short: (id: string) => string;
  task: (id: string) => string;
}

function useNames(view: DecisionGraphView, t: Translate): Names {
  return useMemo(() => {
    const subjects = new Map(view.decisions.map((d) => [d.id, d.subject]));
    const lane = (id: string) => (id === TEAM_LANE ? t("decisions.teamLane") : (view.initiatives[id]?.title ?? shortId(id)));
    return {
      lane,
      column: (id) => {
        if (!byArea(view)) {
          return lane(id);
        }
        return id === "other" ? t("decisions.area.other") : id === "(root)" ? t("decisions.area.root") : `${id}/`;
      },
      subject: (id) => subjects.get(id) ?? shortId(id),
      short: (id) => {
        const subject = subjects.get(id);
        return subject === undefined ? shortId(id) : shortTitle(subject);
      },
      task: (id) => view.tasks?.[id]?.title ?? t("decisions.task", { short: shortId(id) }),
    };
  }, [view, t]);
}

function Toolbar(props: {
  view: DecisionGraphView;
  filters: Filters;
  onFilters: (filters: Filters) => void;
  // null: the graph has no lineage, so no path to show.
  path: boolean | null;
  onPath: (on: boolean) => void;
  mode: Mode;
  onMode: (mode: Mode) => void;
  names: Names;
  locale: Locale;
  t: Translate;
}) {
  const { view, filters, onFilters, mode, onMode, names, locale, t } = props;
  const counts = new Map<string, number>();
  for (const decision of view.decisions) {
    counts.set(decision.state, (counts.get(decision.state) ?? 0) + 1);
  }
  const toggle = (state: string) => {
    const states = new Set(filters.states);
    if (states.has(state)) {
      states.delete(state);
    } else {
      states.add(state);
    }
    onFilters({ ...filters, states });
  };
  return (
    <div className="dmap-toolbar" role="search" aria-label={t("decisions.toolbar")} data-testid="dmap-toolbar">
      <fieldset className="dmap-states">
        <legend>{t("decisions.states")}</legend>
        {STATES.filter((state) => USUAL_STATES.includes(state) || counts.has(state)).map((state) => (
          <label key={state} className="dmap-check">
            <input type="checkbox" checked={filters.states.has(state)} onChange={() => toggle(state)} />
            <Glyph state={state} />
            <span>{`${stateTitle(locale, state)} (${counts.get(state) ?? 0})`}</span>
          </label>
        ))}
      </fieldset>
      <label className="dmap-field">
        <span>{t("decisions.initiative")}</span>
        <select value={filters.lane ?? ""} onChange={(e) => onFilters({ ...filters, lane: e.target.value === "" ? null : e.target.value })}>
          <option value="">{t("decisions.allInitiatives")}</option>
          <option value={TEAM_LANE}>{names.lane(TEAM_LANE)}</option>
          {initiativeLanes(view).map((id) => (
            <option key={id} value={id}>
              {names.lane(id)}
            </option>
          ))}
        </select>
      </label>
      <label className="dmap-field">
        <span>{t("decisions.search")}</span>
        <input type="search" value={filters.text} placeholder={t("decisions.searchHint")} onChange={(e) => onFilters({ ...filters, text: e.target.value })} />
      </label>
      {props.path !== null && (
        <label className="dmap-check dmap-path">
          <input type="checkbox" checked={props.path} onChange={(e) => props.onPath(e.target.checked)} />
          <span>{t("decisions.path")}</span>
        </label>
      )}
      <div className="dmap-mode" role="group" aria-label={t("decisions.view")}>
        {(["map", "list"] as const).map((each) => (
          <button key={each} type="button" className="secondary" aria-pressed={mode === each} onClick={() => onMode(each)}>
            {t(each === "map" ? "decisions.map" : "decisions.list")}
          </button>
        ))}
      </div>
    </div>
  );
}

function Legend(props: { returns: boolean; lineage: boolean; t: Translate }) {
  const { t } = props;
  const item = (key: string, picture: ReactNode, text: string) => (
    <li key={key}>
      <svg viewBox="0 0 28 16" width="28" height="16" aria-hidden="true" focusable="false">
        {picture}
      </svg>
      {text}
    </li>
  );
  return (
    <ul className="dmap-legend" aria-label={t("decisions.legend")} data-testid="dmap-legend">
      {item("supersedes", <><path className="dmap-edge supersedes" d="M 2 8 L 20 8" /><path className="dmap-arrowhead" d="M 19 4 L 27 8 L 19 12 z" /></>, t("decisions.edge.supersedes"))}
      {item("shares_task", <path className="dmap-edge shares_task" d="M 2 8 L 26 8" />, t("decisions.edge.shares_task"))}
      {props.lineage && (
        <>
          {item("builds_on", <><path className="dmap-edge builds_on" d="M 2 8 L 21 8" /><path className="dmap-arrowhead thin" d="M 20 5 L 26 8 L 20 11 z" /></>, t("decisions.edge.builds_on"))}
          {item("path", <><circle className="dmap-halo" cx="14" cy="8" r="7" /><circle className="dmap-shape signed" cx="14" cy="8" r="4.5" /></>, t("decisions.legend.path"))}
        </>
      )}
      {item("point", <><rect className="dmap-after-swatch" x="0" y="0" width="28" height="8" /><path className="dmap-point-line" d="M 0 8.5 L 28 8.5" /></>, t("decisions.legend.point"))}
      {props.returns && (
        <>
          {item("returns_to", <><path className="dmap-edge returns_to" d="M 2 8 L 20 8" /><path className="dmap-return-arrowhead" d="M 19 4 L 27 8 L 19 12 z" /></>, t("decisions.edge.returns_to"))}
          {item("reverts", <path className="dmap-edge reverts" d="M 2 8 L 26 8" />, t("decisions.edge.reverts"))}
          {item("return", <g transform="translate(14 8)"><Shape state="signed" r={6} /><ReturnMark /></g>, t("decisions.legend.return"))}
          {item("reverted", <g transform="translate(14 8)"><Shape state="signed" r={5} /><circle className="dmap-reverted" r={7.5} /></g>, t("decisions.legend.reverted"))}
        </>
      )}
    </ul>
  );
}

/** The columns' names above the rails, as a staircase: each name starts at its
 * rail and runs to the right edge, wrapping there, so none is cut; the rails of
 * the names above it run down past it. */
function ColumnHeads(props: { view: DecisionGraphView; placed: MapLayout; spacing: Rails; names: Names; t: Translate }) {
  const { view, placed, spacing, names, t } = props;
  const head = (id: string) => {
    const area = view.areas?.find((each) => each.id === id);
    return area === undefined ? names.column(id) : t("decisions.areaHead", { area: names.column(id), count: area.decisions });
  };
  return (
    <ol className="dmap-heads" aria-label={t("decisions.columns")} data-testid="dmap-heads">
      {placed.columns.map((id, column) => {
        const before = placed.columns.slice(0, column).map((_, n) => railX(n, spacing));
        return (
          <li
            key={id}
            style={{
              paddingInlineStart: railX(column, spacing) + 12,
              backgroundImage: before.map(() => "linear-gradient(var(--line), var(--line))").join(", ") || undefined,
              backgroundPosition: before.map((x) => `${x - 0.5}px 0`).join(", ") || undefined,
              backgroundSize: before.map(() => "1.5px 100%").join(", ") || undefined,
            }}
            data-column={id}
          >
            <span className="dmap-head-corner" style={{ insetInlineStart: railX(column, spacing) - 0.75 }} aria-hidden="true" />
            {head(id)}
          </li>
        );
      })}
    </ol>
  );
}

// Where each row's node sits: the middle of its title's first line, from the top
// of the rows. Titles wrap on a narrow screen, so this is read from the page.
function useRowCenters(rows: RefObject<HTMLOListElement | null>, placed: MapLayout): { ys: Map<string, number>; height: number; width: number } {
  const [measured, setMeasured] = useState<{ ys: Map<string, number>; height: number; width: number }>({ ys: new Map(), height: 0, width: 0 });
  const measure = useCallback(() => {
    const list = rows.current;
    if (list === null) {
      return;
    }
    const top = list.getBoundingClientRect().top;
    const ys = new Map<string, number>();
    for (const anchor of list.querySelectorAll<HTMLElement>("[data-anchor]")) {
      const line = anchor.getClientRects()[0] ?? anchor.getBoundingClientRect();
      ys.set(anchor.dataset.anchor ?? "", Math.round(line.top - top + line.height / 2));
    }
    const height = list.scrollHeight;
    const width = list.clientWidth;
    setMeasured((was) =>
      was.height === height && was.width === width && was.ys.size === ys.size && [...ys].every(([id, y]) => was.ys.get(id) === y)
        ? was
        : { ys, height, width },
    );
  }, [rows]);
  useLayoutEffect(measure, [measure, placed]);
  useEffect(() => {
    const list = rows.current;
    if (list === null || typeof ResizeObserver === "undefined") {
      return;
    }
    const watch = new ResizeObserver(measure);
    watch.observe(list);
    return () => watch.disconnect();
  }, [rows, measure]);
  return measured;
}

function MapView(props: {
  view: DecisionGraphView;
  placed: MapLayout;
  light: Light | null;
  selected: GraphDecision | null;
  focusable: string | null;
  onFocusNode: (id: string) => void;
  onSelect: (id: string) => void;
  onKey: (event: KeyboardEvent<HTMLButtonElement>, id: string) => void;
  nodes: RefObject<Map<string, HTMLButtonElement>>;
  names: Names;
  locale: Locale;
  t: Translate;
}) {
  const { view, placed, light, selected, names, locale, t } = props;
  const list = useRef<HTMLOListElement>(null);
  const areas = byArea(view);
  const { ys, height, width } = useRowCenters(list, placed);
  // Closer rails when many columns would take a phone's width (decisionMap.ts).
  const spacing = rails(width, placed.columns.length);
  const railsAt = railsWidth(placed.columns.length, spacing);
  const count = placed.rows.filter((row) => row.kind === "decision").length;
  const decisionRows = placed.rows.filter((row): row is DecisionRow => row.kind === "decision");
  // Opened on the decision a link names, where its panel is beside the graph;
  // else on the newest, at the top (on a phone the panel follows the graph).
  useEffect(() => {
    if (selected !== null && window.matchMedia?.(WIDE).matches === true) {
      props.nodes.current.get(selected.id)?.scrollIntoView?.({ block: "center" });
    }
    // Once, when the map is shown.
  }, []);
  const at = (row: DecisionRow) => ({ x: railX(row.column, spacing), y: ys.get(row.decision.id) ?? 0 });
  return (
    <div
      className="dmap-graph"
      role="group"
      aria-label={t("decisions.graph", { count, lanes: placed.columns.length })}
      aria-describedby="dmap-hint"
      data-testid="dmap"
      style={{ ["--text-start" as string]: `calc(${railsAt}px + var(--space-1))` }}
    >
      <ColumnHeads view={view} placed={placed} spacing={spacing} names={names} t={t} />
      <div className="dmap-rows-frame">
        <svg className="dmap-rails" width={railsAt} height={height} aria-hidden="true" focusable="false">
          <defs>
            <marker id="dmap-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path className="dmap-arrowhead" d="M 0 0 L 10 5 L 0 10 z" />
            </marker>
            <marker id="dmap-return-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
              <path className="dmap-return-arrowhead" d="M 0 0 L 10 5 L 0 10 z" />
            </marker>
            <marker id="dmap-thin-arrow" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto-start-reverse">
              <path className="dmap-arrowhead thin" d="M 0 0 L 10 5 L 0 10 z" />
            </marker>
          </defs>
          {placed.columns.map((id, column) => (
            <line key={id} className="dmap-rail" x1={railX(column, spacing)} x2={railX(column, spacing)} y1={0} y2={height} />
          ))}
          {placed.edges.map((edge) => {
            const related = selected !== null && (edge.edge.from === selected.id || edge.edge.to === selected.id);
            const kind = EDGE_KINDS.includes(edge.edge.kind) ? edge.edge.kind : "other";
            const both = lit(light, edge.edge.from) && lit(light, edge.edge.to);
            const on = light !== null && both && LINEAGE.has(edge.edge.kind);
            const tone = on ? " on" : light !== null && !both ? " dim" : "";
            return (
              <path
                key={`${edge.edge.kind} ${edge.edge.from} ${edge.edge.to}`}
                className={`dmap-edge ${kind}${related ? " related" : ""}${tone}`}
                d={edgePath(at(edge.from), at(edge.to), edge.edge.kind, spacing)}
                markerEnd={ARROWS[kind]}
                data-testid="dmap-edge"
                data-kind={edge.edge.kind}
              />
            );
          })}
          {decisionRows.map((row) => {
            const d = row.decision;
            const { x, y } = at(row);
            return (
              <g key={d.id} className={lit(light, d.id) ? "dmap-mark" : "dmap-mark dim"} transform={`translate(${x} ${y})`} data-id={d.id}>
                {d.id === selected?.id && <circle className="dmap-selected" r={GEOMETRY.radius + 5} />}
                {light !== null && lit(light, d.id) && d.id !== selected?.id && <circle className="dmap-halo" r={GEOMETRY.radius + 3.5} />}
                {d.reverted_by.length > 0 && <circle className="dmap-reverted" r={GEOMETRY.radius + 3.5} />}
                <Shape state={d.state} r={GEOMETRY.radius} />
                {d.returns_to !== null && <ReturnMark />}
              </g>
            );
          })}
        </svg>
        {/* One Tab stop for the rows; arrow keys move between them. */}
        <ol className="dmap-rows" ref={list} data-roving="">
          {placed.rows.map((row) => {
            if (row.kind === "day") {
              const merges = row.merges === 1 ? t("decisions.mergeCountOne") : t("decisions.mergeCount", { count: row.merges });
              return (
                <li key={`day ${row.at}`} className="dmap-day">
                  <span className="dmap-day-date">{formatDate(row.at, locale)}</span>
                  {row.merges > 0 && <span className="dmap-day-merges">{merges}</span>}
                </li>
              );
            }
            if (row.kind === "point") {
              return (
                <li key="point" className="dmap-point-row" data-testid="dmap-point">
                  {t("decisions.pointRow", { pr: prName(row.merge), date: formatDate(row.merge.merged_at, locale) })}
                </li>
              );
            }
            const d = row.decision;
            const chosen = d.id === selected?.id;
            const lane = placed.columns[row.column] ?? TEAM_LANE;
            const why = lightText(light, d.id, t);
            const initiative = areas ? d.initiatives[0] : undefined;
            const kin = light?.kind === "lineage" ? (light.before.has(d.id) ? "before" : light.after.has(d.id) ? "after" : undefined) : undefined;
            return (
              <li
                key={d.id}
                className="dmap-item"
                data-after={row.after ? "" : undefined}
                data-dim={lit(light, d.id) ? undefined : ""}
                data-lineage={kin}
              >
                <button
                  type="button"
                  ref={(el) => {
                    if (el === null) {
                      props.nodes.current.delete(d.id);
                    } else {
                      props.nodes.current.set(d.id, el);
                    }
                  }}
                  className="dmap-node"
                  tabIndex={d.id === props.focusable ? 0 : -1}
                  aria-pressed={chosen}
                  title={d.subject}
                  data-testid="dmap-node"
                  data-id={d.id}
                  data-state={d.state}
                  data-lane={lane}
                  onClick={() => props.onSelect(d.id)}
                  onKeyDown={(event) => props.onKey(event, d.id)}
                  onFocus={() => props.onFocusNode(d.id)}
                >
                  {/* Its name is its text: the whole subject (the part past the
                      short title hidden), the state and date shown, then what
                      only the drawing shows, hidden (WCAG 2.5.3). */}
                  <span className="dmap-node-title" data-anchor={d.id}>
                    <Subject subject={d.subject} />
                    <span className="visually-hidden">.</span>
                  </span>
                  {initiative !== undefined && (
                    <span className="dmap-node-tag">
                      <span className="visually-hidden">{`${t("decisions.initiative")}: `}</span>
                      {shortLabel(names.lane(initiative))}
                      <span className="visually-hidden">.</span>
                    </span>
                  )}
                  <span className="dmap-node-meta">
                    {[
                      `${stateTitle(locale, d.state)} · ${formatDay(when(d), locale)}`,
                      ...extras(d, names, t),
                      ...(d.in_force === true ? [t("decisions.inForce")] : []),
                    ].join(" · ")}
                    <span className="visually-hidden">
                      {`. ${[
                        t("decisions.nodeColumn", { lane: names.column(lane) }),
                        ...(row.after ? [t("decisions.nodeAfter")] : []),
                        ...(why === null ? [] : [why]),
                      ].join(". ")}`}
                    </span>
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      </div>
    </div>
  );
}

function ListView(props: {
  team: string;
  view: DecisionGraphView;
  decisions: GraphDecision[];
  filters: Filters;
  selected: string | null;
  onSelect: (id: string) => void;
  rows: RefObject<Map<string, HTMLButtonElement>>;
  names: Names;
  locale: Locale;
  t: Translate;
}) {
  const { team, view, decisions, filters, selected, names, locale, t } = props;
  const none = t("decisions.none");
  const merges = useMemo(() => [...view.timeline].reverse(), [view]);
  // Columns marked dmap-col-panel leave the table while the panel sits beside it
  // (from 72rem, styles.css): the panel gives them in full (record 0201).
  return (
    <>
      <div className="dmap-table">
        <table data-testid="dmap-list">
          <caption>{t("decisions.listCaption")}</caption>
          <thead>
            <tr>
              <th scope="col">{t("decisions.subject")}</th>
              <th scope="col">{t("decisions.state")}</th>
              <th scope="col">{t("decisions.initiative")}</th>
              <th scope="col" className="dmap-col-panel">
                {t("decisions.proposed")}
              </th>
              <th scope="col">{t("decisions.decided")}</th>
              <th scope="col" className="dmap-col-panel">
                {t("decisions.chosen")}
              </th>
              <th scope="col" className="dmap-col-panel">
                {t("decisions.point")}
              </th>
            </tr>
          </thead>
          <tbody>
            {decisions.map((d) => (
              <tr key={d.id} data-testid="dmap-row" data-id={d.id} data-state={d.state} data-selected={d.id === selected ? "" : undefined}>
                <th scope="row" className="dmap-col-subject">
                  <button
                    type="button"
                    className="dmap-row-button"
                    aria-pressed={d.id === selected}
                    ref={(el) => {
                      if (el === null) {
                        props.rows.current.delete(d.id);
                      } else {
                        props.rows.current.set(d.id, el);
                      }
                    }}
                    onClick={() => props.onSelect(d.id)}
                  >
                    {/* Subjects and alternatives can be paragraphs: a few lines here,
                        all of it on hover, to screen readers and in the panel. */}
                    <span className="dmap-clamp three" title={d.subject}>
                      {d.subject}
                    </span>
                  </button>
                </th>
                <td className="dmap-nowrap">
                  <span className="dmap-state">
                    <Glyph state={d.state} /> {stateTitle(locale, d.state)}
                  </span>
                </td>
                <td className="dmap-col-initiative">
                  {/* Its short name, as the map's tag: titles run to a sentence. */}
                  <span title={names.lane(laneFor(d, filters))}>
                    <Shortened text={names.lane(laneFor(d, filters))} short={shortLabel} />
                  </span>
                </td>
                <td className="dmap-nowrap dmap-col-panel">{formatDate(d.proposed_at, locale)}</td>
                <td className="dmap-nowrap">{d.decided_at === null ? none : formatDate(d.decided_at, locale)}</td>
                <td className="dmap-col-panel">
                  <span className="dmap-clamp dmap-chosen" title={d.chosen ?? undefined}>
                    {d.chosen ?? none}
                  </span>
                </td>
                <td className="dmap-nowrap dmap-col-panel">{d.point === null ? none : <PrLink merge={d.point} short />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details className="dmap-timeline" data-testid="dmap-timeline">
        <summary>{t("decisions.timeline", { count: view.timeline.length })}</summary>
        <div className="dmap-table">
          <table>
            <thead>
              <tr>
                <th scope="col">{t("decisions.pr")}</th>
                <th scope="col">{t("decisions.merged")}</th>
                <th scope="col">{t("decisions.subject")}</th>
              </tr>
            </thead>
            <tbody>
              {merges.map((entry) => (
                <tr key={`${entry.repo}#${entry.number}`}>
                  <th scope="row">
                    <PrLink merge={entry} />
                    {entry.merge_commit === null && <span className="muted">{` · ${t("decisions.noCommit")}`}</span>}
                  </th>
                  <td>{formatDate(entry.merged_at, locale)}</td>
                  <td>
                    {entry.decisions.length === 0 ? (
                      none
                    ) : (
                      <ul className="dmap-inline">
                        {entry.decisions.map((id) => (
                          <li key={id}>
                            <a href={decisionPath(team, id)} title={names.subject(id)}>
                              {names.short(id)}
                            </a>
                          </li>
                        ))}
                      </ul>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}

type After = { kind: "loading" } | { kind: "none" } | { kind: "ready"; view: DecisionAfterView } | { kind: "error"; text: string };

type LedTo = { kind: "loading" } | { kind: "ready"; view: LedToView } | { kind: "error"; text: string };

// How many of what led to a decision the panel lists before folding the rest.
const LED_TO_SHOWN = 8;

// What led to a decision (`GET .../led-to`): the earlier decisions it builds on
// or supersedes, nearest first, each with the edges that tie it and their files.
function LedToSection(props: { team: string; api: DecisionsApi; decision: string; names: Names; t: Translate }) {
  const { team, api, decision, names, t } = props;
  const [led, setLed] = useState<LedTo>({ kind: "loading" });
  useEffect(() => {
    let current = true;
    setLed({ kind: "loading" });
    api.decisionLedTo(team, decision).then(
      (view) => current && setLed({ kind: "ready", view }),
      (failure: unknown) => current && setLed({ kind: "error", text: describe(failure, t) }),
    );
    return () => {
      current = false;
    };
  }, [api, team, decision, t]);
  const kindText = (kind: string) => (kind === "builds_on" || kind === "supersedes" ? t(`decisions.via.${kind}`) : kind);
  // An edge of the decision itself, or of a nearer ancestor ("through Store v2").
  const via = (edge: { from: string; kind: string; files: string[] }) =>
    ` · ${kindText(edge.kind)}${edge.files.length === 0 ? "" : `: ${edge.files.join(", ")}`}${
      edge.from === decision ? "" : ` (${t("decisions.viaFrom", { decision: names.short(edge.from) })})`
    }`;
  const item = (each: LedToView["led_to"][number]) => (
    <li key={each.id} data-testid="led-to-decision">
      <a href={decisionPath(team, each.id)} title={each.subject}>
        {names.short(each.id) === shortId(each.id) ? shortTitle(each.subject) : names.short(each.id)}
      </a>
      {each.via.map(via).join("")}
    </li>
  );
  return (
    <section className="dmap-led-section" aria-labelledby="dmap-led-title" data-testid="panel-led-to">
      <h3 id="dmap-led-title">{t("decisions.ledTo")}</h3>
      {led.kind === "loading" && <p className="muted">{t("decisions.ledToLoading")}</p>}
      {led.kind === "error" && <Message message={{ text: led.text, kind: "error" }} />}
      {led.kind === "ready" && led.view.led_to.length === 0 && <p data-testid="led-to-none">{t("decisions.ledToNone")}</p>}
      {led.kind === "ready" && led.view.led_to.length > 0 && (
        <>
          <p className="muted">{t("decisions.ledToIntro")}</p>
          {/* Up to 50 ancestors on tm_example: the nearest shown, the rest folded. */}
          <ol className="dmap-led-to" data-testid="led-to">
            {led.view.led_to.slice(0, LED_TO_SHOWN).map(item)}
          </ol>
          {led.view.led_to.length > LED_TO_SHOWN && (
            <details className="dmap-led-more" data-testid="led-to-more">
              <summary>{t("decisions.ledToMore", { count: led.view.led_to.length - LED_TO_SHOWN })}</summary>
              <ol className="dmap-led-to" start={LED_TO_SHOWN + 1}>
                {led.view.led_to.slice(LED_TO_SHOWN).map(item)}
              </ol>
            </details>
          )}
        </>
      )}
    </section>
  );
}

function AfterList(props: { team: string; after: After; names: Names; locale: Locale; t: Translate }) {
  const { team, after, names, locale, t } = props;
  if (after.kind === "loading") {
    return <p className="muted">{t("decisions.afterLoading")}</p>;
  }
  if (after.kind === "none") {
    return <p className="muted">{t("decisions.noPoint")}</p>;
  }
  if (after.kind === "error") {
    return <Message message={{ text: after.text, kind: "error" }} />;
  }
  const { merges, unrevertable } = after.view;
  const groups = groupAfter(merges);
  const count = (n: number) => (n === 1 ? t("decisions.mergeCountOne") : t("decisions.mergeCount", { count: n }));
  return (
    <>
      <p className="muted">{t("decisions.afterIntro")}</p>
      {merges.length === 0 && unrevertable.length === 0 && <p data-testid="after-none">{t("decisions.afterNone")}</p>}
      {groups.decisions.length > 0 && (
        <ul className="dmap-after-decisions" data-testid="after-decisions">
          {groups.decisions.map((group) => (
            <li key={group.id} data-testid="after-decision">
              <a href={decisionPath(team, group.id)} title={names.subject(group.id)}>
                {names.short(group.id)}
              </a>{" "}
              <span className="muted">{`· ${count(group.merges.length)}`}</span>
              <ul className="dmap-inline">
                {group.merges.map((merge) => (
                  <li key={prName(merge)}>
                    <PrLink merge={merge} short />
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
      {groups.plain.length > 0 && (
        <details className="dmap-after-plain" data-testid="after-plain">
          <summary>{groups.plain.length === 1 ? t("decisions.afterPlainOne") : t("decisions.afterPlain", { count: groups.plain.length })}</summary>
          <ol>
            {groups.plain.map((merge) => (
              <li key={prName(merge)}>
                <Merged merge={merge} locale={locale} t={t} />
              </li>
            ))}
          </ol>
        </details>
      )}
      {unrevertable.length > 0 && (
        <>
          <h4>{t("decisions.unrevertable")}</h4>
          <ul data-testid="after-unrevertable">
            {unrevertable.map((entry) => (
              <li key={`${entry.repo}#${entry.number}`}>
                <Merged merge={entry} locale={locale} t={t} />
                {" · "}
                <span className="muted">{reasonText(entry.reason, t)}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </>
  );
}

function Panel(props: {
  team: string;
  api: DecisionsApi;
  decision: GraphDecision;
  // Whether the graph has lineage, so the node answers `.../led-to`.
  lineaged: boolean;
  // Set when a person chose the decision on the page (not a link): the panel
  // scrolls into view once, where it is under the graph.
  reveal: RefObject<boolean>;
  onClose: () => void;
  onSigned: () => void;
  credentials?: Credentials;
  names: Names;
  locale: Locale;
  t: Translate;
}) {
  const { team, api, decision, names, locale, t } = props;
  const [after, setAfter] = useState<After>({ kind: "loading" });
  const pointed = decision.point !== null;
  useEffect(() => {
    if (!pointed) {
      setAfter({ kind: "none" });
      return;
    }
    let current = true;
    setAfter({ kind: "loading" });
    api.decisionAfter(team, decision.id).then(
      (view) => current && setAfter({ kind: "ready", view }),
      (failure: unknown) =>
        current &&
        setAfter(failure instanceof ApiError && failure.status === 409 ? { kind: "none" } : { kind: "error", text: describe(failure, t) }),
    );
    return () => {
      current = false;
    };
  }, [api, team, decision.id, pointed, t]);
  const panel = useRef<HTMLElement>(null);
  const reveal = props.reveal;
  useEffect(() => {
    if (reveal.current) {
      reveal.current = false;
      // Beside the graph (sticky) it is in view already; under it, scroll to it.
      const top = panel.current?.getBoundingClientRect().top ?? 0;
      if (top < 0 || top > window.innerHeight / 2) {
        panel.current?.scrollIntoView?.({ block: "start" });
      }
    }
  }, [reveal, decision.id]);
  const short = shortTitle(decision.subject);
  return (
    <section className="dmap-panel" aria-labelledby="dmap-panel-title" data-testid="dmap-panel" ref={panel}>
      <header className="dmap-panel-head">
        <p className="muted">{t("decisions.panel")}</p>
        <h2 id="dmap-panel-title">
          <a href={decisionPath(team, decision.id)}>{short}</a>
        </h2>
        <Button onClick={props.onClose}>{t("decisions.close")}</Button>
      </header>
      {short !== decision.subject && (
        <p className="dmap-subject" data-testid="panel-subject">
          {decision.subject}
        </p>
      )}
      <p className="dmap-state" data-testid="panel-state">
        <Glyph state={decision.state} /> {stateTitle(locale, decision.state)}
      </p>
      <dl className="dmap-facts">
        <div className="row">
          <dt>{t("decisions.proposed")}</dt>
          <dd>{formatDate(decision.proposed_at, locale)}</dd>
        </div>
        {decision.decided_at !== null && (
          <div className="row">
            <dt>
              {t(
                decision.state === "rejected"
                  ? "decisions.decided.rejected"
                  : decision.state === "signed" || decision.state === "superseded"
                    ? "decisions.decided.signed"
                    : "decisions.decided",
              )}
            </dt>
            <dd>{formatDate(decision.decided_at, locale)}</dd>
          </div>
        )}
        {decision.superseded_at !== null && (
          <div className="row">
            <dt>{t("decisions.superseded")}</dt>
            <dd>{formatDate(decision.superseded_at, locale)}</dd>
          </div>
        )}
        <div className="row" data-testid="panel-chosen">
          <dt>{t("decisions.chosen")}</dt>
          <dd>{decision.chosen ?? t("decisions.noChoice")}</dd>
        </div>
        {decision.implementation !== null && (
          <div className="row">
            <dt>{t("decisions.implementation")}</dt>
            <dd>{implementationTitle(decision.implementation, t)}</dd>
          </div>
        )}
        {decision.returns_to !== null && (
          <div className="row" data-testid="panel-returns-to">
            <dt>{t("decisions.returnsTo")}</dt>
            <dd>
              <a href={decisionPath(team, decision.returns_to)} title={names.subject(decision.returns_to)}>
                {names.short(decision.returns_to)}
              </a>
            </dd>
          </div>
        )}
        {decision.reverted_by.length > 0 && (
          <div className="row" data-testid="panel-reverted-by">
            <dt>{t("decisions.revertedBy")}</dt>
            <dd>
              <ul className="dmap-inline">
                {decision.reverted_by.map((id) => (
                  <li key={id}>
                    <a href={decisionPath(team, id)} title={names.subject(id)}>
                      {names.short(id)}
                    </a>
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        )}
        {decision.initiatives.length > 0 && (
          <div className="row">
            <dt>{t("decisions.initiatives")}</dt>
            <dd>
              <ul className="dmap-inline">
                {decision.initiatives.map((id) => (
                  <li key={id}>
                    <a href={initiativePath(team, id)}>{names.lane(id)}</a>
                  </li>
                ))}
              </ul>
            </dd>
          </div>
        )}
      </dl>
      {props.lineaged && <LedToSection team={team} api={api} decision={decision.id} names={names} t={t} />}
      <h3>{t("decisions.tasks")}</h3>
      {decision.implemented_by.length === 0 ? (
        <p className="muted">{t("decisions.noTasks")}</p>
      ) : (
        <ul data-testid="panel-tasks">
          {decision.implemented_by.map((id) => (
            <li key={id}>
              <a href={taskPath(team, id)}>{names.task(id)}</a>
            </li>
          ))}
        </ul>
      )}
      <h3>{t("decisions.merges")}</h3>
      {decision.merges.length === 0 ? (
        <p className="muted">{t("decisions.noMerges")}</p>
      ) : (
        <ul data-testid="panel-merges">
          {decision.merges.map((merge) => (
            <li key={prName(merge)}>
              <Merged merge={merge} locale={locale} t={t} />
            </li>
          ))}
        </ul>
      )}
      <h3>{t("decisions.point")}</h3>
      <p data-testid="panel-point">{decision.point === null ? t("decisions.noPoint") : <Merged merge={decision.point} locale={locale} t={t} />}</p>
      {pointed && (
        <section className="dmap-after-section" aria-labelledby="dmap-after-title" data-testid="panel-after">
          <h3 id="dmap-after-title">{t("decisions.after")}</h3>
          <AfterList team={team} after={after} names={names} locale={locale} t={t} />
        </section>
      )}
      <ReturnSection
        api={api}
        team={team}
        decision={decision.id}
        pointed={pointed}
        level={3}
        onSigned={props.onSigned}
        credentials={props.credentials}
        locale={locale}
        t={t}
      />
    </section>
  );
}

function Decisions(props: {
  team: string;
  api: DecisionsApi;
  view: DecisionGraphView;
  mode: Mode;
  onMode: (mode: Mode) => void;
  selected: string | null;
  onSelect: (id: string | null) => void;
  onSigned: () => void;
  credentials?: Credentials;
  locale: Locale;
  t: Translate;
}) {
  const { team, api, view, mode, locale, t } = props;
  const names = useNames(view, t);
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const shown = useMemo(() => newestFirst(view.decisions.filter((d) => matches(d, filters))), [view, filters]);
  const selected = view.decisions.find((d) => d.id === props.selected) ?? null;
  const placed = useMemo(() => layout(view, shown, filters, selected), [view, shown, filters, selected]);
  // The path to the present, on by default where the graph has lineage; a
  // selected decision lights what led to it and what came after it instead.
  const [path, setPath] = useState(true);
  const present = useMemo(() => pathToPresent(view), [view]);
  const light = useMemo((): Light | null => {
    if (present === null) {
      return null;
    }
    if (selected !== null) {
      return { kind: "lineage", self: selected.id, ...lineage(view, selected.id) };
    }
    return path ? { kind: "path", ids: present } : null;
  }, [view, present, selected, path]);
  const [active, setActive] = useState<string | null>(selected?.id ?? null);
  const nodes = useRef(new Map<string, HTMLButtonElement>());
  const rows = useRef(new Map<string, HTMLButtonElement>());
  const reveal = useRef(false);
  // The map's one Tab stop: the row last moved to, else the newest decision.
  const focusable = shown.some((d) => d.id === active) ? active : (shown[0]?.id ?? null);
  const select = (id: string) => {
    reveal.current = true;
    setActive(id);
    props.onSelect(id);
  };
  const close = () => {
    const was = selected?.id;
    props.onSelect(null);
    if (was !== undefined) {
      (mode === "map" ? nodes.current.get(was) : rows.current.get(was))?.focus();
    }
  };
  const onKey = (event: KeyboardEvent<HTMLButtonElement>, id: string) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      select(id);
      return;
    }
    const next = step(placed, id, event.key);
    if (next !== null) {
      event.preventDefault();
      setActive(next);
      nodes.current.get(next)?.focus();
    }
  };
  const onEscape = (event: KeyboardEvent<HTMLDivElement>) => {
    const field = (event.target as HTMLElement).tagName;
    if (event.key === "Escape" && selected !== null && field !== "INPUT" && field !== "SELECT") {
      event.preventDefault();
      close();
    }
  };
  if (view.decisions.length === 0) {
    return <EmptyState testId="no-decisions">{t("decisions.empty")}</EmptyState>;
  }
  return (
    <section className="dmap-page" data-team={team}>
      <Toolbar
        view={view}
        filters={filters}
        onFilters={setFilters}
        path={present === null ? null : path}
        onPath={setPath}
        mode={mode}
        onMode={props.onMode}
        names={names}
        locale={locale}
        t={t}
      />
      <p className="muted dmap-count" role="status" data-testid="dmap-count">
        {t("decisions.shown", { shown: shown.length, total: view.decisions.length })}
      </p>
      <div className={["dmap-body", `in-${mode}`, ...(selected === null ? [] : ["with-panel"])].join(" ")} onKeyDown={onEscape}>
        <div className="dmap-main">
          {shown.length === 0 ? (
            <EmptyState testId="no-match">{t("decisions.noMatch")}</EmptyState>
          ) : mode === "map" ? (
            <>
              <p id="dmap-hint" className="muted dmap-hint">
                {t("decisions.hint")}
              </p>
              <Legend returns={view.decisions.some((d) => d.returns_to !== null)} lineage={present !== null} t={t} />
              <MapView
                view={view}
                placed={placed}
                light={light}
                selected={selected}
                focusable={focusable}
                onFocusNode={setActive}
                onSelect={select}
                onKey={onKey}
                nodes={nodes}
                names={names}
                locale={locale}
                t={t}
              />
            </>
          ) : (
            <ListView
              team={team}
              view={view}
              decisions={shown}
              filters={filters}
              selected={selected?.id ?? null}
              onSelect={select}
              rows={rows}
              names={names}
              locale={locale}
              t={t}
            />
          )}
        </div>
        {/* The list takes the whole width until a decision is open: its seven
            columns need it (record 0201). */}
        {selected === null ? (
          mode === "map" && (
            <aside className="dmap-panel dmap-panel-empty" data-testid="dmap-panel-empty">
              <p className="muted">{t("decisions.panelEmpty")}</p>
            </aside>
          )
        ) : (
          <Panel
            key={selected.id}
            team={team}
            api={api}
            decision={selected}
            lineaged={present !== null}
            reveal={reveal}
            onClose={close}
            onSigned={props.onSigned}
            credentials={props.credentials}
            names={names}
            locale={locale}
            t={t}
          />
        )}
      </div>
    </section>
  );
}

export function DecisionsPage(props: {
  api: DecisionsApi;
  locale: Locale;
  t: Translate;
  search?: string;
  replace?: (url: string) => void;
  credentials?: Credentials;
}) {
  const { api, locale, t } = props;
  const replace = props.replace ?? ((url: string) => window.history.replaceState(window.history.state, "", url));
  const read = useCallback((team: string) => api.decisionGraph(team), [api]);
  const search = props.search ?? window.location.search;
  const project = useProjectView(api, search, t, read);
  const [opened] = useState(() => new URLSearchParams(search));
  const [mode, setMode] = useState<Mode>(opened.get("view") === "list" ? "list" : "map");
  const [selected, setSelected] = useState<string | null>(opened.get("decision"));
  const { teams, team } = project;
  // The address names what is shown, so it can be shared: project, view, decision.
  const write = (where: string, next: { mode: Mode; selected: string | null }) => {
    const query = new URLSearchParams({ project: where });
    if (next.mode === "list") {
      query.set("view", "list");
    }
    if (next.selected !== null) {
      query.set("decision", next.selected);
    }
    replace(`${DECISIONS_PATH}?${query.toString()}`);
  };
  const onProject = (next: string) => {
    project.choose(next);
    setSelected(null);
    write(next, { mode, selected: null });
  };
  const onMode = (next: Mode) => {
    setMode(next);
    if (team !== null) {
      write(team, { mode: next, selected });
    }
  };
  const onSelect = (id: string | null) => {
    setSelected(id);
    if (team !== null) {
      write(team, { mode, selected: id });
    }
  };
  return (
    <>
      <WorkHead title={t("decisions.title")} project={project} onProject={onProject} t={t} />
      <p className="intro">{t("decisions.intro")}</p>
      <Message message={project.error} />
      {project.view === null && teams?.length !== 0 && project.error === null && <p>{t("loading")}</p>}
      {teams !== null && teams.length === 0 && <NoTeam t={t} />}
      {team !== null && project.view !== null && (
        <Decisions
          key={team}
          team={team}
          api={api}
          view={project.view}
          mode={mode}
          onMode={onMode}
          selected={selected}
          onSelect={onSelect}
          onSigned={() => void project.reload()}
          credentials={props.credentials}
          locale={locale}
          t={t}
        />
      )}
    </>
  );
}
