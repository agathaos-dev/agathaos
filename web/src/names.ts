// People, agents, systems and keys by name (P15.22): a person by the name the
// log gave them (`person.added`, read from the node's members view), an agent by
// its tool and the person it works for, a system by its source and node, a key by
// its computer and person. Display only: the names come from the node; when one
// is missing the views say so in words, and the ids wait in Technical details.

import { useEffect, useState } from "react";

import type { Api, KeyHolder, Keys, MembersView } from "./api";
import type { MessageKey, Translate } from "./i18n";

export interface Names {
  persons: Record<string, string>;
  // The log's own name (a project's or an organization's), when known.
  log?: string;
}

export const NO_NAMES: Names = { persons: {} };

// A team's founder has no name in the log: core names them by their id
// (`team.created` carries none), which is no name to show.
export function namesOf(view: Pick<MembersView, "members"> & Partial<Pick<MembersView, "name">>): Names {
  const named = view.members.filter((m) => m.name !== "" && m.name !== m.person);
  const persons = Object.fromEntries(named.map((m) => [m.person, m.name]));
  return view.name === undefined || view.name === "" ? { persons } : { persons, log: view.name };
}

// The names of a team's people, from its members view; none until it answers,
// or when it cannot.
export function useNames(api: Pick<Api, "members">, team: string | null): Names {
  const [names, setNames] = useState<Names>(NO_NAMES);
  useEffect(() => {
    if (team === null) {
      return;
    }
    let current = true;
    api.members(team).then(
      (view) => {
        if (current) {
          setNames(namesOf(view));
        }
      },
      () => undefined, // without names the views say "someone" and keep the ids folded
    );
    return () => {
      current = false;
    };
  }, [api, team]);
  return names;
}

// The names of several teams' people (the inbox reads several logs).
export function useNamesByTeam(api: Pick<Api, "members">, teams: string[]): Record<string, Names> {
  const [names, setNames] = useState<Record<string, Names>>({});
  const key = teams.join("\n");
  useEffect(() => {
    let current = true;
    for (const team of key === "" ? [] : key.split("\n")) {
      api.members(team).then(
        (view) => {
          if (current) {
            setNames((was) => ({ ...was, [team]: namesOf(view) }));
          }
        },
        () => undefined,
      );
    }
    return () => {
      current = false;
    };
  }, [api, key]);
  return names;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

export function personName(person: unknown, names: Names, t: Translate): string {
  const id = text(person);
  return (id === null ? undefined : names.persons[id]) ?? t("names.someone");
}

// `Luis`, `claude-code for Luis`, `git for Luis`, `agatha-scan on n_ci`.
export function actorName(actor: unknown, names: Names, t: Translate): string {
  if (typeof actor !== "object" || actor === null) {
    return t("names.someone");
  }
  const a = actor as Record<string, unknown>;
  if (a.kind === "person") {
    return personName(a.person, names, t);
  }
  const tool = text(a.tool) ?? text(a.source);
  if (a.kind === "agent" || text(a.person) !== null) {
    // An agent, or a system working for a person (a git hook, a connector).
    const fallback = a.kind === "agent" ? "names.anAgent" : "names.aSystem";
    return t("names.agent", { tool: tool ?? t(fallback), person: personName(a.person, names, t) });
  }
  const node = text(a.node);
  if (tool !== null && node !== null) {
    return t("names.system", { source: tool, node });
  }
  return tool ?? node ?? t("names.aSystem");
}

// `n_ci (Luis)`, `n_ci (Luis · revoked)`; a key the log never registered says so.
export function keyName(key: string, keys: Keys, names: Names, t: Translate): string {
  const holder: KeyHolder | null | undefined = keys[key];
  if (holder === undefined || holder === null) {
    return t("names.unnamedKey");
  }
  const person = personName(holder.person, names, t);
  const parts = [person, holder.active ? null : t("settings.revoked")].filter((p) => p !== null);
  return holder.node === null
    ? t("names.keyOf", { who: parts.join(" · ") })
    : t("names.keyOn", { node: holder.node, who: parts.join(" · ") });
}

// The technical row of an actor: its person id, tool, node or source as recorded.
export function actorCode(actor: unknown): string {
  if (typeof actor !== "object" || actor === null) {
    return JSON.stringify(actor);
  }
  const a = actor as Record<string, unknown>;
  return [text(a.person), text(a.node), text(a.tool) ?? text(a.source)].filter((p) => p !== null).join(" · ");
}

const INVALID: Record<string, MessageKey> = {
  role_missing: "invalid.role_missing",
  key_revoked: "invalid.key_revoked",
  not_session_owner: "invalid.not_session_owner",
};

// "Not valid: signed by someone without that role. It changed nothing."; the
// reason code waits in Technical details.
export function invalidText(reason: string, t: Translate): string {
  return t("invalid.sentence", { why: t(INVALID[reason] ?? "invalid.other") });
}
