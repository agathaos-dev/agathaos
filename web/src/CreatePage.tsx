// The Create page (P15.25), opened by Create at the top of the sidebar, as in
// Shortcut: a task or an initiative, in one project. The project comes first
// (the same selector and memory as the Board, `./project`), then the kind, each
// explained in one line, then its form: for a task, the initiative it goes into.
// The forms are those of W1 (`./create`, decision 0133), moved from the Board's
// toolbar: each makes a person draft the passkey signs on the Sign page, and is
// offered only where core says the viewer may create (`actions`).

import { useState } from "react";

import type { Api, BoardView } from "./api";
import { type Creatable, NewInitiative, NewTask } from "./create";
import { Message } from "./feedback";
import type { Locale, MessageKey, Translate } from "./i18n";
import { navigate as goTo } from "./nav";
import { creatable } from "./board";
import { WorkHead, useProjectBoard } from "./project";
import type { Refreshable } from "./refresh";
import { BOARD_PATH, workPath } from "./routes";
import { EmptyState, NoTeam } from "./ui";

// The sidebar reads these without loading this page (board.ts).
export { creatable, mayCreate } from "./board";

export type CreatePageApi = Pick<Api, "info" | "board" | "draft" | "members"> & Refreshable;

type Kind = "task" | "initiative";

const KINDS: { kind: Kind; label: MessageKey; hint: MessageKey }[] = [
  { kind: "task", label: "create.kindTask", hint: "create.kindTaskHint" },
  { kind: "initiative", label: "create.kindInitiative", hint: "create.kindInitiativeHint" },
];

function Forms(props: { team: string; view: BoardView; api: CreatePageApi; navigate: (url: string) => void; locale: Locale; t: Translate }) {
  const { team, view, api, navigate, locale, t } = props;
  const targets = creatable(view);
  const allowed: Record<Kind, boolean> = { task: targets.length > 0, initiative: view.actions?.includes("initiative.created") === true };
  const [kind, setKind] = useState<Kind>(allowed.task ? "task" : "initiative");
  if (!allowed.task && !allowed.initiative) {
    return <EmptyState testId="cannot-create">{t("create.none")}</EmptyState>;
  }
  return (
    <>
      <fieldset className="create-kind" data-testid="create-kind">
        <legend>{t("create.kind")}</legend>
        {KINDS.map((each) => (
          <label key={each.kind} className="check">
            <input
              type="radio"
              name="kind"
              value={each.kind}
              checked={kind === each.kind}
              disabled={!allowed[each.kind]}
              aria-describedby={`kind-${each.kind}`}
              onChange={() => setKind(each.kind)}
            />{" "}
            <strong>{t(each.label)}</strong>
            <span className="muted" id={`kind-${each.kind}`} data-testid={`hint-${each.kind}`}>
              {" "}
              {t(each.hint)}
            </span>
          </label>
        ))}
        {!allowed.task && <p className="muted">{t("create.taskNeedsInitiative")}</p>}
      </fieldset>
      {kind === "task" && allowed.task && (
        <NewTask key={team} team={team} initiatives={targets} back={BOARD_PATH} api={api} navigate={navigate} locale={locale} t={t} bare />
      )}
      {kind === "initiative" && allowed.initiative && (
        <NewInitiative key={team} team={team} back={workPath("initiatives")} api={api} navigate={navigate} locale={locale} t={t} bare />
      )}
    </>
  );
}

export function CreatePage(props: {
  api: CreatePageApi;
  locale: Locale;
  t: Translate;
  search?: string;
  replace?: (url: string) => void;
  navigate?: (url: string) => void;
}) {
  const { api, locale, t } = props;
  const replace = props.replace ?? ((url: string) => window.history.replaceState(null, "", url));
  const navigate = props.navigate ?? goTo;
  const project = useProjectBoard(api, props.search ?? window.location.search, t);
  const { teams, team, view } = project;
  const onProject = (next: string) => {
    project.choose(next);
    replace(`/create?${new URLSearchParams({ project: next }).toString()}`);
  };
  return (
    <>
      <WorkHead title={t("create.title")} project={project} onProject={onProject} t={t} />
      <p className="intro">{t("create.intro")}</p>
      <Message message={project.error} />
      {view === null && teams?.length !== 0 && project.error === null && <p>{t("loading")}</p>}
      {teams !== null && teams.length === 0 && <NoTeam t={t} />}
      {team !== null && view !== null && <Forms key={team} team={team} view={view} api={api} navigate={navigate} locale={locale} t={t} />}
    </>
  );
}
