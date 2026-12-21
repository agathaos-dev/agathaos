// What signing will do, said before the passkey prompt (P15.15): the inbox asks
// the node for a draft only once the person read, in one sentence, what changes,
// how many events they sign and whether one prompt covers several items. Display
// only, like explain.ts: the Sign page still shows each draft and signs it.

import type { InboxItem } from "./api";
import { listedCount } from "./dependencyLists";
import type { MessageKey, Translate } from "./i18n";
import { alternatives } from "./items";
import { type Names, personName } from "./names";
import { shortId } from "./present";

// An event the person chose to sign from an item, not drafted yet.
export interface Planned {
  team: string;
  item: InboxItem;
  type: string;
  data: Record<string, unknown>;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

// A task by its title when the node named it.
export function taskName(item: InboxItem, task: unknown): string {
  return item.task_titles?.[String(task)] ?? shortId(String(task));
}

// What an item is about in a few words: a decision's subject, a proposal's
// title, a signal's reason.
export function itemSubject(item: InboxItem): string {
  const e = item.entity ?? {};
  return text(e.subject) ?? text(e.title) ?? text(e.reason) ?? shortId(item.subject);
}

// The one sentence that says what changes once the planned event is signed.
export function changeText(planned: Planned, t: Translate, names?: Names): string {
  const { item, type, data } = planned;
  const e = item.entity ?? {};
  switch (type) {
    case "decision.signed": {
      const choice = alternatives(e).find((a) => a.choice === data.choice);
      return t("inbox.change.decision.signed", { subject: itemSubject(item), choice: choice?.title ?? String(data.choice) });
    }
    case "decision.rejected":
      return t("inbox.change.decision.rejected", { subject: itemSubject(item) });
    case "signal.handled":
      return t("inbox.change.signal.handled", { reason: itemSubject(item), action: String(data.action ?? "") });
    case "task.created":
      return t("inbox.change.task.created", { title: String(data.title ?? "") });
    case "proposal.dismissed":
      return t("inbox.change.proposal.dismissed", { what: proposalText(item) });
    case "queue.confirmed": {
      const tasks = Array.isArray(data.tasks) ? data.tasks : [];
      // A queue conflict is about the queue of the person it names.
      const id = text(e.person) ?? text(item.person) ?? (item.kind === "conflict" ? item.subject : "");
      const person = names === undefined ? id : personName(id, names, t);
      return t("inbox.change.queue.confirmed", { person, tasks: tasks.map((task) => queueTaskName(item, task)).join(", ") });
    }
    case "dependency.confirmed":
      return t("inbox.change.dependency.confirmed", { from: taskName(item, e.from), to: taskName(item, e.to) });
    default:
      return t("inbox.change.other");
  }
}

// A queue conflict names its tasks on its events, a queue proposal on the item.
function queueTaskName(item: InboxItem, task: unknown): string {
  const titled = (item.conflict_events ?? []).map((event) => event.titles?.[String(task)]).find((title) => title !== undefined);
  return titled ?? taskName(item, task);
}

function proposalText(item: InboxItem): string {
  const e = item.entity ?? {};
  if (item.kind === "dependency_proposal") {
    return `${taskName(item, e.from)} → ${taskName(item, e.to)}`;
  }
  if (item.kind === "queue_proposal" && Array.isArray(e.tasks)) {
    return e.tasks.map((task) => taskName(item, task)).join(", ");
  }
  return itemSubject(item);
}

// Whether the planned events act on a folded group of dependency proposals, as
// lists of one type (decision e0e7a851).
export function onGroup(planned: readonly Planned[]): boolean {
  const [first] = planned;
  return first !== undefined && planned.every((p) => p.item.kind === "dependency_proposals" && p.type === first.type);
}

// What changes for a batch: one sentence for one event, one for the lists acting on
// a group of dependency proposals, one for a batch of recommended choices.
export function batchChangeText(planned: readonly Planned[], t: Translate, names?: Names): string {
  const [first] = planned;
  if (first !== undefined && onGroup(planned)) {
    const count = planned.reduce((n, p) => n + listedCount(p.data), 0);
    const key: MessageKey =
      first.type === "dependency.confirmed" ? "inbox.change.dependency.confirmed.many" : "inbox.change.proposal.dismissed.many";
    return t(key, { count });
  }
  if (planned.length === 1 && first !== undefined) {
    return changeText(first, t, names);
  }
  return t("inbox.change.batch", { count: planned.length });
}

// How many events the person signs and how many passkey prompts that takes:
// the Sign page signs a team's drafts together under one prompt (batch.ts), so
// one prompt per project.
export function countText(planned: readonly Planned[], t: Translate): string {
  const teams = new Set(planned.map((p) => p.team)).size;
  if (planned.length <= 1) {
    return t("inbox.preview.one");
  }
  const key: MessageKey = teams > 1 ? "inbox.preview.teams" : "inbox.preview.batch";
  return t(key, { count: planned.length, teams });
}
