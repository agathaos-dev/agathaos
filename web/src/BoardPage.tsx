// The Board (docs/specs/06-web-queues-connectors-report.md): the tasks of one
// project in one column per state core computes, per initiative, with each
// initiative's state, linked to its page (decision 0121). A card shows a task's
// title (linked to its Task view), and the markers the node serves from core's
// projection (node/src/agatha_node/board.py): its initiative, who it is with,
// what it waits for, its latest pull request, its open decisions and evidence.
// No control moves a task between states (phase 6 acceptance: nothing moves a
// task to done by hand): its cards have no buttons and are not draggable. A
// task's state changes only when its sessions, pull requests, gates and
// deployments are recorded; no API lets a person move a task, so the Board has
// no drag and drop between columns (P15.18).
// The Board is laid out like Shortcut's (P15.18): the state columns side by side
// fill the window's height, the row scrolls sideways and each column scrolls on
// its own under a fixed header with its count. A slim toolbar filters by
// initiative, owner and text, and groups the cards by initiative as swimlanes;
// the filters live in the address. On a phone, one column at a time, picked by
// a tab per state or by swiping.
// One project at a time (P15.25): a selector at the top of the page picks it,
// and the browser remembers it (`./project`). Creating a task or an initiative
// is the Create page's (`/create`, at the top of the sidebar), not the Board's.
// The sidebar's Work subsections (P15.17, decision abb19ccf) open the rest, for
// the same project: the next task with the whole queue (`/board?view=queue`),
// the one place the viewer's queue shows, and the list of initiatives
// (`/board?view=initiatives`).
// The one thing a person drags is the order of their own queue proposal (spec
// 06, decision 0116), there: it makes a `queue.confirmed` draft, signed with the
// passkey on the Sign page, and moves no task between columns.

import { type CSSProperties, Fragment, type ReactNode, type RefObject, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import type { Api, BoardInitiative, BoardQueue, BoardTask, BoardView } from "./api";
import {
  type BoardFilter,
  type Column,
  NO_FILTER,
  NO_OWNER,
  byActiveWork,
  columns,
  filtered,
  initials,
  initiativeOf,
  lanes,
  owners,
  tasksById,
} from "./board";
import { type Feedback, Message, describe } from "./feedback";
import { type Locale, type MessageKey, type Translate, prStateTitle, taskStateTitle } from "./i18n";
import { navigate as goTo } from "./nav";
import { shortId } from "./present";
import { WorkHead, useProjectBoard } from "./project";
import type { Refreshable } from "./refresh";
import { QueueOrder } from "./queue";
import { BOARD_PATH, type WorkView, initiativePath, signPath, taskFrom, workPath } from "./routes";
import { Button, EmptyState, NoTeam } from "./ui";

// What the Board may ask the node: reads, and one draft: the confirmation of the
// viewer's queue order (`QueueSection`); the cards' code never drafts.
export type BoardApi = Pick<Api, "info" | "board" | "draft" | "members"> & Refreshable;

// The filters in the address: `initiative`, `owner`, `q` and `group=initiative`.
function filterFrom(search: string): BoardFilter {
  const params = new URLSearchParams(search);
  const value = (name: string) => {
    const found = params.get(name);
    return found === null || found === "" ? null : found;
  };
  return {
    initiative: value("initiative"),
    owner: value("owner"),
    text: params.get("q") ?? "",
    group: params.get("group") === "initiative",
  };
}

// The address of a Work view: its view, the project when the node has several
// (P15.25), and on the Board its filters.
function viewPath(view: WorkView, project: string | null, filter: BoardFilter = NO_FILTER): string {
  const params = new URLSearchParams();
  if (view !== "board") {
    params.set("view", view);
  }
  if (project !== null) {
    params.set("project", project);
  }
  if (view !== "board") {
    return `${BOARD_PATH}?${params.toString()}`;
  }
  if (filter.initiative !== null) {
    params.set("initiative", filter.initiative);
  }
  if (filter.owner !== null) {
    params.set("owner", filter.owner);
  }
  if (filter.text !== "") {
    params.set("q", filter.text);
  }
  if (filter.group) {
    params.set("group", "initiative");
  }
  const query = params.toString();
  return query === "" ? BOARD_PATH : `${BOARD_PATH}?${query}`;
}

// A phone (P15.18): one column at a time. The width matches the sidebar's bar.
const NARROW = "(max-width: 40rem)";

function useNarrow(): boolean {
  const query = useMemo(() => (typeof window.matchMedia === "function" ? window.matchMedia(NARROW) : null), []);
  const [narrow, setNarrow] = useState(() => query?.matches ?? false);
  useEffect(() => {
    if (query === null) {
      return;
    }
    const onChange = () => setNarrow(query.matches);
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, [query]);
  return narrow;
}

function Icon(props: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
      <path d={props.d} />
    </svg>
  );
}

const DIAMOND = "M12 3 21 12 12 21 3 12Z";
const CHECK = "m5 12 5 5L20 7";

// A compact card (P15.18): the title, which opens the Task view from anywhere on
// the card, its initiative when the Board shows several, and short markers.
function Card(props: {
  team: string;
  from: string;
  task: BoardTask;
  initiative: BoardInitiative | undefined;
  tasks: Map<string, BoardTask>;
  locale: Locale;
  t: Translate;
}) {
  const { team, from, task, initiative, tasks, locale, t } = props;
  const pr = task.prs.at(-1);
  const decisions = task.open_decisions ?? 0;
  const evidence = task.evidence ?? 0;
  const waits = task.blocked_by.map((blocker) => tasks.get(blocker)?.title ?? shortId(blocker)).join(", ");
  return (
    <li className="card" data-testid="card" data-state={task.state} data-task={shortId(task.id)}>
      <a className="card-title" href={taskFrom(team, task.id, from)}>
        {task.title}
      </a>
      <div className="card-meta">
        {initiative !== undefined && (
          <span className="card-label" data-testid="card-initiative">
            {initiative.title}
          </span>
        )}
        {task.blocked_by.length > 0 && (
          <span className="marker" data-kind="blocked" data-testid="card-blocked" title={`${t("board.waitsFor")} ${waits}`}>
            {t("board.blockedBy", { count: task.blocked_by.length })}
          </span>
        )}
        {pr !== undefined && (
          <span className="marker" data-kind="pr" data-testid="card-pr" title={`${pr.repo}#${pr.number} · ${prStateTitle(locale, pr.state)}`}>
            #{pr.number}
          </span>
        )}
        {decisions > 0 && (
          <span className="marker" data-kind="decisions" data-testid="card-decisions" role="img" aria-label={t("board.openDecisions", { count: decisions })} title={t("board.openDecisions", { count: decisions })}>
            <Icon d={DIAMOND} />
            {decisions}
          </span>
        )}
        {evidence > 0 && (
          <span className="marker" data-kind="evidence" data-testid="card-evidence" role="img" aria-label={t("board.evidenceCount", { count: evidence })} title={t("board.evidenceCount", { count: evidence })}>
            <Icon d={CHECK} />
            {evidence}
          </span>
        )}
        {task.assignee != null && (
          <span className="avatar" data-testid="card-owner" role="img" aria-label={t("board.ownerOf", { name: task.assignee.name })} title={task.assignee.name}>
            {initials(task.assignee.name)}
          </span>
        )}
      </div>
    </li>
  );
}

interface Cards {
  team: string;
  // The Board with its filters, which the Task view links back to (P15.19).
  from: string;
  tasks: Map<string, BoardTask>;
  // The initiative of each task, named on its card when the Board shows several.
  initiatives: Map<string, BoardInitiative> | null;
  locale: Locale;
  t: Translate;
}

function CardList(props: { tasks: BoardTask[]; cards: Cards }) {
  const { team, from, tasks, initiatives, locale, t } = props.cards;
  return (
    <ul className="cards">
      {props.tasks.map((task) => (
        <Card key={task.id} team={team} from={from} task={task} initiative={initiatives?.get(task.id)} tasks={tasks} locale={locale} t={t} />
      ))}
    </ul>
  );
}

function ColumnHead(props: { column: Column; locale: Locale; testId?: string }) {
  return (
    <h3 className="column-head" data-testid={props.testId} data-state={props.column.state}>
      {taskStateTitle(props.locale, props.column.state)} <span className="count">{props.column.tasks.length}</span>
    </h3>
  );
}

// A state column: its header stays put while its cards scroll on their own.
// Grouped, the cards come under one heading per initiative.
function BoardColumn(props: { column: Column; groups: { initiative: BoardInitiative; tasks: BoardTask[] }[] | null; cards: Cards; id?: string; tab?: string }) {
  const { column, groups, cards } = props;
  const tab = props.tab === undefined ? {} : { id: props.id, role: "tabpanel", "aria-labelledby": props.tab };
  return (
    <section className="column" data-testid="column" data-state={column.state} {...tab}>
      <ColumnHead column={column} locale={cards.locale} />
      <div className="column-scroll" data-testid="column-scroll">
        {column.tasks.length === 0 ? (
          <p className="muted">{cards.t("board.noTasks")}</p>
        ) : groups === null ? (
          <CardList tasks={column.tasks} cards={cards} />
        ) : (
          groups
            .filter((g) => g.tasks.length > 0)
            .map((g) => (
              <Fragment key={g.initiative.id}>
                <h4 className="lane-title">
                  {g.initiative.title} <span className="count">{g.tasks.length}</span>
                </h4>
                <CardList tasks={g.tasks} cards={cards} />
              </Fragment>
            ))
        )}
      </div>
    </section>
  );
}

/** The columns, in one row as tall as what is left of the window, that scrolls
 * sideways when they do not fit: by trackpad, by Shift+wheel (also where the
 * system does not turn it sideways) and by the arrow keys once the row has focus. */
function Columns(props: { label: string; grouped?: boolean; children: ReactNode }) {
  const row = useRef<HTMLDivElement>(null);
  useFill(row);
  useEffect(() => {
    const el = row.current;
    if (el === null) {
      return;
    }
    const onWheel = (event: WheelEvent) => {
      if (event.shiftKey && event.deltaX === 0 && event.deltaY !== 0 && el.scrollWidth > el.clientWidth) {
        el.scrollLeft += event.deltaY;
        event.preventDefault();
      }
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, []);
  return (
    <div
      ref={row}
      className="board"
      data-testid="board"
      data-group={props.grouped ? "initiative" : undefined}
      role="region"
      aria-label={props.label}
      tabIndex={0}
    >
      {props.children}
    </div>
  );
}

// Where an element starts on the page, as `--board-top`, so the CSS makes it as
// tall as the rest of the window.
function useFill(ref: RefObject<HTMLElement | null>) {
  useLayoutEffect(() => {
    const el = ref.current;
    if (el === null) {
      return;
    }
    const measure = () => el.style.setProperty("--board-top", `${el.getBoundingClientRect().top + window.scrollY}px`);
    measure();
    window.addEventListener("resize", measure);
    return () => window.removeEventListener("resize", measure);
  });
}

// The swimlanes (P15.18): the state headers once, fixed on top, then one lane
// per initiative with its cards under each state, in cells framed like the
// ungrouped Board's columns, each scrolling on its own past a lane's height. The
// lanes with work to do come first; those whose tasks are all finished come last,
// folded behind their title (a click opens them).
function Lanes(props: { initiatives: BoardInitiative[]; cards: Cards; label: string }) {
  const { cards } = props;
  const shown = lanes(props.initiatives).filter((lane) => lane.columns.some((c) => c.tasks.length > 0));
  const heads = columns(props.initiatives);
  const [opened, setOpened] = useState<Record<string, boolean>>({});
  return (
    <Columns label={props.label} grouped>
      <div className="lanes" style={{ "--columns": heads.length } as CSSProperties}>
        {heads.map((column) => (
          <ColumnHead key={column.state} column={column} locale={cards.locale} testId="column-head" />
        ))}
        {shown.map((lane) => {
          const id = lane.initiative.id;
          const open = opened[id] ?? !lane.finished;
          return (
            <Fragment key={id}>
              <h4 className="lane-title" data-testid="lane" data-finished={lane.finished ? "" : undefined}>
                <span>
                  <button type="button" className="lane-toggle" aria-expanded={open} onClick={() => setOpened({ ...opened, [id]: !open })}>
                    {lane.initiative.title} <span className="count">{lane.columns.reduce((n, c) => n + c.tasks.length, 0)}</span>
                    {lane.finished && <span className="count"> · {cards.t("board.laneDone")}</span>}
                  </button>
                </span>
              </h4>
              {open &&
                lane.columns.map((column) => (
                  <div key={column.state} className="lane-cell" data-testid="lane-cell" data-state={column.state}>
                    {column.tasks.length > 0 && <CardList tasks={column.tasks} cards={cards} />}
                  </div>
                ))}
            </Fragment>
          );
        })}
      </div>
    </Columns>
  );
}

// A phone (P15.18): a tab per state with its count, and the chosen column below,
// which a swipe sideways changes too.
function PhoneBoard(props: { team: string; columns: Column[]; groups: (column: Column) => { initiative: BoardInitiative; tasks: BoardTask[] }[] | null; cards: Cards; label: string }) {
  const { team, cards } = props;
  const [chosen, setChosen] = useState(() => props.columns.find((c) => c.tasks.length > 0)?.state ?? props.columns[0]?.state);
  const index = Math.max(0, props.columns.findIndex((c) => c.state === chosen));
  const column = props.columns[index];
  const panel = useRef<HTMLDivElement>(null);
  useFill(panel);
  const start = useRef<number | null>(null);
  const go = (n: number) => {
    const next = props.columns[Math.min(props.columns.length - 1, Math.max(0, n))];
    if (next !== undefined) {
      setChosen(next.state);
    }
  };
  const tab = (state: string) => `tab-${team}-${state}`;
  return (
    <div className="board-phone" data-testid="board">
      <div className="state-tabs" role="tablist" aria-label={props.label}>
        {props.columns.map((c, n) => (
          <button
            key={c.state}
            type="button"
            role="tab"
            id={tab(c.state)}
            aria-selected={n === index}
            aria-controls={`panel-${team}`}
            onClick={() => setChosen(c.state)}
            onKeyDown={(event) => {
              if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
                event.preventDefault();
                go(n + (event.key === "ArrowRight" ? 1 : -1));
              }
            }}
          >
            {taskStateTitle(cards.locale, c.state)} <span className="count">{c.tasks.length}</span>
          </button>
        ))}
      </div>
      <div
        ref={panel}
        className="phone-panel"
        onTouchStart={(event) => {
          start.current = event.touches[0]?.clientX ?? null;
        }}
        onTouchEnd={(event) => {
          const x = event.changedTouches[0]?.clientX;
          if (start.current !== null && x !== undefined && Math.abs(x - start.current) > 48) {
            go(index + (x < start.current ? 1 : -1));
          }
          start.current = null;
        }}
      >
        {column !== undefined && <BoardColumn column={column} groups={props.groups(column)} cards={cards} id={`panel-${team}`} tab={tab(column.state)} />}
      </div>
    </div>
  );
}

// The viewer's queue: the proposal open in their inbox, reordered by drag or with
// the arrows and confirmed through a `queue.confirmed` draft; else their confirmed
// queue, read-only. It shows in Next and queue only (P15.18).
function QueueSection(props: {
  team: string;
  queue: BoardQueue;
  from: string;
  confirm: (team: string, proposal: string, order: string[]) => void;
  busy: boolean;
  locale: Locale;
  t: Translate;
}) {
  const { team, queue, from, confirm, busy, locale, t } = props;
  const proposal = queue.proposal;
  // The page reloads on focus: a reorder not confirmed yet is kept until the
  // proposal itself changes.
  const shown = [proposal ?? "", ...queue.tasks.map((task) => task.id)].join(" ");
  const [order, setOrder] = useState(() => shown.split(" ").slice(1));
  useEffect(() => setOrder(shown.split(" ").slice(1)), [shown]);
  // The task to work on now: the first of the confirmed queue not done yet.
  const next = queue.confirmed.find((task) => !["done", "deployed", "cancelled"].includes(task.state)) ?? queue.confirmed[0];
  return (
    <section className="board-queue" data-testid="queue" data-proposal={proposal === null ? "" : shortId(proposal)}>
      <h3>{t("board.queue.title")}</h3>
      {proposal !== null ? (
        <>
          <p className="muted">{t("board.queue.reorder")}</p>
          <QueueOrder tasks={queue.tasks} order={order} onChange={setOrder} disabled={busy} locale={locale} t={t} />
          <Button variant="primary" disabled={busy} onClick={() => confirm(team, proposal, order)}>
            {t("board.queue.confirm")}
          </Button>
        </>
      ) : next !== undefined ? (
        <>
          <p className="board-next" data-testid="next">
            <span className="muted">{t("board.next")}</span> <a href={taskFrom(team, next.id, from)}>{next.title}</a>{" "}
            <span className="state" data-state={next.state}>
              {taskStateTitle(locale, next.state)}
            </span>
          </p>
          <details className="details" open>
            <summary>{t("board.queue.all", { count: queue.confirmed.length })}</summary>
            <p className="muted">{t("board.queue.confirmed")}</p>
            <ol className="queue-order" data-testid="confirmed-queue">
              {queue.confirmed.map((task) => (
                <li key={task.id}>
                  <a href={taskFrom(team, task.id, from)}>{task.title}</a>{" "}
                  <span className="state" data-state={task.state}>
                    {taskStateTitle(locale, task.state)}
                  </span>
                </li>
              ))}
            </ol>
          </details>
        </>
      ) : (
        <p className="muted">{t("board.queue.none")}</p>
      )}
    </section>
  );
}

// The slim toolbar above the columns (P15.18): initiative, owner, text, grouping.
function Toolbar(props: { team: string; view: BoardView; filter: BoardFilter; onFilter: (filter: BoardFilter) => void; locale: Locale; t: Translate }) {
  const { team, view, filter, onFilter, locale, t } = props;
  const people = owners(view);
  const set = (change: Partial<BoardFilter>) => onFilter({ ...filter, ...change });
  const narrowed = filter.initiative !== null || filter.owner !== null || filter.text !== "";
  return (
    <div className="board-toolbar" role="search" aria-label={t("board.toolbar")} data-testid="toolbar">
      <label>
        <span>{t("board.initiative")}</span>
        <select value={filter.initiative ?? ""} onChange={(e) => set({ initiative: e.target.value === "" ? null : e.target.value })}>
          <option value="">{t("board.allInitiatives")}</option>
          {view.initiatives.map((i) => (
            <option key={i.id} value={i.id}>
              {`${i.title} · ${taskStateTitle(locale, i.state)}`}
            </option>
          ))}
        </select>
      </label>
      <label>
        <span>{t("board.owner")}</span>
        <select value={filter.owner ?? ""} onChange={(e) => set({ owner: e.target.value === "" ? null : e.target.value })}>
          <option value="">{t("board.allOwners")}</option>
          {people.map((p) => (
            <option key={p.person} value={p.person}>
              {p.name}
            </option>
          ))}
          <option value={NO_OWNER}>{t("board.noOwner")}</option>
        </select>
      </label>
      <label className="board-search">
        <span>{t("board.search")}</span>
        <input type="search" id={`search-${team}`} value={filter.text} placeholder={t("board.searchHint")} onChange={(e) => set({ text: e.target.value })} />
      </label>
      <label>
        <span>{t("board.group")}</span>
        <select value={filter.group ? "initiative" : ""} onChange={(e) => set({ group: e.target.value === "initiative" })}>
          <option value="">{t("board.groupNone")}</option>
          <option value="initiative">{t("board.groupInitiative")}</option>
        </select>
      </label>
      {narrowed && <Button onClick={() => onFilter({ ...NO_FILTER, group: filter.group })}>{t("board.clear")}</Button>}
    </div>
  );
}

function TeamSection(props: {
  team: string;
  board: BoardView;
  view: WorkView;
  // The project in the address, when the node has several.
  project: string | null;
  filter: BoardFilter;
  onFilter: (filter: BoardFilter) => void;
  confirm: (team: string, proposal: string, order: string[]) => void;
  busy: boolean;
  narrow: boolean;
  locale: Locale;
  t: Translate;
}) {
  const { team, board: view, project, onFilter, confirm, busy, narrow, locale, t } = props;
  const back = viewPath(props.view, project);
  const selected = view.initiatives.some((i) => i.id === props.filter.initiative) ? props.filter.initiative : null;
  const filter = { ...props.filter, initiative: selected };
  const visible = filtered(view, filter);
  const tasks = useMemo(() => tasksById(view), [view]);
  const initiatives = useMemo(() => initiativeOf(view), [view]);
  const mayCreateTask = view.initiatives.some((i) => i.actions?.includes("task.created"));
  const cards: Cards = { team, from: viewPath("board", project, props.filter), tasks, initiatives: selected === null && !filter.group ? initiatives : null, locale, t };
  const shown = columns(visible);
  const groups = (column: Column) =>
    filter.group ? byActiveWork(visible).map((initiative) => ({ initiative, tasks: column.tasks.filter((task) => initiatives.get(task.id)?.id === initiative.id) })) : null;
  const empty = shown.every((c) => c.tasks.length === 0);
  const narrowed = filter.initiative !== null || filter.owner !== null || filter.text !== "";
  // With no initiative yet, the next step is creating one, or waiting for a decider.
  const noInitiatives = (
    <EmptyState testId="empty">
      {t(view.actions?.includes("initiative.created") ? "board.noInitiatives" : "empty.initiativesWait")}
    </EmptyState>
  );
  return (
    <section className="team board-team" data-team={team}>
      {props.view === "queue" &&
        (view.queue === undefined ? (
          <p className="muted">{t("board.queue.none")}</p>
        ) : (
          <QueueSection team={team} queue={view.queue} from={back} confirm={confirm} busy={busy} locale={locale} t={t} />
        ))}
      {props.view === "initiatives" && (
        <>
          {view.initiatives.length === 0 ? (
            noInitiatives
          ) : (
            <ul className="initiatives" data-testid="initiatives">
              {view.initiatives.map((i) => (
                <li key={i.id} data-testid="initiative" data-state={i.state}>
                  <a href={initiativePath(team, i.id)}>
                    <strong>{i.title}</strong>
                  </a>{" "}
                  <span className="state" data-state={i.state}>
                    {taskStateTitle(locale, i.state)}
                  </span>{" "}
                  <span className="muted">
                    {t("board.taskCount", { count: i.tasks.length })} · {t("board.priority", { priority: i.priority })}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {props.view === "board" && view.initiatives.length === 0 && noInitiatives}
      {props.view === "board" && view.initiatives.length > 0 && (
        <>
          <Toolbar team={team} view={view} filter={filter} onFilter={onFilter} locale={locale} t={t} />
          {empty && narrowed && (
            <p className="muted" data-testid="no-match">
              {t("board.noMatch")}
            </p>
          )}
          {empty && !narrowed && (
            <EmptyState testId="no-tasks" next={t(mayCreateTask ? "empty.boardNext" : "empty.boardWait")}>
              {t("empty.board")}
            </EmptyState>
          )}
          {narrow ? (
            <PhoneBoard team={team} columns={shown} groups={groups} cards={cards} label={t("board.states")} />
          ) : filter.group ? (
            <Lanes initiatives={visible} cards={cards} label={t("board.columns")} />
          ) : (
            <Columns label={t("board.columns")}>
              {shown.map((column) => (
                <BoardColumn key={column.state} column={column} groups={null} cards={cards} />
              ))}
            </Columns>
          )}
        </>
      )}
    </section>
  );
}

const TITLES: Record<WorkView, MessageKey> = { board: "board.title", queue: "work.queueTitle", initiatives: "work.initiativesTitle" };
const INTROS: Record<WorkView, MessageKey> = { board: "board.intro", queue: "work.queueIntro", initiatives: "work.initiativesIntro" };

export function BoardPage(props: {
  api: BoardApi;
  locale: Locale;
  t: Translate;
  search?: string;
  // The Work subsection shown (P15.17): the Board, Next and queue, Initiatives.
  view?: WorkView;
  replace?: (url: string) => void;
  navigate?: (url: string) => void;
}) {
  const { api, locale, t } = props;
  const view = props.view ?? "board";
  const replace = props.replace ?? ((url: string) => window.history.replaceState(null, "", url));
  const navigate = props.navigate ?? goTo;
  const search = props.search ?? window.location.search;
  const narrow = useNarrow();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [filter, setFilter] = useState(() => filterFrom(search));
  const project = useProjectBoard(api, search, t);
  const { teams, team } = project;
  // Named in the address only when there is a choice, so links can be shared.
  const named = teams !== null && teams.length > 1 ? team : null;
  const onFilter = (next: BoardFilter) => {
    setFilter(next);
    replace(viewPath(view, named, next));
  };
  // Another project: its own initiatives, so the initiative filter goes.
  const onProject = (next: string) => {
    const kept = { ...filter, initiative: null };
    project.choose(next);
    setFilter(kept);
    setMessage(null);
    replace(viewPath(view, next, kept));
  };
  // The only draft the Board makes: the viewer confirms their queue in a new order.
  const confirm = (team: string, proposal: string, order: string[]) => {
    setBusy(true);
    setMessage(null);
    api.draft(team, "queue.confirmed", { proposal, tasks: order }).then(
      (draft) => navigate(signPath(draft.short ?? "", workPath(view))),
      (error: unknown) => {
        setMessage({ text: describe(error, t), kind: "error" });
        setBusy(false);
        void project.reload();
      },
    );
  };
  const shown = message ?? project.error;
  return (
    <>
      <WorkHead title={t(TITLES[view])} project={project} onProject={onProject} t={t} />
      <p className="intro">{t(INTROS[view])}</p>
      <Message message={shown} />
      {project.view === null && teams?.length !== 0 && shown === null && <p>{t("loading")}</p>}
      {teams !== null && teams.length === 0 && <NoTeam t={t} />}
      {team !== null && project.view !== null && (
        <TeamSection
          key={team}
          team={team}
          board={project.view}
          view={view}
          project={named}
          filter={filter}
          onFilter={onFilter}
          confirm={confirm}
          busy={busy}
          narrow={narrow}
          locale={locale}
          t={t}
        />
      )}
    </>
  );
}
