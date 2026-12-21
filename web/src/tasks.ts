// How a task's view is worded: its basis, its timeline entries and its pull
// requests. Display only: the state, why it holds, which events are on the
// timeline and their order come from core through the node (spec 06: no state
// is computed in the browser beyond display formatting).

import type { BasisEntry, PullRequest, TaskView, TimelineEntry } from "./api";
import { type Locale, type MessageKey, type Translate, eventTitle, taskStateTitle } from "./i18n";
import { anchorText } from "./items";
import { type Names, actorName } from "./names";

// A task the view names, by its title when the node gave it.
export function taskName(view: TaskView, id: unknown, t: Translate): string {
  if (id === view.id) {
    return view.task.title;
  }
  const named = typeof id === "string" ? view.tasks[id] : undefined;
  return named === undefined ? t("names.aTask") : named.title;
}

export function basisText(entry: BasisEntry, view: TaskView, locale: Locale, t: Translate, names: Names): string {
  switch (entry.code) {
    case "no_session":
    case "no_close_gate":
    case "deployed":
      return t(`basis.${entry.code}`);
    case "no_pr":
      return t("basis.no_pr", { sessions: entry.sessions });
    case "pr_open":
    case "pr_merged":
      return t(`basis.${entry.code}`, { repo: entry.repo, number: entry.number });
    case "close_gate":
      return entry.result === null ? t("basis.close_gate_pending") : t("basis.close_gate", { result: entry.result });
    case "blocked_by":
      return t("basis.blocked_by", {
        title: taskName(view, entry.task, t),
        state: taskStateTitle(locale, entry.state).toLowerCase(),
      });
    case "cancelled": {
      // Who cancelled it: the actor of the cancellation on its timeline.
      const cancelled = view.timeline.find((e) => e.id === entry.event);
      return t("basis.cancelled", { who: cancelled === undefined ? t("names.someone") : actorName(cancelled.actor, names, t) });
    }
    default:
      return JSON.stringify(entry);
  }
}

// A decision's implementation as core computes it: pending, in_progress or done.
export function implementationTitle(state: string, t: Translate): string {
  return ["pending", "in_progress", "done"].includes(state) ? t(`implementation.${state}` as MessageKey) : state;
}

// What a `task.updated` changes: `title “Retries” · implements 2 decisions · a new brief`.
export function taskChanges(data: Record<string, unknown>, brief: boolean, t: Translate): string {
  const changes = (typeof data.changes === "object" && data.changes !== null ? data.changes : {}) as Record<string, unknown>;
  const parts: string[] = [];
  if (typeof changes.title === "string") {
    parts.push(t("task.changedTitle", { title: changes.title }));
  }
  if (Array.isArray(changes.implements)) {
    parts.push(t("task.changedImplements", { count: changes.implements.length }));
  }
  if (brief) {
    parts.push(t("task.changedBrief"));
  }
  return parts.join(" · ");
}

// The title of an entry (or of a History event): its event type, or the kind of a delivery.
export function entryTitle(entry: Pick<TimelineEntry, "type" | "data">, locale: Locale): string {
  const kind = entry.data.kind;
  if (entry.type === "delivery.observed" && typeof kind === "string") {
    return eventTitle(locale, kind);
  }
  return eventTitle(locale, entry.type);
}

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

// `github.com/acme/api`, `github.com/acme/api#7`: commits and merge commits wait
// in Technical details (`deliveryCommits`).
export function deliveryText(data: Record<string, unknown>): string {
  const repo = text(data.repo) ?? "";
  const ref = data.ref;
  if (data.kind === "commit") {
    return repo;
  }
  if (typeof ref === "number") {
    return `${repo}#${ref}`;
  }
  return `${repo} ${String(ref)}`;
}

// The commits a delivery names, for Technical details.
export function deliveryCommits(data: Record<string, unknown>, t: Translate): { label: string; value: string }[] {
  const rows = [];
  if (data.kind === "commit" && typeof data.ref === "string") {
    rows.push({ label: t("technical.commit"), value: data.ref });
  }
  const merge = text(data.merge_commit);
  if (merge !== null) {
    rows.push({ label: t("technical.mergeCommit", { pr: `${text(data.repo) ?? ""}#${String(data.ref)}` }), value: merge });
  }
  return rows;
}

// `discarded: too slow`.
export function attemptText(data: Record<string, unknown>, locale: Locale): string {
  const result = eventTitle(locale, String(data.result));
  const note = text(data.note);
  return note === null ? result : `${result}: ${note}`;
}

// What an entry says beyond its title, actor and time: one line, or null.
export function entryText(entry: TimelineEntry, view: TaskView, locale: Locale, t: Translate): string | null {
  const data = entry.data;
  switch (entry.type) {
    case "task.created":
    case "task.proposed":
      return text(data.title);
    case "task.updated":
      return taskChanges(data, entry.carries_content === true, t) || null;
    case "session.started": {
      const session = view.sessions[entry.id];
      if (session === undefined) {
        return null;
      }
      return t("task.session", { level: session.trace_level, attempts: session.attempts, steps: session.steps });
    }
    case "attempt.recorded":
      return attemptText(data, locale);
    case "delivery.observed":
      return deliveryText(data);
    case "evidence.recorded":
      return `${String(data.kind)}: ${String(data.result)}`;
    case "gate.evaluated": {
      const point = view.gates[String(data.gate)]?.point;
      const name = point === undefined ? t("names.aGate") : t("names.gate", { point });
      const target = typeof data.target === "string" ? taskName(view, data.target, t) : anchorText(data.target);
      return `${name} · ${target}: ${String(data.result)}`;
    }
    case "dependency.proposed":
      return t("task.dependency", { from: taskName(view, data.from, t), to: taskName(view, data.to, t) });
    default:
      return null;
  }
}

export interface RepoPrs {
  repo: string;
  prs: PullRequest[];
}

// The task's pull requests grouped by repository, in the node's order (core
// sorts them by repository, then number).
export function prsByRepo(prs: PullRequest[]): RepoPrs[] {
  const groups: RepoPrs[] = [];
  for (const pr of prs) {
    const last = groups[groups.length - 1];
    if (last !== undefined && last.repo === pr.repo) {
      last.prs.push(pr);
    } else {
      groups.push({ repo: pr.repo, prs: [pr] });
    }
  }
  return groups;
}
