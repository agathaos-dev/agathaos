// Settings > Integrations > Shortcut (docs/decisions/0192): the person browses the
// node's Shortcut workspace (a team, an epic, an iteration or a search), filters its
// stories, picks some and imports them into an initiative. The node proposes each
// story as a system proposal and drafts the person's acceptance; the Sign page signs
// those drafts with one passkey prompt (CLAUDE.md, invariant 4). The token stays on
// the node: the page learns only whether there is one and its workspace's name.

import { type FormEvent, useMemo, useState } from "react";

import type { Api, ShortcutStatus, ShortcutStories, ShortcutStory, ShortcutWorkspace } from "./api";
import { Pick, useRead } from "./ClickUpSettings";
import { allSelected, importable, selectable, toggleAll, toggleTask } from "./clickup";
import { type Feedback, Message, describe } from "./feedback";
import type { Translate } from "./i18n";
import { INTEGRATIONS_PATH, signPath } from "./routes";
import {
  NO_SHORTCUT_FILTERS,
  type ShortcutFilters,
  type ShortcutSource,
  type ShortcutSourceKind,
  chosen,
  sourceKey,
  storiesQuery,
} from "./shortcut";
import { Command } from "./StartPage";
import { Button } from "./ui";

export type ShortcutApi = Pick<Api, "shortcut" | "shortcutWorkspace" | "shortcutStories" | "shortcutImport">;

export function ShortcutSettings(props: { api: ShortcutApi; teams: string[]; t: Translate; navigate: (url: string) => void }) {
  const { api, teams, t, navigate } = props;
  const [team, setTeam] = useState(teams[0] ?? "");
  const status = useRead(useMemo(() => (team === "" ? null : () => api.shortcut(team)), [api, team]), t);
  return (
    <section className="draft shortcut" data-testid="shortcut">
      <h2>{t("shortcut.title")}</h2>
      <p className="note">{t("shortcut.about")}</p>
      {teams.length > 1 && (
        <label>
          {t("project.pick")}
          <select value={team} onChange={(e) => setTeam(e.target.value)}>
            {teams.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
      )}
      {status.error !== null && <Message message={{ text: status.error, kind: "error" }} />}
      {status.value === null && status.error === null && <p>{t("loading")}</p>}
      {status.value !== null && <Connected key={team} api={api} team={team} status={status.value} t={t} navigate={navigate} />}
    </section>
  );
}

function Connected(props: { api: ShortcutApi; team: string; status: ShortcutStatus; t: Translate; navigate: (url: string) => void }) {
  const { api, team, status, t } = props;
  if (!status.configured) {
    return (
      <div data-testid="shortcut-token">
        <p>{t("shortcut.notConfigured")}</p>
        <Command command={`agatha shortcut token --team ${team}`} t={t} />
      </div>
    );
  }
  return (
    <>
      <p className="note" data-testid="shortcut-configured">
        {status.workspace ? t("shortcut.configuredIn", { workspace: status.workspace }) : t("shortcut.configured")}
      </p>
      {!status.can_import && (
        <p className="note" data-testid="shortcut-cannot">
          {t("shortcut.cannotImport")}
        </p>
      )}
      {status.error !== undefined && <Message message={{ text: t("shortcut.error", { message: status.error }), kind: "error" }} />}
      {status.can_import && status.error === undefined && (
        <Browser api={api} team={team} status={status} t={t} navigate={props.navigate} />
      )}
    </>
  );
}

const KINDS: Record<ShortcutSourceKind, "shortcut.from.group" | "shortcut.from.epic" | "shortcut.from.iteration" | "shortcut.from.query"> = {
  group: "shortcut.from.group",
  epic: "shortcut.from.epic",
  iteration: "shortcut.from.iteration",
  query: "shortcut.from.query",
};

function Browser(props: { api: ShortcutApi; team: string; status: ShortcutStatus; t: Translate; navigate: (url: string) => void }) {
  const { api, team, t } = props;
  const workspace = useRead<ShortcutWorkspace>(useMemo(() => () => api.shortcutWorkspace(team), [api, team]), t);
  const [source, setSource] = useState<ShortcutSource>({ kind: "group", value: "" });
  const [typed, setTyped] = useState("");
  const kind = (value: string) => {
    setSource({ kind: value as ShortcutSourceKind, value: "" });
    setTyped("");
  };
  const search = (event: FormEvent) => {
    event.preventDefault();
    setSource({ kind: "query", value: typed });
  };
  const space = workspace.value;
  return (
    <div className="shortcut-browser" data-testid="shortcut-browser">
      {workspace.error !== null && <Message message={{ text: workspace.error, kind: "error" }} />}
      {space === null && workspace.error === null && <p>{t("loading")}</p>}
      {space !== null && (
        <div className="shortcut-where">
          <label>
            {t("shortcut.from")}
            <select value={source.kind} onChange={(e) => kind(e.target.value)}>
              {Object.entries(KINDS).map(([k, label]) => (
                <option key={k} value={k}>
                  {t(label)}
                </option>
              ))}
            </select>
          </label>
          {source.kind === "group" && (
            <Pick label={t("shortcut.from.group")} value={source.value} t={t} onChange={(v) => setSource({ kind: "group", value: v })}>
              {space.teams.map((g) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                </option>
              ))}
            </Pick>
          )}
          {source.kind === "epic" && (
            <Pick label={t("shortcut.from.epic")} value={source.value} t={t} onChange={(v) => setSource({ kind: "epic", value: v })}>
              {space.epics.map((e) => (
                <option key={e.id} value={String(e.id)}>
                  {e.done ? t("shortcut.doneName", { name: e.name }) : e.name}
                </option>
              ))}
            </Pick>
          )}
          {source.kind === "iteration" && (
            <Pick
              label={t("shortcut.from.iteration")}
              value={source.value}
              t={t}
              onChange={(v) => setSource({ kind: "iteration", value: v })}
            >
              {space.iterations.map((i) => (
                <option key={i.id} value={String(i.id)}>
                  {i.name}
                </option>
              ))}
            </Pick>
          )}
          {source.kind === "query" && (
            <form className="shortcut-search" role="search" onSubmit={search}>
              <label>
                {t("shortcut.search")}
                <input type="search" value={typed} onChange={(e) => setTyped(e.target.value)} />
              </label>{" "}
              <Button type="submit" disabled={typed.trim() === ""}>
                {t("shortcut.searchButton")}
              </Button>
            </form>
          )}
        </div>
      )}
      {space !== null && chosen(source) && (
        <Picker
          key={`${source.kind}:${source.value}`}
          api={api}
          team={team}
          source={source}
          workspace={space}
          status={props.status}
          t={t}
          navigate={props.navigate}
        />
      )}
    </div>
  );
}

export function Picker(props: {
  api: ShortcutApi;
  team: string;
  source: ShortcutSource;
  workspace: ShortcutWorkspace;
  status: ShortcutStatus;
  t: Translate;
  navigate: (url: string) => void;
}) {
  const { api, team, source, workspace, status, t } = props;
  const [filters, setFilters] = useState<ShortcutFilters>(NO_SHORTCUT_FILTERS);
  // The `next` token of each page shown before this one; the first page has none.
  const [pages, setPages] = useState<(string | null)[]>([null]);
  const [selected, setSelected] = useState<number[]>([]);
  const [chosenInitiative, setInitiative] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const current = pages.at(-1) ?? null;
  const query = storiesQuery(source, filters, current);
  const shown = useRead<ShortcutStories>(useMemo(() => () => api.shortcutStories(team, query), [api, team, query]), t);
  const stories = shown.value?.stories ?? [];
  const key = sourceKey(source);
  const known = status.initiatives.map((i) => i.id);
  const remembered = status.defaults[key] ?? null;
  const initiative =
    chosenInitiative ?? (remembered !== null && known.includes(remembered) ? remembered : (status.initiatives[0]?.id ?? ""));
  const stateName = new Map(workspace.states.map((s) => [s.id, s.name]));
  const ownerName = new Map(workspace.members.map((m) => [m.id, m.name]));
  const filter = (change: Partial<ShortcutFilters>) => {
    setFilters((was) => ({ ...was, ...change }));
    setPages([null]);
  };
  const tooMany = selected.length > status.import_max;
  const submit = () => {
    setBusy(true);
    setMessage(null);
    api.shortcutImport(team, initiative, selected, key).then(
      (made) => props.navigate(signPath(made.at(-1)?.short ?? "", INTEGRATIONS_PATH)),
      (error: unknown) => {
        setMessage({ text: describe(error, t), kind: "error" });
        setBusy(false);
      },
    );
  };
  const everything = allSelected(selected, stories);
  const name = (story: ShortcutStory) => story.name;
  return (
    <div className="shortcut-picker" data-testid="shortcut-picker">
      <fieldset className="shortcut-filters" data-testid="shortcut-filters">
        <legend>{t("clickup.filters")}</legend>
        <label>
          {t("shortcut.state")}
          <select value={filters.state} onChange={(e) => filter({ state: e.target.value })}>
            <option value="">{t("clickup.any")}</option>
            {workspace.states.map((s) => (
              <option key={s.id} value={String(s.id)}>
                {workspace.states.some((o) => o.name === s.name && o.workflow !== s.workflow) ? `${s.workflow}: ${s.name}` : s.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("shortcut.label")}
          <select value={filters.label} onChange={(e) => filter({ label: e.target.value })}>
            <option value="">{t("clickup.any")}</option>
            {workspace.labels.map((label) => (
              <option key={label} value={label}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("shortcut.owner")}
          <select value={filters.owner} onChange={(e) => filter({ owner: e.target.value })}>
            <option value="">{t("clickup.any")}</option>
            {workspace.members.map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={filters.includeDone} onChange={(e) => filter({ includeDone: e.target.checked })} />{" "}
          {t("shortcut.includeDone")}
        </label>
      </fieldset>
      {shown.error !== null && <Message message={{ text: shown.error, kind: "error" }} />}
      {shown.value === null && shown.error === null && <p>{t("loading")}</p>}
      {shown.value !== null && stories.length === 0 && <p data-testid="shortcut-none">{t("shortcut.none")}</p>}
      {stories.length > 0 && (
        <table className="shortcut-stories" data-testid="shortcut-stories">
          <caption>{t("shortcut.stories")}</caption>
          <thead>
            <tr>
              <th scope="col">
                <input
                  type="checkbox"
                  aria-label={t("clickup.selectAll")}
                  checked={everything}
                  disabled={!stories.some(selectable)}
                  onChange={(e) => setSelected(toggleAll(selected, stories, e.target.checked))}
                />
              </th>
              <th scope="col">{t("shortcut.story")}</th>
              <th scope="col">{t("shortcut.state")}</th>
              <th scope="col">{t("shortcut.label")}</th>
              <th scope="col">{t("shortcut.owner")}</th>
            </tr>
          </thead>
          <tbody>
            {stories.map((story) => (
              <tr key={story.id} data-testid="shortcut-story" data-id={story.id} aria-disabled={story.imported || undefined}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={t("clickup.choose", { name: name(story) })}
                    checked={selected.includes(story.id)}
                    disabled={story.imported}
                    onChange={(e) => setSelected(toggleTask(selected, story, e.target.checked))}
                  />
                </td>
                <td>
                  {story.url !== null ? (
                    <a href={story.url} target="_blank" rel="noreferrer">
                      {name(story)}
                    </a>
                  ) : (
                    name(story)
                  )}
                  {story.imported && (
                    <span className="badge" data-testid="imported">
                      {" "}
                      {t(story.worked ? "clickup.worked" : "clickup.imported")}
                    </span>
                  )}
                  {!story.imported && story.proposed && (
                    <span className="badge" data-testid="proposed">
                      {" "}
                      {t("clickup.proposed")}
                    </span>
                  )}
                </td>
                <td>{story.state !== null ? (stateName.get(story.state) ?? "") : ""}</td>
                <td>{story.labels.join(", ")}</td>
                <td>{story.owners.map((o) => ownerName.get(o) ?? o).join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {shown.value !== null && (pages.length > 1 || shown.value.next !== null) && (
        <nav className="pager" aria-label={t("clickup.page", { page: pages.length })}>
          <Button disabled={pages.length === 1} onClick={() => setPages(pages.slice(0, -1))}>
            {t("clickup.previous")}
          </Button>{" "}
          <span>{t("clickup.page", { page: pages.length })}</span>{" "}
          <Button
            disabled={shown.value.next === null}
            onClick={() => shown.value?.next != null && setPages([...pages, shown.value.next])}
          >
            {t("clickup.next")}
          </Button>
        </nav>
      )}
      <div className="shortcut-import" data-testid="shortcut-import">
        <label>
          {t("clickup.initiative")}
          <select value={initiative} onChange={(e) => setInitiative(e.target.value)}>
            {status.initiatives.map((i) => (
              <option key={i.id} value={i.id}>
                {i.title}
              </option>
            ))}
          </select>
        </label>
        <p className="count" data-testid="shortcut-selected">
          {t("clickup.selected", { count: selected.length })}
        </p>
        {tooMany && (
          <p className="note" data-testid="shortcut-too-many">
            {t("shortcut.tooMany", { max: status.import_max })}
          </p>
        )}
        <p className="note">{t("shortcut.importNote")}</p>
        <Message message={message} />
        <Button variant="primary" disabled={busy || initiative === "" || !importable(selected, status.import_max)} onClick={submit}>
          {t("clickup.import")}
        </Button>
      </div>
    </div>
  );
}
