import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import type { DraftSummary } from "./api";
import { SENTENCES, explain } from "./explain";
import { LOCALES } from "./i18n";

interface Catalog {
  types: Record<string, { actors: string[]; data: string[]; one_of?: string[][] }>;
}

const catalog = JSON.parse(
  readFileSync(new URL("../../spec/schemas/catalog.json", import.meta.url), "utf8"),
) as Catalog;

// Every type a person signs: those the inbox, Settings and the other pages draft among them.
const PERSON_TYPES = Object.entries(catalog.types)
  .filter(([, type]) => type.actors.includes("person"))
  .map(([name]) => name);

// Types the web drafts (api.draft calls, the organization and passkey routes).
const DRAFTED_FROM_THE_WEB = [
  "decision.signed",
  "decision.rejected",
  "decision.proposed",
  "decision.superseded",
  "signal.handled",
  "task.created",
  "task.updated",
  "task.cancelled",
  "initiative.created",
  "initiative.updated",
  "initiative.cancelled",
  "dependency.confirmed",
  "proposal.dismissed",
  "queue.confirmed",
  "gate.configured",
  "rule.retired",
  "trace_level.changed",
  "person.added",
  "role.granted",
  "role.revoked",
  "key.registered",
  "key.revoked",
  "organization.created",
  "project.created",
  "team.created",
];

const SAMPLE: Record<string, unknown> = {
  name: "Acme",
  webauthn_origins: ["https://agatha.example.com"],
  initial_key: { key: "k_1", public_key: "BA" },
  organization: "org_acme",
  project_event: "sha256:" + "a".repeat(64),
  repo: "github.com/acme/api",
  origin: "https://agatha.example.com",
  person: "p_ana",
  key: "k_ana_1",
  key_class: "presence",
  public_key: "BA",
  role: "dev",
  scope: "team",
  project: "pj_api",
  repos: ["github.com/acme/api"],
  log: "git@github.com:acme/log.git",
  title: "Batch API",
  priority: 1,
  initiative: "sha256:" + "1".repeat(64),
  changes: { title: "New title" },
  task: "sha256:" + "2".repeat(64),
  from: "sha256:" + "2".repeat(64),
  to: "sha256:" + "3".repeat(64),
  proposal: "sha256:" + "4".repeat(64),
  dependency: "sha256:" + "4".repeat(64),
  tasks: ["sha256:" + "2".repeat(64)],
  trace_level: 2,
  session: "sha256:" + "5".repeat(64),
  kind: "tests",
  result: "passed",
  refs: [],
  subject: "Use SQLite",
  alternatives: ["Files", "SQLite"],
  recommended: 1,
  anchors: [],
  choice: 1,
  original: "sha256:" + "6".repeat(64),
  by: "sha256:" + "7".repeat(64),
  rule: { kind: "must_not_depend", from: "core/**", to: "node/**" },
  point: "merge",
  rules: ["sha256:" + "8".repeat(64)],
  strict: false,
  level: 3,
  key_scope: "ks_1",
  severity: 2,
  reason: "Key leaked",
  signal: "sha256:" + "9".repeat(64),
  action: "Rotated",
};

// rule.retired names a rule version by its id; rule.defined carries the rule.
function sample(type: string, field: string): unknown {
  return type === "rule.retired" && field === "rule" ? "sha256:" + "8".repeat(64) : SAMPLE[field];
}

function draftOf(type: string, data?: Record<string, unknown>): DraftSummary {
  // Required fields, and the first of each group of which an event carries one.
  const spec = catalog.types[type];
  const fields = [...(spec?.data ?? []), ...(spec?.one_of ?? []).map((group: string[]) => group[0])];
  return {
    id: "sha256:" + "c".repeat(64),
    short: "cccccccc",
    team: "tm_acme",
    type,
    person: "p_luis",
    data: data ?? Object.fromEntries(fields.map((f) => [f, sample(type, f)])),
    context: {},
    blocked_by: [],
    ready: true,
    created_ms: 0,
  };
}

describe("plain-language drafts", () => {
  it("covers every type the web drafts", () => {
    for (const type of DRAFTED_FROM_THE_WEB) {
      expect(PERSON_TYPES).toContain(type);
    }
  });

  it("has a sentence for every person event type, in every locale, with every placeholder filled", () => {
    for (const type of PERSON_TYPES) {
      for (const locale of LOCALES) {
        const text = explain(locale, draftOf(type));
        expect(text, `${type} in ${locale}`).not.toBeNull();
        expect(text, `${type} in ${locale}`).not.toMatch(/[{}]|undefined|\[object/);
      }
    }
  });

  it("has the same sentences and placeholders in every locale", () => {
    const keys = Object.keys(SENTENCES.en).sort();
    const placeholders = (text: string) => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();
    for (const locale of LOCALES) {
      expect(Object.keys(SENTENCES[locale]).sort()).toEqual(keys);
      for (const key of keys) {
        expect(placeholders(SENTENCES[locale][key] ?? ""), `${key} in ${locale}`).toEqual(
          placeholders(SENTENCES.en[key] ?? ""),
        );
      }
    }
  });

  it("says what the draft changes, with the titles the node adds", () => {
    const grant = draftOf("role.granted", { person: "p_agatha_server", role: "observer", scope: "team" });
    expect(explain("en", { ...grant, team: "tm_example" })).toBe(
      "Gives p_agatha_server the observer role in the whole project tm_example.",
    );
    expect(explain("es", { ...grant, team: "tm_example" })).toBe(
      "Da a p_agatha_server el rol observer en todo el proyecto tm_example.",
    );
    const passkey = draftOf("key.registered", { key: "k_luis_mac", key_class: "presence", person: "p_luis", public_key: "BA" });
    expect(explain("en", passkey, "https://agatha.example.com")).toBe(
      "Registers the passkey k_luis_mac of p_luis for https://agatha.example.com: from then on it signs for p_luis.",
    );
    const named = { ...passkey, context: { passkey_name: "MacBook Chrome" } };
    expect(explain("es", named, "https://agatha.example.com")).toBe(
      "Registra la passkey «MacBook Chrome» (k_luis_mac) de p_luis para https://agatha.example.com: desde entonces firma por p_luis.",
    );
    const signed = { ...draftOf("decision.signed"), context: { subject: "Use SQLite", alternatives: ["Files", "SQLite"] } };
    expect(explain("pt-BR", signed)).toBe(
      "Assina a decisão «Use SQLite» (44444444) com «SQLite»: ela entra em vigor.",
    );
    const cancel = { ...draftOf("task.cancelled"), context: { task_title: "Batch API" } };
    expect(explain("en", cancel)).toBe("Cancels the task «Batch API» (22222222).");
    expect(explain("en", draftOf("task.updated", { task: SAMPLE.task, changes: {} }))).toBe(
      "Replaces the brief of the task 22222222.",
    );
    const replica = draftOf("role.granted", { person: "p_ana", role: "dev", scope: "team", replicates: { log: "org_acme" } });
    expect(explain("en", replica)).toBe(
      "Gives p_ana the dev role in the whole project tm_acme. A copy for tm_acme of a change made in the organization.",
    );
  });

  it("says how many proposals a list confirms or dismisses", () => {
    const proposals = ["sha256:" + "4".repeat(64), "sha256:" + "a".repeat(64)];
    expect(explain("en", draftOf("dependency.confirmed", { proposals }))).toBe(
      "Confirms 2 proposed dependencies: each task waits for the task it depends on.",
    );
    expect(explain("es", draftOf("proposal.dismissed", { proposals }))).toBe(
      "Descarta 2 propuestas: salen de la bandeja.",
    );
    expect(explain("pt-BR", draftOf("dependency.confirmed", { proposals }))).toBe(
      "Confirma 2 dependências propostas: cada tarefa espera pela tarefa da qual depende.",
    );
  });

  it("has no sentence for a type no person signs", () => {
    expect(explain("en", draftOf("gate.evaluated"))).toBeNull();
  });
});
