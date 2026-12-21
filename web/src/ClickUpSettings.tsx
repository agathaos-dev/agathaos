// Settings > Integrations > ClickUp (docs/decisions/0188): the person browses a
// ClickUp workspace through the node (Workspace > Space > Folder > List, folderless
// lists included), filters a list's tasks, picks some and imports them into an
// initiative. The node proposes each task as a system proposal and drafts the
// person's acceptance; the Sign page signs those drafts with one passkey prompt
// (CLAUDE.md, invariant 4). The token stays on the node: the page learns only
// whether there is one and which workspaces it sees.

import { type ReactNode, useEffect, useMemo, useState } from "react";

import type { Api, ClickUpList, ClickUpNamed, ClickUpSpace, ClickUpStatus, ClickUpTasks } from "./api";
import {
  type ClickUpFilters,
  NO_FILTERS,
  allSelected,
  importable,
  selectable,
  tasksQuery,
  toggleAll,
  toggleTask,
} from "./clickup";
import { type Feedback, Message, describe } from "./feedback";
import type { Translate } from "./i18n";
import { INTEGRATIONS_PATH, signPath } from "./routes";
import { Command } from "./StartPage";
import { Button } from "./ui";

export type ClickUpApi = Pick<Api, "clickup" | "clickupSpaces" | "clickupSpace" | "clickupList" | "clickupTasks" | "clickupImport" | "clickupSetWorking">;

export function Pick(props: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  t: Translate;
  children: ReactNode;
  testId?: string;
}) {
  return (
    <label>
      {props.label}
      <select value={props.value} onChange={(e) => props.onChange(e.target.value)} data-testid={props.testId}>
        <option value="">{props.t("clickup.pick")}</option>
        {props.children}
      </select>
    </label>
  );
}

// What one read of ClickUp gives, or the error it ended with.
export function useRead<T>(read: (() => Promise<T>) | null, t: Translate): { value: T | null; error: string | null } {
  const [state, setState] = useState<{ value: T | null; error: string | null }>({ value: null, error: null });
  useEffect(() => {
    let live = true;
    setState({ value: null, error: null });
    read?.().then(
      (value) => live && setState({ value, error: null }),
      (error: unknown) => live && setState({ value: null, error: describe(error, t) }),
    );
    return () => {
      live = false;
    };
  }, [read, t]);
  return state;
}

export function ClickUpSettings(props: { api: ClickUpApi; teams: string[]; t: Translate; navigate: (url: string) => void }) {
  const { api, teams, t, navigate } = props;
  const [team, setTeam] = useState(teams[0] ?? "");
  const status = useRead(useMemo(() => (team === "" ? null : () => api.clickup(team)), [api, team]), t);
  return (
    <section className="draft clickup" data-testid="clickup">
      <h2>{t("clickup.title")}</h2>
      <p className="note">{t("clickup.about")}</p>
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

function Connected(props: { api: ClickUpApi; team: string; status: ClickUpStatus; t: Translate; navigate: (url: string) => void }) {
  const { api, team, status, t } = props;
  if (!status.configured) {
    return (
      <div data-testid="clickup-token">
        <p>{t("clickup.notConfigured")}</p>
        <Command command={`agatha clickup token --team ${team}`} t={t} />
      </div>
    );
  }
  return (
    <>
      <p className="note" data-testid="clickup-configured">
        {t("clickup.configured")}
      </p>
      {!status.can_import && (
        <p className="note" data-testid="clickup-cannot">
          {t("clickup.cannotImport")}
        </p>
      )}
      {status.error !== undefined && <Message message={{ text: t("clickup.error", { message: status.error }), kind: "error" }} />}
      {status.can_import && status.workspaces !== undefined && (
        <Browser api={api} team={team} status={status} t={t} navigate={props.navigate} />
      )}
    </>
  );
}

function Browser(props: { api: ClickUpApi; team: string; status: ClickUpStatus; t: Translate; navigate: (url: string) => void }) {
  const { api, team, status, t } = props;
  const workspaces = status.workspaces ?? [];
  const [workspace, setWorkspace] = useState(workspaces.length === 1 ? (workspaces[0]?.id ?? "") : "");
  const [space, setSpace] = useState("");
  const [list, setList] = useState("");
  const spaces = useRead(
    useMemo(() => (workspace === "" ? null : () => api.clickupSpaces(team, workspace)), [api, team, workspace]),
    t,
  );
  const tree = useRead<ClickUpSpace>(
    useMemo(() => (space === "" ? null : () => api.clickupSpace(team, space)), [api, team, space]),
    t,
  );
  const lists: ClickUpNamed[] = tree.value === null ? [] : [...tree.value.folders.flatMap((f) => f.lists), ...tree.value.lists];
  // A level with one choice only is chosen at once, as a single workspace is.
  const onlySpace = spaces.value?.length === 1 ? (spaces.value[0]?.id ?? "") : "";
  const onlyList = lists.length === 1 ? (lists[0]?.id ?? "") : "";
  useEffect(() => {
    if (onlySpace !== "") {
      setSpace((was) => (was === "" ? onlySpace : was));
    }
  }, [onlySpace]);
  useEffect(() => {
    if (onlyList !== "") {
      setList((was) => (was === "" ? onlyList : was));
    }
  }, [onlyList]);
  const listName = lists.find((l) => l.id === list)?.name ?? "";
  return (
    <div className="clickup-browser" data-testid="clickup-browser">
      <div className="clickup-where">
        <Pick label={t("clickup.workspace")} value={workspace} t={t} onChange={(v) => (setWorkspace(v), setSpace(""), setList(""))}>
          {workspaces.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </Pick>
        {spaces.value !== null && (
          <Pick label={t("clickup.space")} value={space} t={t} onChange={(v) => (setSpace(v), setList(""))}>
            {spaces.value.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
          </Pick>
        )}
        {tree.value !== null && (
          <Pick label={t("clickup.list")} value={list} t={t} onChange={setList}>
            {tree.value.folders.map((folder) => (
              <optgroup key={folder.id} label={folder.name}>
                {folder.lists.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.name}
                  </option>
                ))}
              </optgroup>
            ))}
            {tree.value.lists.length > 0 && (
              <optgroup label={t("clickup.noFolder")}>
                {tree.value.lists.map((l) => (
                  <option key={l.id} value={l.id}>
                    {l.name}
                  </option>
                ))}
              </optgroup>
            )}
          </Pick>
        )}
      </div>
      {[spaces.error, tree.error].map(
        (error, i) => error !== null && <Message key={i} message={{ text: error, kind: "error" }} />,
      )}
      {list !== "" && tree.value !== null && (
        <Picker
          key={list}
          api={api}
          team={team}
          list={list}
          listName={listName}
          tags={tree.value.tags}
          status={status}
          t={t}
          navigate={props.navigate}
        />
      )}
    </div>
  );
}

export function Picker(props: {
  api: ClickUpApi;
  team: string;
  list: string;
  listName: string;
  tags: string[];
  status: ClickUpStatus;
  t: Translate;
  navigate: (url: string) => void;
}) {
  const { api, team, list, status, t } = props;
  const [filters, setFilters] = useState<ClickUpFilters>(NO_FILTERS);
  const [page, setPage] = useState(0);
  const [selected, setSelected] = useState<string[]>([]);
  const [chosenInitiative, setInitiative] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [working, setWorking] = useState<string | null | undefined>(undefined);
  const [workingMessage, setWorkingMessage] = useState<Feedback | null>(null);
  const details = useRead<ClickUpList>(useMemo(() => () => api.clickupList(team, list), [api, team, list]), t);
  const query = tasksQuery(filters, page);
  const shown = useRead<ClickUpTasks>(useMemo(() => () => api.clickupTasks(team, list, query), [api, team, list, query]), t);
  const tasks = shown.value?.tasks ?? [];
  const known = status.initiatives.map((i) => i.id);
  const remembered = details.value?.default_initiative ?? status.defaults[list] ?? null;
  const initiative =
    chosenInitiative ?? (remembered !== null && known.includes(remembered) ? remembered : (status.initiatives[0]?.id ?? ""));
  const filter = (change: Partial<ClickUpFilters>) => {
    setFilters((was) => ({ ...was, ...change }));
    setPage(0);
  };
  const tooMany = selected.length > status.import_max;
  const submit = () => {
    setBusy(true);
    setMessage(null);
    api.clickupImport(team, list, initiative, selected).then(
      (made) => props.navigate(signPath(made.at(-1)?.short ?? "", INTEGRATIONS_PATH)),
      (error: unknown) => {
        setMessage({ text: describe(error, t), kind: "error" });
        setBusy(false);
      },
    );
  };
  const workingStatus = working !== undefined ? working : (details.value?.working_status ?? null);
  const chooseWorking = (value: string) => {
    const next = value === "" ? null : value;
    setWorkingMessage(null);
    api.clickupSetWorking(team, list, next).then(
      (saved) => {
        setWorking(saved);
        setWorkingMessage({ text: t("clickup.workingSaved"), kind: "ok" });
      },
      (error: unknown) => setWorkingMessage({ text: describe(error, t), kind: "error" }),
    );
  };
  const everything = allSelected(selected, tasks);
  return (
    <div className="clickup-picker" data-testid="clickup-picker">
      <fieldset className="clickup-filters" data-testid="clickup-filters">
        <legend>{t("clickup.filters")}</legend>
        <label>
          {t("clickup.status")}
          <select value={filters.status} onChange={(e) => filter({ status: e.target.value })}>
            <option value="">{t("clickup.any")}</option>
            {(details.value?.statuses ?? []).map((s) => (
              <option key={s.status} value={s.status}>
                {s.status}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("clickup.tag")}
          <select value={filters.tag} onChange={(e) => filter({ tag: e.target.value })}>
            <option value="">{t("clickup.any")}</option>
            {props.tags.map((tag) => (
              <option key={tag} value={tag}>
                {tag}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("clickup.assignee")}
          <select value={filters.assignee} onChange={(e) => filter({ assignee: e.target.value })}>
            <option value="">{t("clickup.any")}</option>
            {(details.value?.members ?? []).map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={filters.includeClosed}
            onChange={(e) => filter({ includeClosed: e.target.checked })}
          />{" "}
          {t("clickup.includeClosed")}
        </label>
      </fieldset>
      {shown.error !== null && <Message message={{ text: shown.error, kind: "error" }} />}
      {shown.value === null && shown.error === null && <p>{t("loading")}</p>}
      {shown.value !== null && tasks.length === 0 && <p data-testid="clickup-none">{t("clickup.none")}</p>}
      {tasks.length > 0 && (
        <table className="clickup-tasks" data-testid="clickup-tasks">
          <caption>{t("clickup.tasks", { list: props.listName })}</caption>
          <thead>
            <tr>
              <th scope="col">
                <input
                  type="checkbox"
                  aria-label={t("clickup.selectAll")}
                  checked={everything}
                  disabled={!tasks.some(selectable)}
                  onChange={(e) => setSelected(toggleAll(selected, tasks, e.target.checked))}
                />
              </th>
              <th scope="col">{t("clickup.task")}</th>
              <th scope="col">{t("clickup.status")}</th>
              <th scope="col">{t("clickup.tag")}</th>
              <th scope="col">{t("clickup.assignee")}</th>
            </tr>
          </thead>
          <tbody>
            {tasks.map((task) => (
              <tr key={task.id} data-testid="clickup-task" data-id={task.id} aria-disabled={task.imported || undefined}>
                <td>
                  <input
                    type="checkbox"
                    aria-label={t("clickup.choose", { name: task.name })}
                    checked={selected.includes(task.id)}
                    disabled={task.imported}
                    onChange={(e) => setSelected(toggleTask(selected, task, e.target.checked))}
                  />
                </td>
                <td>
                  {task.url !== null ? (
                    <a href={task.url} target="_blank" rel="noreferrer">
                      {task.name}
                    </a>
                  ) : (
                    task.name
                  )}
                  {task.parent !== undefined && (
                    <span className="muted parent" data-testid="parent">
                      {" "}
                      {t("clickup.subtaskOf", { parent: task.parent.name ?? task.parent.id })}
                    </span>
                  )}
                  {task.imported && (
                    <span className="badge" data-testid="imported">
                      {" "}
                      {t(task.worked ? "clickup.worked" : "clickup.imported")}
                    </span>
                  )}
                  {!task.imported && task.proposed && (
                    <span className="badge" data-testid="proposed">
                      {" "}
                      {t("clickup.proposed")}
                    </span>
                  )}
                </td>
                <td>{task.status}</td>
                <td>{task.tags.join(", ")}</td>
                <td>{task.assignees.join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {shown.value !== null && (page > 0 || !shown.value.last_page) && (
        <nav className="pager" aria-label={t("clickup.page", { page: page + 1 })}>
          <Button disabled={page === 0} onClick={() => setPage(page - 1)}>
            {t("clickup.previous")}
          </Button>{" "}
          <span>{t("clickup.page", { page: page + 1 })}</span>{" "}
          <Button disabled={shown.value.last_page} onClick={() => setPage(page + 1)}>
            {t("clickup.next")}
          </Button>
        </nav>
      )}
      <div className="clickup-working" data-testid="clickup-working">
        <label>
          {t("clickup.working")}
          <select value={workingStatus ?? ""} onChange={(e) => chooseWorking(e.target.value)}>
            <option value="">{t("clickup.workingNone")}</option>
            {(details.value?.statuses ?? []).map((s) => (
              <option key={s.status} value={s.status}>
                {s.status}
              </option>
            ))}
          </select>
        </label>
        <p className="note">{t("clickup.workingNote")}</p>
        <Message message={workingMessage} />
      </div>
      <div className="clickup-import" data-testid="clickup-import">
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
        <p className="count" data-testid="clickup-selected">
          {t("clickup.selected", { count: selected.length })}
        </p>
        {tooMany && (
          <p className="note" data-testid="clickup-too-many">
            {t("clickup.tooMany", { max: status.import_max })}
          </p>
        )}
        <p className="note">{t("clickup.importNote")}</p>
        <Message message={message} />
        <Button
          variant="primary"
          disabled={busy || initiative === "" || !importable(selected, status.import_max)}
          onClick={submit}
        >
          {t("clickup.import")}
        </Button>
      </div>
    </div>
  );
}
