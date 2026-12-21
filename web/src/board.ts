// How the Board lays out the node's tasks: one column per state core computes
// (docs/specs/01-core.md, "Task"), in the order work goes through them, narrowed
// by the toolbar's filters and optionally grouped by initiative (P15.18). Display
// only: each task's state, its pull requests, what it waits for and who it is
// with come from core through the node (node/src/agatha_node/board.py); nothing
// here moves a task (spec 06: no drag changes a state).

import type { BoardInitiative, BoardTask, BoardView } from "./api";
import type { Creatable } from "./create";

export const COLUMNS: readonly string[] = ["open", "in_progress", "blocked", "in_review", "done", "deployed", "cancelled"];

export interface Column {
  state: string;
  tasks: BoardTask[];
}

// The tasks of the shown initiatives in one column per state, in the node's
// order; a state core adds later gets a column of its own after these.
export function columns(initiatives: readonly BoardInitiative[]): Column[] {
  const found = new Map<string, BoardTask[]>(COLUMNS.map((state) => [state, []]));
  for (const initiative of initiatives) {
    for (const task of initiative.tasks) {
      const column = found.get(task.state);
      if (column === undefined) {
        found.set(task.state, [task]);
      } else {
        column.push(task);
      }
    }
  }
  return [...found].map(([state, tasks]) => ({ state, tasks }));
}

// The initiatives a filter shows: all, or the one it names.
export function shown(view: BoardView, initiative: string | null): BoardInitiative[] {
  if (initiative === null) {
    return view.initiatives;
  }
  return view.initiatives.filter((i) => i.id === initiative);
}

// Every task of the team by id, so a card names the tasks it waits for.
export function tasksById(view: BoardView): Map<string, BoardTask> {
  return new Map(view.initiatives.flatMap((i) => i.tasks.map((task) => [task.id, task] as const)));
}

// The initiative of each task, so a card on the unfiltered Board names it.
export function initiativeOf(view: BoardView): Map<string, BoardInitiative> {
  return new Map(view.initiatives.flatMap((i) => i.tasks.map((task) => [task.id, i] as const)));
}

// What the toolbar narrows the Board to (P15.18): one initiative, one owner (a
// person id, or NO_OWNER for the tasks nobody holds), and a text in the title of
// the task or of its initiative; and whether the cards are grouped by initiative.
export const NO_OWNER = "-";

export interface BoardFilter {
  initiative: string | null;
  owner: string | null;
  text: string;
  group: boolean;
}

export const NO_FILTER: BoardFilter = { initiative: null, owner: null, text: "", group: false };

function matches(task: BoardTask, initiative: BoardInitiative, filter: BoardFilter): boolean {
  if (filter.owner !== null && (task.assignee?.person ?? NO_OWNER) !== filter.owner) {
    return false;
  }
  const text = filter.text.trim().toLocaleLowerCase();
  return text === "" || `${task.title}\n${initiative.title}`.toLocaleLowerCase().includes(text);
}

// The initiatives the filter shows, each with only its tasks that match.
export function filtered(view: BoardView, filter: BoardFilter): BoardInitiative[] {
  return shown(view, filter.initiative).map((i) => ({ ...i, tasks: i.tasks.filter((task) => matches(task, i, filter)) }));
}

// The people the owner filter offers: everyone a card names, by name.
export function owners(view: BoardView): { person: string; name: string }[] {
  const found = new Map<string, string>();
  for (const task of view.initiatives.flatMap((i) => i.tasks)) {
    if (task.assignee != null) {
      found.set(task.assignee.person, task.assignee.name);
    }
  }
  return [...found].map(([person, name]) => ({ person, name })).sort((a, b) => a.name.localeCompare(b.name));
}

// A person's initials for a card: the first letters of their first two words, or
// the first two letters of a one-word name; a `p_` id loses its prefix.
export function initials(name: string): string {
  const words = name.replace(/^p_/, "").split(/[\s_.-]+/).filter((w) => w !== "");
  if (words.length === 0) {
    return "?";
  }
  const letters = words.length === 1 ? [...words[0]!].slice(0, 2) : words.slice(0, 2).map((w) => [...w][0]!);
  return letters.join("").toLocaleUpperCase();
}

// The cards of one column split by initiative, for the swimlanes: one lane per
// initiative shown, each with its tasks in that state, under the same columns as
// the ungrouped Board. Lanes with work still to do come first, in the node's
// order; lanes whose tasks are all finished (done, deployed or cancelled) last,
// marked `finished` so the Board folds them.
export interface Lane {
  initiative: BoardInitiative;
  columns: Column[];
  finished: boolean;
}

const FINISHED: ReadonlySet<string> = new Set(["done", "deployed", "cancelled"]);

/** Whether a task still has work to do: open, in progress, blocked or in review. */
export function active(task: BoardTask): boolean {
  return !FINISHED.has(task.state);
}

/** Initiatives with work to do first, the node's order kept within each part. */
export function byActiveWork<T extends { tasks: readonly BoardTask[] }>(groups: readonly T[]): T[] {
  return [...groups.filter((g) => g.tasks.some(active)), ...groups.filter((g) => !g.tasks.some(active))];
}

export function lanes(initiatives: readonly BoardInitiative[]): Lane[] {
  const states = columns(initiatives).map((c) => c.state);
  return byActiveWork(initiatives).map((initiative) => {
    const own = new Map(columns([initiative]).map((c) => [c.state, c.tasks]));
    return {
      initiative,
      columns: states.map((state) => ({ state, tasks: own.get(state) ?? [] })),
      finished: !initiative.tasks.some(active),
    };
  });
}

// The initiatives of a project the viewer may create a task in.
export function creatable(view: BoardView): Creatable[] {
  return view.initiatives
    .filter((i) => i.actions?.includes("task.created"))
    .map((i) => ({ id: i.id, title: i.title, decisions: i.decisions ?? [] }));
}

// Whether the viewer may create anything in a project: the sidebar shows Create only then.
export function mayCreate(view: BoardView): boolean {
  return creatable(view).length > 0 || view.actions?.includes("initiative.created") === true;
}
