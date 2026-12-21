// The inbox by what a person has to do (P15.15): its items triaged by the
// action they need from the viewer, a count per group, and the filters a person
// last chose in this browser. Display only (spec 06): which items are open, the
// actions core allows on them (`actions`) and their order come from core's
// projection (decision d6d1cea9: severity descending, then oldest first), and a
// group keeps that order because it only filters the list the node returned.

import type { InboxItem } from "./api";

// What an item needs from the viewer: a signature or a choice (a proposed
// decision, a draft made from the inbox that waits for the passkey); an answer
// or a confirmation (a signal, a proposal, a conflict the viewer may resolve);
// or nothing the web can do, so it is there to be known.
export type Need = "sign" | "answer" | "info";

// The groups in the order the page shows them: what waits on a signature first.
export const NEEDS: readonly Need[] = ["sign", "answer", "info"];

export function needOf(item: InboxItem): Need {
  if (item.drafts.length > 0) {
    return "sign";
  }
  const actions = item.actions ?? [];
  switch (item.kind) {
    case "decision":
      return "sign";
    case "signal":
    case "task_proposal":
      return "answer";
    case "queue_proposal":
    case "dependency_proposal":
    case "dependency_proposals":
      return actions.length > 0 ? "answer" : "info";
    case "conflict":
      return item.resolution !== undefined && actions.includes(item.resolution) ? "answer" : "info";
    default:
      // A rule violation is fixed in code, and a kind this web does not know yet
      // is still shown.
      return "info";
  }
}

// The items of each group, in the order the node returned them; empty groups are left out.
export function triaged<T>(items: T[], itemOf: (entry: T) => InboxItem): [Need, T[]][] {
  return NEEDS.map((need): [Need, T[]] => [need, items.filter((entry) => needOf(itemOf(entry)) === need)]).filter(
    ([, inGroup]) => inGroup.length > 0,
  );
}

export const ALL = "all";

// What the person narrowed the inbox to: a group, a team (a project) and an initiative.
export interface Filter {
  group: Need | typeof ALL;
  team: string;
  initiative: string;
}

export const NO_FILTER: Filter = { group: ALL, team: ALL, initiative: ALL };

export function isFiltered(filter: Filter): boolean {
  return filter.group !== ALL || filter.team !== ALL || filter.initiative !== ALL;
}

export function matches(filter: Filter, team: string, item: InboxItem): boolean {
  return (
    (filter.group === ALL || needOf(item) === filter.group) &&
    (filter.team === ALL || filter.team === team) &&
    (filter.initiative === ALL || filter.initiative === item.scope)
  );
}

// The initiatives the items are scoped to, by title where the node gave one.
export function initiativesOf(items: InboxItem[]): { id: string; title: string | null }[] {
  const found = new Map<string, string | null>();
  for (const item of items) {
    if (item.scope !== "team" && item.scope !== "organization") {
      found.set(item.scope, found.get(item.scope) ?? item.scope_title ?? null);
    }
  }
  return [...found].map(([id, title]) => ({ id, title }));
}

const FILTER_KEY = "agatha.inbox.filter";

// The last filter of this browser; storage may be blocked, so any failure means none.
export function loadFilter(): Filter {
  try {
    const saved = JSON.parse(window.localStorage.getItem(FILTER_KEY) ?? "null") as Partial<Filter> | null;
    if (saved === null || typeof saved !== "object") {
      return NO_FILTER;
    }
    // A group saved before P15.15 (by kind) reads as no group.
    const group = NEEDS.find((g) => g === saved.group) ?? ALL;
    const text = (value: unknown) => (typeof value === "string" && value !== "" ? value : ALL);
    return { group, team: text(saved.team), initiative: text(saved.initiative) };
  } catch {
    return NO_FILTER;
  }
}

export function saveFilter(filter: Filter): void {
  try {
    window.localStorage.setItem(FILTER_KEY, JSON.stringify(filter));
  } catch {
    // A browser that keeps nothing still filters this page.
  }
}

// A signal open this long with no new event asks whether it still matters. It
// never closes by itself: handling it stays a person's act.
export const STALE_DAYS = 14;
const DAY_MS = 24 * 60 * 60 * 1000;

export function isStale(item: InboxItem, now: number): boolean {
  return item.kind === "signal" && now - item.ms > STALE_DAYS * DAY_MS;
}
