// The project the Board, Next and queue, Initiatives and the Create page show
// (P15.25): one at a time, picked at the top of the page like Shortcut's team
// switcher. A link names it with `?project=`, so it can be shared; else the
// browser remembers the last one chosen; else the node's first. A project the
// node does not hold is ignored. The Inbox keeps its own filter.
// Only project logs are offered: the node says which of its logs are
// organizations (`kinds` in its info), and those stay in Settings → Organizations.
// The selector shows each project's name (from its members view), blank until it
// is read; the id waits in Technical details.

import { useCallback, useEffect, useState } from "react";

import type { Api, BoardView, NodeInfo } from "./api";
import { type Feedback, describe } from "./feedback";
import type { Translate } from "./i18n";
import { type Refreshable, useRefetchOnFocus } from "./refresh";
import { type TechnicalRow, TechnicalDetails } from "./ui";

const KEY = "agatha.project";

export function rememberedProject(): string | null {
  try {
    return window.localStorage.getItem(KEY);
  } catch {
    return null; // storage blocked: the first project
  }
}

/** The project a page most likely shows: the one a link names, else the one the
 * browser remembers (the node may not hold it: `chosenProject` decides). */
export function likelyProject(search: string): string | null {
  return new URLSearchParams(search).get("project") ?? rememberedProject();
}

export function rememberProject(team: string): void {
  try {
    window.localStorage.setItem(KEY, team);
  } catch {
    // storage blocked: the choice lasts while the page is open
  }
}

/** The node's project logs: an organization log is never a project. A node too
 * old to say which log is which offers them all. */
export function projectsOf(info: Pick<NodeInfo, "teams" | "kinds">): string[] {
  return info.teams.filter((team) => (info.kinds?.[team] ?? "project") === "project");
}

export function chosenProject(teams: readonly string[], search: string): string | null {
  const named = new URLSearchParams(search).get("project");
  for (const wanted of [named, rememberedProject()]) {
    if (wanted !== null && teams.includes(wanted)) {
      return wanted;
    }
  }
  return teams[0] ?? null;
}

export interface ProjectView<T> {
  // The node's projects; null while loading.
  teams: string[] | null;
  team: string | null;
  // Each project's name once its members view answers; its id when that has
  // no name or fails.
  names: Record<string, string>;
  // What the page reads of `team` (its board, its progress), once read.
  view: T | null;
  choose: (team: string) => void;
  reload: () => Promise<void>;
  error: Feedback | null;
}

export type ProjectBoard = ProjectView<BoardView>;

/** The node's projects, the one shown and what `read` answers for it, read again
 * when the window gets the focus back (states change while the page is open). */
export function useProjectView<T>(
  api: Pick<Api, "info" | "members"> & Refreshable,
  search: string,
  t: Translate,
  read: (team: string) => Promise<T>,
): ProjectView<T> {
  const [teams, setTeams] = useState<string[] | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [team, setTeam] = useState<string | null>(null);
  const [shown, setShown] = useState<{ team: string; view: T } | null>(null);
  const [error, setError] = useState<Feedback | null>(null);
  // The project comes from the address the page opened on, once.
  const [opened] = useState(search);
  useEffect(() => {
    let current = true;
    // The project a link names or the browser remembers is most likely the one
    // shown: it is read at once, beside the node's info, and the read below
    // answers from the same request (api.ts).
    const likely = likelyProject(opened);
    if (likely !== null) {
      read(likely).catch(() => undefined);
    }
    api.info().then(
      (info) => {
        if (!current) {
          return;
        }
        const projects = projectsOf(info);
        const chosen = chosenProject(projects, opened);
        if (chosen !== null && new URLSearchParams(opened).get("project") === chosen) {
          rememberProject(chosen); // a shared link is a choice too
        }
        setTeams(projects);
        setTeam(chosen);
        for (const project of projects) {
          // Without its name, the selector shows the id; until its members view
          // answers, nothing (never the id first and the name after).
          const named = (name: string) => current && setNames((was) => ({ ...was, [project]: name === "" ? project : name }));
          api.members(project).then(
            (view) => named(view.name),
            () => named(project),
          );
        }
      },
      (failure: unknown) => current && setError({ text: describe(failure, t), kind: "error" }),
    );
    return () => {
      current = false;
    };
  }, [api, opened, t, read]);
  const reload = useCallback(async () => {
    if (team === null) {
      return;
    }
    try {
      const view = await read(team);
      setShown({ team, view });
    } catch (failure) {
      setError({ text: describe(failure, t), kind: "error" });
    }
  }, [read, team, t]);
  useEffect(() => {
    void reload();
  }, [reload]);
  useRefetchOnFocus(api, reload);
  const choose = useCallback((next: string) => {
    rememberProject(next);
    setError(null);
    setTeam(next);
  }, []);
  return { teams, team, names, view: shown !== null && shown.team === team ? shown.view : null, choose, reload, error };
}

/** The node's projects, the one shown and its board. */
export function useProjectBoard(api: Pick<Api, "info" | "board" | "members"> & Refreshable, search: string, t: Translate): ProjectBoard {
  const read = useCallback((team: string) => api.board(team), [api]);
  return useProjectView(api, search, t, read);
}

/** The selector at the top left of the page, like Shortcut's team switcher: the
 * projects by name; the name alone with one project. A name not read yet is
 * blank, never the id first and the name after. */
export function ProjectPicker(props: { teams: string[]; team: string; names: Record<string, string>; onChange: (team: string) => void; t: Translate }) {
  const { teams, team, names, onChange, t } = props;
  const name = (each: string) => names[each] ?? "";
  const busy = names[team] === undefined ? true : undefined;
  if (teams.length <= 1) {
    return (
      <p className="project-picker" data-testid="project" aria-busy={busy}>
        <span className="visually-hidden">{t("project.pick")}</span> <strong>{name(team)}</strong>
      </p>
    );
  }
  return (
    <label className="project-picker" data-testid="project" aria-busy={busy}>
      <span className="visually-hidden">{t("project.pick")}</span>
      <select value={team} onChange={(e) => onChange(e.target.value)}>
        {teams.map((each) => (
          <option key={each} value={each}>
            {name(each)}
          </option>
        ))}
      </select>
    </label>
  );
}

/** The project's id, for Technical details. */
function projectRow(team: string | null, t: Translate): TechnicalRow | null {
  return team === null ? null : { label: t("technical.project"), value: team };
}

/** The page's header row: the project at the top left, then the page's title,
 * and the project's id folded in Technical details at the right. */
export function WorkHead(props: { title: string; project: Pick<ProjectView<unknown>, "teams" | "team" | "names">; onProject: (team: string) => void; t: Translate }) {
  const { teams, team, names } = props.project;
  return (
    <header className="work-head">
      {teams !== null && team !== null && <ProjectPicker teams={teams} team={team} names={names} onChange={props.onProject} t={props.t} />}
      <h1>{props.title}</h1>
      <TechnicalDetails rows={[projectRow(team, props.t)]} t={props.t} />
    </header>
  );
}
