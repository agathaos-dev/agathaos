// Who runs a team (P15.16, decision ad58d7a6): the Team area of Settings and its
// link in the navigation are shown only to a person who may change the team. The
// web decides nothing here: core says what the node's person may sign
// (core/src/agatha_core/members.py), `person.added` when they hold admin in the
// log with a passkey, and the scopes where they may grant roles (an admin of an
// initiative holds one).

import { useCallback, useEffect, useState } from "react";

import type { Api, MembersView } from "./api";
import { mayCreate } from "./board";
import { projectsOf } from "./project";
import { type Refreshable, useRefetchOnFocus } from "./refresh";

export function isAdmin(view: Pick<MembersView, "actions" | "role_scopes">): boolean {
  return view.actions.includes("person.added") || view.role_scopes.length > 0;
}

// What the navigation needs to know about the node: whether its first run is still
// under way (Get started is shown only then), whether the person runs a log, and
// whether they may create a task or an initiative in one of its projects (Create,
// P15.25: core says so in each board's `actions`).
export interface NavState {
  starting: boolean;
  admin: boolean;
  create: boolean;
}

export function useNavState(api: (Pick<Api, "info" | "members" | "onboarding" | "board" | "idle"> & Refreshable) | null): NavState | null {
  const [state, setState] = useState<NavState | null>(null);
  // Read once, then again after this page wrote something (signing may found a
  // team or finish the first run) or the person came back to the tab, never per
  // page change (refresh.ts).
  const [round, setRound] = useState(0);
  useRefetchOnFocus(api, useCallback(() => setRound((n) => n + 1), []), ["refresh", "changed"]);
  useEffect(() => {
    if (api === null) {
      return;
    }
    let current = true;
    const read = async (): Promise<NavState | null> => {
      // A read per log: after the page's own (prefetch.ts), and none once the
      // sidebar is gone.
      await api.idle();
      if (!current) {
        return null;
      }
      const info = await api.info();
      const [views, boards, onboarding] = await Promise.all([
        Promise.allSettled(info.teams.map((team) => api.members(team))),
        // Create opens a project's board: an organization log is not one.
        Promise.allSettled(projectsOf(info).map((team) => api.board(team))),
        api.onboarding().catch(() => null),
      ]);
      const admin = views.some((v) => v.status === "fulfilled" && isAdmin(v.value));
      const create = boards.some((b) => b.status === "fulfilled" && mayCreate(b.value));
      const starting = onboarding !== null && !onboarding.hosted && onboarding.current !== null;
      return { starting, admin, create };
    };
    read().then(
      (next) => current && next !== null && setState(next),
      () => current && setState({ starting: false, admin: false, create: false }),
    );
    return () => {
      current = false;
    };
  }, [api, round]);
  return state;
}
