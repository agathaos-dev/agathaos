// How an inbox item is shown: label/value rows, anchors, the alternatives of
// a proposed decision and the events of a conflict. Display only: which items
// are open, who sees them, their order and what resolves a conflict come from
// core's projection through the node (spec 06: no state is computed in the
// browser beyond display formatting).

import type { ConflictEvent, InboxItem } from "./api";
import type { Translate } from "./i18n";
import { type Names, actorName, personName } from "./names";
import { type Row, alternativeTitle, anchorText, shortId } from "./present";

export { anchorText };

function text(value: unknown): string | null {
  if (typeof value === "string" && value !== "") {
    return value;
  }
  if (typeof value === "number") {
    return String(value);
  }
  return null;
}

function show(value: unknown): string {
  if (typeof value === "string") {
    return shortId(value);
  }
  if (Array.isArray(value)) {
    return value.map(show).join(", ");
  }
  if (typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  return JSON.stringify(value);
}

// `p_example · claude-code` for an agent, `p_example` for a person, `n_ci · agatha` for a system.
export function actorText(actor: unknown): string {
  if (typeof actor !== "object" || actor === null) {
    return show(actor);
  }
  const a = actor as Record<string, unknown>;
  return [text(a.person) ?? text(a.node), text(a.tool) ?? text(a.source)].filter((p) => p !== null).join(" · ");
}

export interface Alternative {
  choice: string | number; // what decision.signed.data.choice carries
  title: string;
  recommended: boolean;
  rule?: Record<string, unknown>; // the rule in force once this alternative is signed
}

// An alternative with an `id` is chosen by its id, any other by its index;
// core accepts both (spec section 6, `decision.signed`). An alternative given as
// an object may carry the rule that comes into force when it is signed.
export function alternatives(entity: Record<string, unknown> | undefined): Alternative[] {
  const listed = entity?.alternatives;
  if (!Array.isArray(listed)) {
    return [];
  }
  const recommended = entity?.recommended;
  return listed.map((alternative: unknown, index) => {
    if (typeof alternative === "string") {
      return { choice: index, title: alternative, recommended: recommended === index || recommended === alternative };
    }
    const a = (typeof alternative === "object" && alternative !== null ? alternative : {}) as Record<string, unknown>;
    const choice = typeof a.id === "string" ? a.id : index;
    const title = text(a.title) ?? text(a.id) ?? JSON.stringify(alternative);
    const shown: Alternative = { choice, title, recommended: recommended === choice || recommended === index };
    if (typeof a.rule === "object" && a.rule !== null && !Array.isArray(a.rule)) {
      shown.rule = a.rule as Record<string, unknown>;
    }
    return shown;
  });
}

// Whether a decision carries its rules on its alternatives rather than one rule
// whatever the choice (spec section 8, "Rules"): never both.
export function rulesOnAlternatives(options: Alternative[]): boolean {
  return options.some((a) => a.rule !== undefined);
}

// The rows that say what the item is about, from the State document the node
// attached: people and agents by name, tasks by title (P15.22).
export function itemRows(item: InboxItem, names: Names, t: Translate): Row[] {
  const e = item.entity ?? {};
  const rows: Row[] = [];
  const add = (field: string, value: unknown, format: (v: unknown) => string = show) => {
    if (value !== undefined && value !== null) {
      rows.push({ field, value: format(value) });
    }
  };
  const actor = (who: unknown) => actorName(who, names, t);
  const task = (id: unknown) => taskText(id, item, t);
  switch (item.kind) {
    case "signal":
      add("reason", e.reason, String);
      add("raised_by", e.raised_by, actor);
      break;
    case "decision":
      add("subject", e.subject, String);
      add("proposed_by", e.proposed_by, actor);
      break;
    case "task_proposal":
      add("title", e.title, String);
      add("proposed_by", e.proposed_by, actor);
      break;
    case "queue_proposal":
      add("person", e.person, (person) => personName(person, names, t));
      add("tasks", e.tasks, (tasks) => (Array.isArray(tasks) ? tasks : []).map(task).join(", "));
      break;
    case "dependency_proposal":
      add("from", e.from, task);
      add("to", e.to, task);
      add("origin", e.origin);
      break;
    case "rule_violation": {
      // its violations are listed under the rows (gates.tsx)
      const point = item.gate_doc?.point;
      add("gate", item.gate, () => (point === undefined ? t("names.aGate") : t("names.gate", { point })));
      add("target", item.target, (target) => targetText(target, item.target_title, t));
      add("result", item.result, String);
      break;
    }
    case "conflict":
      add("subject", e.subject, String); // a decision conflict's decision
      if (item.conflict === "gate_disputed") {
        add("target", item.target, (target) => targetText(target, item.target_title, t));
      }
      break;
  }
  return rows;
}

// A task a proposal names, by its title when the node gave it.
function taskText(task: unknown, item: InboxItem, t: Translate): string {
  return item.task_titles?.[String(task)] ?? t("names.aTask");
}

// A gate target: a task by its title when the node gave it, a PR as an anchor.
function targetText(target: unknown, title: string | undefined, t: Translate): string {
  if (typeof target === "string" && title !== undefined) {
    return title;
  }
  if (typeof target === "string") {
    return target.startsWith("pr:") ? target.slice(3) : t("names.aTask");
  }
  return anchorText(target);
}

// The tasks an item names, which link to their Task views: a queue proposal's
// tasks, a dependency proposal's two ends, a rule violation's or a disputed
// evaluation's task target.
export function itemTasks(item: InboxItem): string[] {
  const e = item.entity ?? {};
  const named: unknown[] = [];
  if (item.kind === "queue_proposal" && Array.isArray(e.tasks)) {
    named.push(...e.tasks);
  } else if (item.kind === "dependency_proposal") {
    named.push(e.from, e.to);
  } else if (item.kind === "rule_violation" || item.conflict === "gate_disputed") {
    const target = item.target;
    if (typeof target === "string" && !target.startsWith("pr:")) {
      named.push(target);
    }
  }
  return named.filter((t): t is string => typeof t === "string");
}

// The tasks of a queue, by title where the node named them: `Inbox, Board`.
export function queueText(event: ConflictEvent): string {
  const tasks = Array.isArray(event.data.tasks) ? event.data.tasks : [];
  return tasks.map((task: unknown) => event.titles?.[String(task)] ?? show(task)).join(", ");
}

// What an event of a conflict says, as label/value rows; `entity` is the
// decision of a decision conflict, whose alternatives name a choice. A person
// is named; the event's ids wait in Technical details.
export function eventRows(
  event: ConflictEvent,
  entity: Record<string, unknown> | undefined,
  teamScope: string,
  names: Names,
  t: Translate,
): Row[] {
  const data = event.data;
  const rows: Row[] = [];
  const add = (field: string, value: string | null) => {
    if (value !== null) {
      rows.push({ field, value });
    }
  };
  switch (event.type) {
    case "decision.signed": {
      const title = alternativeTitle(data.choice, entity?.alternatives);
      add("choice", title === null ? show(data.choice) : `${show(data.choice)}: ${title}`);
      break;
    }
    case "decision.superseded":
      add("by", t("names.aDecision"));
      break;
    case "decision.rejected":
      break;
    case "queue.confirmed":
      add("tasks", queueText(event));
      break;
    case "gate.evaluated":
      add("result", text(data.result));
      break;
    default:
      for (const [field, value] of Object.entries(data)) {
        if (typeof value === "string" && value.startsWith("sha256:")) {
          continue; // an event's ids wait in Technical details
        }
        if (field === "person") {
          add(field, personName(value, names, t));
        } else {
          add(field, field === "scope" && value === "team" ? teamScope : show(value));
        }
      }
  }
  return rows;
}
