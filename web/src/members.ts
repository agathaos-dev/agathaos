// How the Settings page shows members, roles and keys (node/src/agatha_node/members.py).
// Display only: who may sign what, and what a revocation leaves behind, come
// from core (agatha_core.members); nothing here decides it.

import type { AccessDraft, Member, MemberKey, MembersView } from "./api";
import type { MessageKey, Translate } from "./i18n";
import { scopeText } from "./present";

// Codes of agatha_core.members' revocation warnings.
const WARNINGS: Record<string, MessageKey> = {
  last_presence_key: "settings.warning.last_presence_key",
  no_admin_left: "settings.warning.no_admin_left",
  no_decider_left: "settings.warning.no_decider_left",
};

const CLASSES: Record<MemberKey["key_class"], MessageKey> = {
  presence: "settings.class.presence",
  node: "settings.class.node",
  encryption: "settings.class.encryption",
};

const CONSEQUENCES: Record<MemberKey["key_class"], MessageKey> = {
  presence: "settings.revokes.presence",
  node: "settings.revokes.node",
  encryption: "settings.revokes.encryption",
};

export function warningText(code: string, person: string, t: Translate): string {
  const key = WARNINGS[code];
  return key === undefined ? code : t(key, { person });
}

export function keyClassText(key: Pick<MemberKey, "key_class">, t: Translate): string {
  return t(CLASSES[key.key_class]);
}

// What revoking a key does, by its class, before core's warnings.
export function revocationText(key: MemberKey, t: Translate): string {
  return t(CONSEQUENCES[key.key_class], { node: key.node ?? "", person: key.person });
}

export function keyDetail(key: MemberKey, t: Translate): string {
  const parts: string[] = [];
  if (key.rp_id !== undefined) {
    parts.push(t("settings.passkeyDomain", { domain: key.rp_id }));
  }
  if (key.added_ms !== undefined) {
    parts.push(t("settings.passkeyAdded", { date: new Date(key.added_ms).toISOString().slice(0, 10) }));
  }
  if (key.node !== undefined) {
    parts.push(key.node);
  }
  if (key.this_node) {
    parts.push(t("settings.thisComputer"));
  }
  if (key.on_this_node) {
    parts.push(t("settings.onThisComputer"));
  }
  parts.push(key.active ? t("settings.active") : t("settings.revoked"));
  return parts.join(" · ");
}

export function me(view: MembersView): Member | undefined {
  return view.members.find((m) => m.person === view.person);
}

// Drafts about persons who are members already (a role, a key).
export function draftsAboutMembers(view: MembersView): AccessDraft[] {
  const known = new Set(view.members.map((m) => m.person));
  return view.drafts.filter((d) => d.person !== null && known.has(d.person));
}

export function roleScopeText(scope: string, title: string | null, t: Translate): string {
  return scopeText(scope, title, t("scope.team"), t("scope.organization"));
}
