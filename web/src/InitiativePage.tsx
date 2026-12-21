// An initiative's page (decision 0121): its title, computed state, priority and
// repositories, its brief with who wrote it, and its tasks with their states,
// linked to their Task views, as the node serves them from core's projection
// (node/src/agatha_node/initiatives.py). The Board links each initiative here
// and stays read-only. A decider of the initiative drafts a new brief
// (`initiative.updated`, with no other change), offered when core says they
// may; the person signs it on the Sign page with the passkey (CLAUDE.md,
// invariant 4), which links back. The brief appears only when the node
// decrypted it for this person. A dev of the initiative creates a task in it
// ("New task", `./create`, W1), signed the same way.

import { type FormEvent, useCallback, useEffect, useState } from "react";

import type { Api, InitiativeView } from "./api";
import { Authored } from "./brief";
import { NewTask } from "./create";
import { type Feedback, Message, describe } from "./feedback";
import { type Locale, type Translate, fieldLabel, taskStateTitle } from "./i18n";
import { navigate as goTo } from "./nav";
import { useRefetchOnFocus } from "./refresh";
import { initiativePath, signPath, taskPath } from "./routes";
import { Button, ShortId } from "./ui";

function EditBrief(props: { view: InitiativeView; t: Translate; busy: boolean; draft: (brief: string) => void }) {
  const { view, t, busy } = props;
  const before = view.brief.state === "available" ? view.brief.text : "";
  const [brief, setBrief] = useState(before);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    props.draft(brief);
  };
  return (
    <details className="edit" data-testid="edit-initiative">
      <summary>{t("initiative.edit")}</summary>
      <form onSubmit={submit}>
        <p className="muted">{t("task.editNote")}</p>
        <label>
          {t("brief.markdown")}
          <textarea rows={12} value={brief} onChange={(e) => setBrief(e.target.value)} />
        </label>
        <Button type="submit" variant="primary" disabled={busy || brief.trim() === "" || brief === before}>
          {t("initiative.saveDraft")}
        </Button>
      </form>
    </details>
  );
}

function Initiative(props: {
  view: InitiativeView;
  team: string;
  locale: Locale;
  t: Translate;
  busy: boolean;
  draft: (brief: string) => void;
  api: Api;
  navigate: (url: string) => void;
}) {
  const { view, team, locale, t } = props;
  const { initiative } = view;
  const [waiting] = view.drafts;
  return (
    <article className="decision initiative" data-state={initiative.state}>
      <header className="decision-head">
        <h1>{initiative.title}</h1>
        <span className="state" data-testid="state" data-state={initiative.state}>
          {taskStateTitle(locale, initiative.state)}
        </span>
      </header>
      <dl>
        <div className="row">
          <dt>{fieldLabel(locale, "priority")}</dt>
          <dd>{String(initiative.priority)}</dd>
        </div>
        <div className="row">
          <dt>{fieldLabel(locale, "repos")}</dt>
          <dd>{initiative.repos.join(", ")}</dd>
        </div>
        <div className="row">
          <dt>{t("sign.id")}</dt>
          <dd>
            <ShortId id={view.id} />
          </dd>
        </div>
      </dl>
      <section className="draft" data-testid="brief-section">
        <h2>{t("brief.title")}</h2>
        <Authored text={view.brief} none={t("brief.none")} testId="brief" locale={locale} t={t} />
        {waiting !== undefined && (
          <p className="note">
            {t("inbox.waiting", { short: waiting.short })}{" "}
            <a href={signPath(waiting.short, initiativePath(team, view.id))}>{t("inbox.signWaiting")}</a>
          </p>
        )}
        {waiting === undefined && view.actions.includes("initiative.updated") && (
          <EditBrief
            key={view.brief.state === "available" ? (view.brief.event ?? "") : ""}
            view={view}
            t={t}
            busy={props.busy}
            draft={props.draft}
          />
        )}
        {waiting === undefined && !view.actions.includes("initiative.updated") && (
          <p className="note">{t("initiative.cannotEdit")}</p>
        )}
      </section>
      <section className="draft">
        <h2>{t("initiative.tasks")}</h2>
        {view.actions.includes("task.created") && (
          <NewTask
            team={team}
            initiatives={[{ id: view.id, title: initiative.title, decisions: view.decisions }]}
            back={initiativePath(team, view.id)}
            api={props.api}
            navigate={props.navigate}
            locale={locale}
            t={t}
          />
        )}
        {view.tasks.length === 0 ? (
          <p className="muted">{t("initiative.noTasks")}</p>
        ) : (
          <ul data-testid="tasks">
            {view.tasks.map((task) => (
              <li key={task.id}>
                <a href={taskPath(team, task.id)}>{task.title}</a>{" "}
                <span className="state" data-state={task.state}>
                  {taskStateTitle(locale, task.state)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </article>
  );
}

export function InitiativePage(props: {
  api: Api;
  team: string;
  id: string;
  locale: Locale;
  t: Translate;
  navigate?: (url: string) => void;
}) {
  const { api, team, id, locale, t } = props;
  const navigate = props.navigate ?? goTo;
  const [view, setView] = useState<InitiativeView | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const reload = useCallback(async () => {
    try {
      setView(await api.initiative(team, id));
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    }
  }, [api, team, id, t]);
  useEffect(() => {
    void reload();
  }, [reload]);
  // Its tasks move, and its brief may be signed, while the page is open.
  useRefetchOnFocus(api, reload);
  const draft = (brief: string) => {
    setBusy(true);
    setMessage(null);
    api.draft(team, "initiative.updated", { initiative: id, changes: {} }, brief).then(
      (made) => navigate(signPath(made.short ?? "", initiativePath(team, id))),
      (error: unknown) => {
        setMessage({ text: describe(error, t), kind: "error" });
        setBusy(false);
        void reload();
      },
    );
  };
  return (
    <>
      <Message message={message} />
      {view === null && message === null && <p>{t("loading")}</p>}
      {view !== null && (
        <Initiative
          view={view}
          team={team}
          locale={locale}
          t={t}
          busy={busy}
          draft={draft}
          api={api}
          navigate={navigate}
        />
      )}
    </>
  );
}
