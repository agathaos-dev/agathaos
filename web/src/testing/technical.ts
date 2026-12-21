// Helpers for the tests of people by name and Technical details (P15.22).

import type { MembersView } from "../api";

// What a page shows outside its Technical details folds, for tests that check
// no id, hash, key or rule code is visible elsewhere.
export function visibleText(root: HTMLElement): string {
  const copy = root.cloneNode(true) as HTMLElement;
  for (const fold of copy.querySelectorAll('[data-testid="technical"]')) {
    fold.remove();
  }
  return copy.textContent ?? "";
}

// A team's members view naming its people, the node's answer the pages read names from.
export function membersView(team: string, people: Record<string, string>): MembersView {
  return {
    team,
    kind: "team",
    name: "Acme",
    person: "p_example",
    node: "n_luis",
    actions: [],
    roles: [],
    role_scopes: [],
    members: Object.entries(people).map(([person, name]) => ({
      person,
      name,
      added_by: "p_example",
      roles: [],
      keys: [],
      actions: [],
    })),
    drafts: [],
  };
}

export const PEOPLE = { p_example: "Luis", p_ana: "Ana", p_dora: "Dora" };
