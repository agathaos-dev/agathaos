// The Shortcut picker's query (Settings > Integrations > Shortcut; docs/decisions/0192).
// The node browses Shortcut and imports (node/src/agatha_node/shortcut_picker.py);
// the selection rules are the ClickUp picker's (clickup.ts).

// Where the stories come from: one team (Shortcut's group), epic or iteration, or a
// full-text search.
export type ShortcutSourceKind = "group" | "epic" | "iteration" | "query";

export interface ShortcutSource {
  kind: ShortcutSourceKind;
  value: string;
}

// What the person filters the stories by: one workflow state, label and owner at
// most ("" is any), and whether done stories are shown.
export interface ShortcutFilters {
  state: string;
  label: string;
  owner: string;
  includeDone: boolean;
}

export const NO_SHORTCUT_FILTERS: ShortcutFilters = { state: "", label: "", owner: "", includeDone: false };

// The query of a page of stories, as the node's route reads it; `next` is the token
// the node gave for the page after the one shown.
export function storiesQuery(source: ShortcutSource, filters: ShortcutFilters, next: string | null): string {
  const query = new URLSearchParams();
  query.set(source.kind, source.kind === "query" ? source.value.trim() : source.value);
  if (filters.state !== "") {
    query.set("state", filters.state);
  }
  if (filters.label !== "") {
    query.set("label", filters.label);
  }
  if (filters.owner !== "") {
    query.set("owner", filters.owner);
  }
  if (filters.includeDone) {
    query.set("include_done", "true");
  }
  if (next !== null) {
    query.set("next", next);
  }
  return `?${query.toString()}`;
}

// Whether the source names something to list.
export function chosen(source: ShortcutSource): boolean {
  return source.value.trim() !== "";
}

// The key the node remembers the initiative under, for a team, an epic or an
// iteration (a search has none).
export function sourceKey(source: ShortcutSource): string {
  return source.kind === "query" ? "" : `${source.kind}:${source.value}`;
}
