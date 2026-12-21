// "New task" and "New initiative" (W1, decision 0133): tasks enter from the web as
// well as from agents' proposals accepted in the inbox. Each form asks the node
// for a person draft and sends the person to the Sign page, where the passkey
// signs it (CLAUDE.md, invariant 4); the page never builds an event body.
//
// A new task is one `task.created` with no proposal: title, initiative, the
// decisions it implements (those in the initiative's scope, as core lists them)
// and a brief the node seals into the draft's content. A new initiative is one
// `initiative.created`; its brief, when given, is an `initiative.updated` the
// node drafts on that unsigned draft, and the two are signed in one batch. The
// node offers each form only where core says the person may create (`actions`).
// The Create page (P15.25) shows one of them unfolded (`bare`); an initiative's
// page and Get started keep them folded under their titles.

import { type FormEvent, type ReactNode, useState } from "react";

import type { Api, DecisionRef } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import { type Locale, type Translate, fieldLabel } from "./i18n";
import { signPath } from "./routes";
import { Button } from "./ui";

export type CreateApi = Pick<Api, "draft">;

// An initiative a new task may go into, with the decisions such a task may implement.
export interface Creatable {
  id: string;
  title: string;
  decisions: DecisionRef[];
}

// What the web sends for repositories typed one per line (or separated by commas).
export function reposFrom(text: string): string[] {
  return text
    .split(/[\s,]+/)
    .map((repo) => repo.trim())
    .filter((repo) => repo !== "");
}

// A priority as `agatha initiative create` reads it: a number when it is digits only.
export function priorityFrom(text: string): number | string {
  const trimmed = text.trim();
  return /^\d+$/.test(trimmed) ? Number(trimmed) : trimmed;
}

// A form folded under its title, or the form alone on the Create page.
function Fold(props: { testId: string; summary: string; bare?: boolean; children: ReactNode }) {
  if (props.bare === true) {
    return (
      <div className="edit" data-testid={props.testId}>
        {props.children}
      </div>
    );
  }
  return (
    <details className="edit" data-testid={props.testId}>
      <summary>{props.summary}</summary>
      {props.children}
    </details>
  );
}

export function NewTask(props: {
  team: string;
  initiatives: Creatable[];
  back: string;
  api: CreateApi;
  navigate: (url: string) => void;
  locale: Locale;
  t: Translate;
  bare?: boolean;
}) {
  const { team, initiatives, back, api, navigate, locale, t } = props;
  const [initiative, setInitiative] = useState(initiatives[0]?.id ?? "");
  const [title, setTitle] = useState("");
  const [chosen, setChosen] = useState<string[]>([]);
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const target = initiatives.find((i) => i.id === initiative) ?? initiatives[0];
  const decisions = target?.decisions ?? [];
  const toggle = (id: string, on: boolean) =>
    setChosen((was) => (on ? [...was.filter((d) => d !== id), id] : was.filter((d) => d !== id)));
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (target === undefined) {
      return;
    }
    const data: Record<string, unknown> = { initiative: target.id, title: title.trim() };
    const implementsNow = chosen.filter((d) => decisions.some((known) => known.id === d)).sort();
    if (implementsNow.length > 0) {
      data.implements = implementsNow;
    }
    setBusy(true);
    setMessage(null);
    api.draft(team, "task.created", data, brief.trim() === "" ? undefined : brief).then(
      (made) => navigate(signPath(made.short ?? "", back)),
      (error: unknown) => {
        setMessage({ text: describe(error, t), kind: "error" });
        setBusy(false);
      },
    );
  };
  return (
    <Fold testId="new-task" summary={t("create.newTask")} bare={props.bare}>
      <form onSubmit={submit}>
        <p className="muted">{t("task.editNote")}</p>
        <Message message={message} />
        <label>
          {fieldLabel(locale, "title")}
          <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        {initiatives.length > 1 && (
          <label>
            {fieldLabel(locale, "initiative")}
            <select value={target?.id ?? ""} onChange={(e) => setInitiative(e.target.value)}>
              {initiatives.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.title}
                </option>
              ))}
            </select>
          </label>
        )}
        <fieldset>
          <legend>{t("task.editImplements")}</legend>
          {decisions.length === 0 && <p className="muted">{t("task.noDecisions")}</p>}
          {decisions.map((d) => (
            <label key={d.id} className="check">
              <input type="checkbox" checked={chosen.includes(d.id)} onChange={(e) => toggle(d.id, e.target.checked)} />{" "}
              {d.subject}
            </label>
          ))}
        </fieldset>
        <label>
          {t("brief.markdown")}
          <textarea rows={10} value={brief} onChange={(e) => setBrief(e.target.value)} />
        </label>
        <Button type="submit" variant="primary" disabled={busy || title.trim() === "" || target === undefined}>
          {t("create.saveTask")}
        </Button>
      </form>
    </Fold>
  );
}

export function NewInitiative(props: {
  team: string;
  back: string;
  api: CreateApi;
  navigate: (url: string) => void;
  locale: Locale;
  t: Translate;
  bare?: boolean;
}) {
  const { team, back, api, navigate, locale, t } = props;
  const [title, setTitle] = useState("");
  const [repos, setRepos] = useState("");
  const [priority, setPriority] = useState("1");
  const [brief, setBrief] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const data = { title: title.trim(), repos: reposFrom(repos), priority: priorityFrom(priority) };
    setBusy(true);
    setMessage(null);
    const make = async () => {
      const made = await api.draft(team, "initiative.created", data);
      if (brief.trim() !== "") {
        try {
          await api.draft(team, "initiative.updated", { initiative: made.id ?? "", changes: {} }, brief);
        } catch (error) {
          // The initiative's draft waits on the Sign page all the same.
          throw new BriefNotDrafted(made.short ?? "", error);
        }
      }
      return made;
    };
    make().then(
      (made) => navigate(signPath(made.short ?? "", back)),
      (error: unknown) => {
        const text =
          error instanceof BriefNotDrafted
            ? t("create.briefNotDrafted", { short: error.short, error: describe(error.cause, t) })
            : describe(error, t);
        setMessage({ text, kind: "error" });
        setBusy(false);
      },
    );
  };
  return (
    <Fold testId="new-initiative" summary={t("create.newInitiative")} bare={props.bare}>
      <form onSubmit={submit}>
        <p className="muted">{t("task.editNote")}</p>
        <Message message={message} />
        <label>
          {fieldLabel(locale, "title")}
          <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <label>
          {t("create.repos")}
          <textarea rows={3} value={repos} onChange={(e) => setRepos(e.target.value)} />
        </label>
        <label>
          {fieldLabel(locale, "priority")}
          <input type="text" value={priority} onChange={(e) => setPriority(e.target.value)} />
        </label>
        <label>
          {t("create.initiativeBrief")}
          <textarea rows={8} value={brief} onChange={(e) => setBrief(e.target.value)} />
        </label>
        <Button
          type="submit"
          variant="primary"
          disabled={busy || title.trim() === "" || priority.trim() === ""}
        >
          {t("create.saveInitiative")}
        </Button>
      </form>
    </Fold>
  );
}

class BriefNotDrafted extends Error {
  constructor(
    readonly short: string,
    override readonly cause: unknown,
  ) {
    super(`brief of ${short} not drafted`);
  }
}
