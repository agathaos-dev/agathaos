// The History view (docs/specs/06-web-queues-connectors-report.md): the events
// recorded on a file or a symbol of a repository, at any commit, in the log's
// canonical order, each with its type, actor, time, the anchors that matched
// (a file's linked to its line on GitHub) and links to the tasks and decisions
// it belongs to, as the node serves them from core's projection
// (node/src/agatha_node/history.py). People and agents read by name, each
// event as a sentence; its ids wait in Technical details (P15.22). The Task and Decision views link their
// file and symbol anchors here; a form looks up any other. Read-only: the page
// asks the node through `HistoryApi`, which offers no draft.

import { type FormEvent, useEffect, useState } from "react";

import type { Api, HistoryEvent, HistoryView } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import { anchorHref, anchorLabel } from "./gates";
import type { Locale, Translate } from "./i18n";
import { anchorText } from "./items";
import { type Names, actorCode, actorName, invalidText, useNames } from "./names";
import { formatTime, shortId } from "./present";
import { type HistoryAnchor, decisionPath, historyAnchor, historyPath, historyQuery, taskPath } from "./routes";
import { attemptText, deliveryCommits, deliveryText, entryTitle } from "./tasks";
import { Button, EmptyState, NoTeam, TechnicalDetails } from "./ui";

// What the History may ask the node: reads only (the members view names people).
export type HistoryApi = Pick<Api, "info" | "history" | "members">;

interface Query {
  team: string | null;
  anchor: HistoryAnchor | null;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

// What an event says beyond its title, actor and time: one line, or null.
function eventText(event: HistoryEvent, view: HistoryView, locale: Locale, t: Translate): string | null {
  const data = event.data;
  const name = (task: unknown) => view.tasks[String(task)]?.title ?? t("names.aTask");
  switch (event.type) {
    case "decision.proposed":
      return text(data.subject);
    case "task.created":
    case "task.proposed":
      return text(data.title);
    case "attempt.recorded":
      return attemptText(data, locale);
    case "delivery.observed":
      return deliveryText(data);
    case "evidence.recorded":
      return `${String(data.kind)}: ${String(data.result)}`;
    case "signal.raised":
      return text(data.reason);
    case "dependency.proposed":
      return t("task.dependency", { from: name(data.from), to: name(data.to) });
    default:
      return null;
  }
}

function Event(props: { event: HistoryEvent; view: HistoryView; team: string; names: Names; locale: Locale; t: Translate }) {
  const { event, view, team, names, locale, t } = props;
  const line = eventText(event, view, locale, t);
  return (
    <li
      id={`event-${shortId(event.id)}`}
      className={event.invalid === undefined ? undefined : "invalid"}
      data-testid="event"
      data-type={event.type}
    >
      <p className="step-head">
        <strong>{t("names.did", { what: entryTitle(event, locale), who: actorName(event.actor, names, t) })}</strong>
      </p>
      <p className="muted">
        <time>{formatTime(event.clock.ms, locale)}</time>
      </p>
      {line !== null && <p>{line}</p>}
      <p className="muted" data-testid="matched">
        {t("history.at")}{" "}
        {event.anchors.map((anchor, i) => {
          const href = anchorHref(anchor);
          const label = <code>{anchorLabel(anchor)}</code>;
          return (
            <span key={i}>
              {i > 0 && ", "}
              {href === null ? (
                label
              ) : (
                <a href={href} target="_blank" rel="noopener noreferrer">
                  {label}
                </a>
              )}
            </span>
          );
        })}
      </p>
      {(event.tasks.length > 0 || event.decisions.length > 0) && (
        <p className="belongs" data-testid="belongs">
          {event.tasks.map((task) => (
            <a key={task} href={taskPath(team, task)}>
              {`${t("history.task")}: ${view.tasks[task]?.title ?? t("names.aTask")}`}
            </a>
          ))}
          {event.decisions.map((decision) => (
            <a key={decision} href={decisionPath(team, decision)}>
              {`${t("history.decision")}: ${view.decisions[decision]?.subject ?? t("names.aDecision")}`}
            </a>
          ))}
        </p>
      )}
      {event.invalid !== undefined && <p className="note">{invalidText(event.invalid, t)}</p>}
      <TechnicalDetails
        rows={[
          { label: t("technical.event"), value: event.id },
          { label: t("technical.actor"), value: actorCode(event.actor) },
          ...(event.type === "delivery.observed" ? deliveryCommits(event.data, t) : []),
          ...event.tasks.map((task) => ({ label: t("technical.task"), value: task })),
          ...event.decisions.map((decision) => ({ label: t("technical.decision"), value: decision })),
          event.invalid === undefined ? null : { label: t("technical.reason"), value: event.invalid },
        ]}
        t={t}
      />
    </li>
  );
}

// The file or symbol to look up, and the team when the node is in several.
function Lookup(props: { teams: string[]; query: Query; onLookup: (query: Query) => void; t: Translate }) {
  const { teams, query, onLookup, t } = props;
  const [team, setTeam] = useState(query.team ?? teams[0] ?? "");
  const [kind, setKind] = useState<"file" | "symbol">(query.anchor?.kind ?? "file");
  const [repo, setRepo] = useState(query.anchor?.repo ?? "");
  const [path, setPath] = useState(query.anchor?.kind === "file" ? query.anchor.path : "");
  const [symbol, setSymbol] = useState(query.anchor?.kind === "symbol" ? query.anchor.symbol : "");
  const anchor = historyAnchor({ kind, repo: repo.trim(), path: path.trim(), symbol: symbol.trim() });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (anchor !== null && team !== "") {
      onLookup({ team, anchor });
    }
  };
  return (
    <form className="lookup" data-testid="lookup" onSubmit={submit}>
      {teams.length > 1 && (
        <label>
          {t("history.team")}
          <select value={team} onChange={(e) => setTeam(e.target.value)}>
            {teams.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </label>
      )}
      <label>
        {t("history.kind")}
        <select value={kind} onChange={(e) => setKind(e.target.value === "symbol" ? "symbol" : "file")}>
          <option value="file">{t("history.file")}</option>
          <option value="symbol">{t("history.symbol")}</option>
        </select>
      </label>
      <label>
        {t("history.repo")}
        <input type="text" value={repo} placeholder="github.com/acme/api" onChange={(e) => setRepo(e.target.value)} />
      </label>
      {kind === "file" ? (
        <label>
          {t("history.path")}
          <input type="text" value={path} placeholder="src/pay.py" onChange={(e) => setPath(e.target.value)} />
        </label>
      ) : (
        <label>
          {t("history.symbolName")}
          <input type="text" value={symbol} onChange={(e) => setSymbol(e.target.value)} />
        </label>
      )}
      <Button type="submit" variant="primary" disabled={anchor === null || team === ""}>
        {t("history.show")}
      </Button>
    </form>
  );
}

export function HistoryPage(props: {
  api: HistoryApi;
  locale: Locale;
  t: Translate;
  search?: string;
  push?: (url: string) => void;
}) {
  const { api, locale, t } = props;
  const push = props.push ?? ((url: string) => window.history.pushState(null, "", url));
  const [query, setQuery] = useState<Query>(() => historyQuery(props.search ?? window.location.search));
  const [teams, setTeams] = useState<string[] | null>(null);
  const [view, setView] = useState<HistoryView | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const team = query.team ?? teams?.[0] ?? null;
  const anchor = query.anchor;
  const names = useNames(api, team);
  useEffect(() => {
    api.info().then(
      (info) => setTeams(info.teams),
      (error: unknown) => setMessage({ text: describe(error, t), kind: "error" }),
    );
  }, [api, t]);
  useEffect(() => {
    // Back and forward between looked-up anchors.
    const onPop = () => setQuery(historyQuery(window.location.search));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);
  useEffect(() => {
    if (team === null || anchor === null) {
      return;
    }
    let current = true;
    setView(null);
    setMessage(null);
    api.history(team, anchor).then(
      (found) => {
        if (current) {
          setView(found);
        }
      },
      (error: unknown) => {
        if (current) {
          setMessage({ text: describe(error, t), kind: "error" });
        }
      },
    );
    return () => {
      current = false;
    };
  }, [api, team, anchor, t]);
  const onLookup = (next: Query) => {
    setQuery(next);
    if (next.team !== null && next.anchor !== null) {
      push(historyPath(next.team, next.anchor));
    }
  };
  return (
    <>
      <h1>{t("history.title")}</h1>
      <p className="intro">{t("history.intro")}</p>
      <Message message={message} />
      {teams === null && message === null && <p>{t("loading")}</p>}
      {teams !== null && teams.length === 0 && <NoTeam t={t} />}
      {teams !== null && teams.length > 0 && (
        <Lookup
          key={team === null || anchor === null ? "" : historyPath(team, anchor)}
          teams={teams}
          query={query}
          onLookup={onLookup}
          t={t}
        />
      )}
      {teams !== null && anchor === null && <p className="muted">{t("history.choose")}</p>}
      {anchor !== null && team !== null && view === null && message === null && <p>{t("loading")}</p>}
      {anchor !== null && team !== null && view !== null && (
        <section className="draft history" data-testid="history">
          <h2>{t("history.of", { anchor: anchorText(anchor) })}</h2>
          {view.events.length === 0 ? (
            <EmptyState testId="no-events" next={t("empty.historyNext")}>
              {t("history.empty")}
            </EmptyState>
          ) : (
            <ol className="steps">
              {view.events.map((event) => (
                <Event key={event.id} event={event} view={view} team={team} names={names} locale={locale} t={t} />
              ))}
            </ol>
          )}
        </section>
      )}
    </>
  );
}
