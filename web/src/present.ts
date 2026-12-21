// How a draft is shown: label/value rows from its data and the context the
// node adds (titles of what it names). Display only: nothing here decides
// whether an event is valid; the node and core do.

import type { DraftSummary } from "./api";

export interface Row {
  field: string;
  value: string;
}

const HIDDEN = new Set(["public_key", "initial_key"]);
export const SHORT_SHA = 8;

function text(value: unknown): string | null {
  if (typeof value === "string" && value !== "") {
    return value;
  }
  if (typeof value === "number") {
    return String(value);
  }
  return null;
}

export function shortId(value: string): string {
  return value.startsWith("sha256:") ? value.slice(7, 15) : value;
}

export function formatTime(ms: number, locale: string): string {
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(new Date(ms));
}

// `whole team` (`whole organization` in an organization log), or an initiative's
// title and short id.
export function scopeText(
  scope: string,
  title: string | null | undefined,
  teamScope: string,
  organizationScope?: string,
): string {
  if (scope === "team") {
    return teamScope;
  }
  if (scope === "organization" && organizationScope !== undefined) {
    return organizationScope;
  }
  const short = shortId(scope);
  return title ? `${title} (${short})` : short;
}

// As `scopeText`, by name alone: the initiative's id waits in Technical details
// (P15.22), and one the node gave no title is "an initiative".
export function scopeName(scope: string, title: string | null | undefined, teamScope: string, unnamed: string): string {
  if (scope === "team") {
    return teamScope;
  }
  return title ? title : unnamed;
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

// The position of the alternative a `choice` names: an index, an alternative
// given as a string, or an alternative's `id` (spec section 9, "Decisions").
export function choiceIndex(choice: unknown, alternatives: unknown): number | null {
  if (!Array.isArray(alternatives)) {
    return null;
  }
  if (typeof choice === "number") {
    return Number.isInteger(choice) && choice >= 0 && choice < alternatives.length ? choice : null;
  }
  const index = alternatives.findIndex(
    (a) => a === choice || (typeof a === "object" && a !== null && "id" in a && a.id === choice),
  );
  return index === -1 ? null : index;
}

export function alternativeTitle(choice: unknown, alternatives: unknown): string | null {
  const index = choiceIndex(choice, alternatives);
  const found: unknown = index === null || !Array.isArray(alternatives) ? undefined : alternatives[index];
  if (typeof found === "string") {
    return found;
  }
  if (typeof found === "object" && found !== null && "title" in found && typeof found.title === "string") {
    return found.title;
  }
  return null;
}

// `file github.com/acme/api src/pay.py @c0ffee12`, `github.com/acme/api #12`.
export function anchorText(anchor: unknown): string {
  if (typeof anchor !== "object" || anchor === null || Array.isArray(anchor)) {
    return show(anchor);
  }
  const a = anchor as Record<string, unknown>;
  const at = text(a.commit) ?? text(a.sha);
  const number = text(a.number);
  const parts = [
    text(a.kind),
    text(a.repo),
    text(a.path) ?? text(a.symbol),
    number === null ? null : `#${number}`,
    at === null ? null : `@${at.slice(0, SHORT_SHA)}`,
  ].filter((p): p is string => p !== null);
  return parts.length > 0 ? parts.join(" ") : JSON.stringify(anchor);
}

// `must_not_depend from=src/payments/** to=src/inventory/**`.
export function ruleText(rule: Record<string, unknown> | undefined): string {
  if (rule === undefined) {
    return "";
  }
  const { kind, ...rest } = rule;
  const fields = Object.entries(rest).map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`);
  return [typeof kind === "string" ? kind : JSON.stringify(kind), ...fields].join(" ");
}

// A rule version a gate draft lists, from the node's context: its decision, or its rule.
function ruleVersionText(version: unknown, rules: Record<string, unknown>): string {
  const rule = rules[String(version)];
  if (typeof rule !== "object" || rule === null) {
    return show(version);
  }
  const r = rule as { subject?: unknown; rule?: Record<string, unknown> };
  const name = typeof r.subject === "string" ? r.subject : ruleText(r.rule);
  return `${name} (${show(version)})`;
}

// A key a gate draft lists, with its computer and person from the node's context.
function keyHolderText(key: unknown, keys: Record<string, unknown>): string {
  const holder = keys[String(key)];
  if (typeof holder !== "object" || holder === null) {
    return show(key);
  }
  const h = holder as { node?: unknown; person?: unknown };
  const parts = [h.node, h.person].filter((p): p is string => typeof p === "string");
  return `${String(key)} (${parts.join(" · ")})`;
}

// The titles of a proposal's alternatives, each with the rule it carries:
// `Files, SQLite (must_not_depend from=core/** to=node/**)`.
function alternativesText(alternatives: unknown[]): string {
  return alternatives
    .map((alternative, index) => {
      const title = alternativeTitle(index, alternatives) ?? show(alternative);
      return isMap(alternative) && isMap(alternative.rule) ? `${title} (${ruleText(alternative.rule)})` : title;
    })
    .join(", ");
}

function isMap(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isTitles(value: unknown): value is Record<string, string> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// Decisions a task implements, by subject when the node named them: `Backoff (d1e2f3a4)`.
function decisionsText(ids: unknown[], subjects: unknown): string {
  if (ids.length === 0) {
    return "—";
  }
  const named = isTitles(subjects) ? subjects : {};
  return ids.map((d) => (typeof named[String(d)] === "string" ? `${named[String(d)]} (${show(d)})` : show(d))).join(", ");
}

export function rows(draft: DraftSummary, teamScope: string): Row[] {
  const out: Row[] = [];
  const context = draft.context;
  if (typeof context.subject === "string") {
    out.push({ field: "subject", value: context.subject });
  }
  for (const [field, value] of Object.entries(draft.data)) {
    if (HIDDEN.has(field)) {
      continue;
    }
    // An update lists what it sets: each change on its own row (decision 0121).
    if (field === "changes" && isMap(value)) {
      for (const [changed, to] of Object.entries(value)) {
        out.push({
          field: changed,
          value: changed === "implements" && Array.isArray(to) ? decisionsText(to, context.decision_subjects) : show(to),
        });
      }
      continue;
    }
    if (field === "implements" && Array.isArray(value)) {
      out.push({ field, value: decisionsText(value, context.decision_subjects) });
      continue;
    }
    if (field === "task" && typeof context.task_title === "string") {
      out.push({ field, value: `${context.task_title} (${show(value)})` });
    } else if ((field === "initiative" || field === "scope") && typeof context.initiative_title === "string") {
      out.push({ field, value: `${context.initiative_title} (${show(value)})` });
    } else if (field === "choice") {
      const title = alternativeTitle(value, context.alternatives);
      out.push({ field, value: title === null ? show(value) : `${show(value)}: ${title}` });
    } else if (field === "alternatives" && Array.isArray(value)) {
      out.push({ field, value: alternativesText(value) });
    } else if (field === "recommended") {
      const title = alternativeTitle(value, draft.data.alternatives);
      out.push({ field, value: title === null ? show(value) : `${show(value)}: ${title}` });
    } else if (field === "anchors" && Array.isArray(value)) {
      out.push({ field, value: value.map(anchorText).join(", ") });
    } else if (field === "proposals" && Array.isArray(value)) {
      // A list of proposals (decision e0e7a851): how many; the Sign page lists each.
      out.push({ field, value: String(value.length) });
    } else if ((field === "proposal" || field === "dependency") && isMap(context.dependency)) {
      // A dependency the draft confirms, dismisses or withdraws: `from` waits for `to`.
      const d = context.dependency;
      const end = (title: unknown, task: unknown) => (typeof title === "string" ? title : show(task));
      out.push({ field: "dependency", value: `${end(d.from_title, d.from)} → ${end(d.to_title, d.to)} (${show(value)})` });
    } else if (field === "proposal" && typeof context.queue_person === "string") {
      out.push({ field, value: `${context.queue_person} (${show(value)})` }); // whose queue
    } else if (field === "proposal" && typeof context.proposal_title === "string") {
      out.push({ field, value: `${context.proposal_title} (${show(value)})` }); // a task proposal
    } else if (field === "by" && typeof context.by_subject === "string") {
      out.push({ field, value: `${context.by_subject} (${show(value)})` });
    } else if (field === "tasks" && Array.isArray(value) && isTitles(context.task_titles)) {
      const titles = context.task_titles;
      out.push({ field, value: value.map((task: unknown) => titles[String(task)] ?? show(task)).join(", ") });
    } else if (field === "rules" && Array.isArray(value) && isMap(context.rules)) {
      const rules = context.rules;
      out.push({ field, value: value.map((v: unknown) => ruleVersionText(v, rules)).join(", ") });
    } else if (field === "evaluators" && Array.isArray(value) && isMap(context.keys)) {
      const keys = context.keys;
      out.push({ field, value: value.map((k: unknown) => keyHolderText(k, keys)).join(", ") });
    } else if (field === "rule" && isMap(value)) {
      out.push({ field, value: ruleText(value) }); // a proposal's or a definition's rule
    } else if (field === "rule" && isMap(context.rule) && isMap(context.rule.rule)) {
      // A retirement names a `rule.defined`; the node adds its entry.
      out.push({ field, value: `${ruleText(context.rule.rule)} (${show(value)})` });
    } else if (field === "replaces" && isMap(context.replaces) && typeof context.replaces.point === "string") {
      // The gate a new gate replaces, by its point; the node adds it.
      out.push({ field, value: `${context.replaces.point} (${show(value)})` });
    } else if (field === "scope" && value === "team") {
      out.push({ field, value: teamScope });
    } else {
      out.push({ field, value: show(value) });
    }
  }
  // A revocation names a key; the node adds whose it is.
  if (draft.type === "key.revoked" && typeof context.key_person === "string") {
    out.push({ field: "person", value: context.key_person });
  }
  if (draft.type === "team.created" || draft.type === "organization.created") {
    out.push({ field: "person", value: draft.person });
    if (draft.log_remote !== undefined) {
      out.push({ field: "log_remote", value: draft.log_remote });
    }
    const initial = draft.data.initial_key;
    if (typeof initial === "object" && initial !== null && "key" in initial) {
      out.push({ field: "key", value: show(initial.key) });
    }
  }
  return out;
}
