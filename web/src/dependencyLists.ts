// Lists of proposals (spec section 6, "Lists of proposals"; decision e0e7a851): a
// `dependency.confirmed` or a `proposal.dismissed` names one proposal, or lists 2 to
// LIST_MAX of them, sorted. The inbox folds the open dependency proposals of one
// initiative and one proposer into one item (core's `dependency_proposals`), and acts
// on all of them, or on those picked, with as few lists as that takes: the Sign page
// then signs up to BATCH_MAX of them with one passkey prompt. Display and chunking
// only: the node checks every list as core does (node/src/agatha_node/inbox.py).

import type { InboxItem } from "./api";
import { shortId } from "./present";

// The spec's bound on `proposals`.
export const LIST_MAX = 256;

// The person event types that may list proposals.
export const LIST_TYPES: readonly string[] = ["dependency.confirmed", "proposal.dismissed"];

// The `data` of the events that act on `ids`: sorted, LIST_MAX at most per list; an
// id left alone is named in `proposal`.
export function listData(ids: readonly string[]): Record<string, unknown>[] {
  const sorted = [...new Set(ids)].sort();
  const out: Record<string, unknown>[] = [];
  for (let start = 0; start < sorted.length; start += LIST_MAX) {
    const chunk = sorted.slice(start, start + LIST_MAX);
    out.push(chunk.length === 1 ? { proposal: chunk[0] } : { proposals: chunk });
  }
  return out;
}

// How many proposals the data of a confirmation or a dismissal names.
export function listedCount(data: Record<string, unknown>): number {
  return Array.isArray(data.proposals) ? data.proposals.length : 1;
}

// One proposal of a list draft as the node's context shows it (`listed`): a
// dependency by its tasks, a task proposal by its title, a queue proposal by its
// person; then its short id.
export function entryText(entry: Record<string, unknown>): string {
  const short = shortId(String(entry.id ?? ""));
  const title = (value: unknown, task: unknown) => (typeof value === "string" ? value : shortId(String(task)));
  if (entry.kind === "dependency") {
    return `${title(entry.from_title, entry.from)} → ${title(entry.to_title, entry.to)} (${short})`;
  }
  const what = typeof entry.title === "string" ? entry.title : typeof entry.person === "string" ? entry.person : null;
  return what === null ? short : `${what} (${short})`;
}

// A dependency by its two tasks, `from → to`, with the titles the node added.
export function listedText(item: Pick<InboxItem, "task_titles">, dependency: Record<string, unknown>): string {
  const end = (task: unknown) => item.task_titles?.[String(task)] ?? shortId(String(task));
  return `${end(dependency.from)} → ${end(dependency.to)}`;
}
