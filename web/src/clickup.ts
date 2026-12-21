// The ClickUp picker's selection rules (Settings > Integrations > ClickUp;
// docs/decisions/0188). The node browses ClickUp and imports (node/src/agatha_node/
// clickup.py); these rules only keep the page from offering what the node refuses:
// a task already imported (accepted or dismissed) cannot be chosen again, and one
// import holds at most `import_max` tasks, which one passkey prompt signs.

// The Shortcut picker (ShortcutSettings.tsx, decision 0192) shares the rules: they
// take anything with an id and an `imported` mark.
interface Pickable<Id> {
  id: Id;
  imported: boolean;
}

// What the person filters the list's tasks by: one status, tag and assignee at most
// ("" is any), and whether closed tasks are shown.
export interface ClickUpFilters {
  status: string;
  tag: string;
  assignee: string;
  includeClosed: boolean;
}

export const NO_FILTERS: ClickUpFilters = { status: "", tag: "", assignee: "", includeClosed: false };

// The query of a page of tasks, as the node's route reads it.
export function tasksQuery(filters: ClickUpFilters, page: number): string {
  const query = new URLSearchParams();
  if (page > 0) {
    query.set("page", String(page));
  }
  if (filters.status !== "") {
    query.set("status", filters.status);
  }
  if (filters.tag !== "") {
    query.set("tag", filters.tag);
  }
  if (filters.assignee !== "") {
    query.set("assignee", filters.assignee);
  }
  if (filters.includeClosed) {
    query.set("include_closed", "true");
  }
  const text = query.toString();
  return text === "" ? "" : `?${text}`;
}

export function selectable(task: Pickable<unknown>): boolean {
  return !task.imported;
}

// Checking one task adds it to the selection, kept in the order it was chosen.
export function toggleTask<Id>(selected: readonly Id[], task: Pickable<Id>, on: boolean): Id[] {
  if (!selectable(task)) {
    return [...selected];
  }
  const rest = selected.filter((id) => id !== task.id);
  return on ? [...rest, task.id] : rest;
}

// Select all: every selectable task shown (the filtered set), added after those
// chosen on other pages; unchecking it removes the tasks shown only.
export function toggleAll<Id>(selected: readonly Id[], shown: readonly Pickable<Id>[], on: boolean): Id[] {
  const ids = shown.filter(selectable).map((t) => t.id);
  const rest = selected.filter((id) => !ids.includes(id));
  return on ? [...rest, ...ids] : rest;
}

// Whether every selectable task shown is selected (and there is one).
export function allSelected<Id>(selected: readonly Id[], shown: readonly Pickable<Id>[]): boolean {
  const ids = shown.filter(selectable).map((t) => t.id);
  return ids.length > 0 && ids.every((id) => selected.includes(id));
}

// Whether the selection can be imported in one go.
export function importable(selected: readonly unknown[], max: number): boolean {
  return selected.length > 0 && selected.length <= max;
}
