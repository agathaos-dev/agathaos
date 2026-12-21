// The Progress page (decision record 0194): the initiatives of one project by
// completion, highest first, each with when it started and when it closed or is
// expected to close, and the indicators of the whole project (velocity, work in
// progress, blocked and stale tasks, lead and cycle time, tasks done per week).
// An initiative opens onto its burn-up, its indicators and its tasks, each with
// its state and the event that moved it there, linked to the Task view.
// A link opens one initiative's drill-down with `?initiative=<id>`.
// Every number is core's (`agatha_core.progress`, served at
// `/api/t/{team}/progress`): this page formats and draws, it computes nothing,
// and it has no control that writes. Days start at the viewer's UTC offset,
// which the page sends. Observers on a hosted server read it like any member.

import { useCallback, useState } from "react";

import type { Api, ProgressIndicators, ProgressInitiative, ProgressTask, ProgressView, ProgressWeek } from "./api";
import { Message } from "./feedback";
import { type Locale, type Translate, taskStateTitle } from "./i18n";
import { browserOffset } from "./prefetch";
import { WorkHead, useProjectView } from "./project";
import type { Refreshable } from "./refresh";
import { PROGRESS_PATH, initiativePath, taskPath } from "./routes";
import { EmptyState, NoTeam } from "./ui";

const DAY_MS = 86_400_000;

export type ProgressApi = Pick<Api, "info" | "members" | "progress"> & Refreshable;

function formatDate(ms: number, locale: Locale): string {
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(ms));
}

// A day of the view is counted at the offset the page asked for: its date is the
// UTC date of its first instant shifted by that offset, which is the day itself.
function formatDay(day: number, locale: Locale): string {
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone: "UTC" }).format(new Date(day * DAY_MS));
}

function formatNumber(value: number, locale: Locale): string {
  return new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(value);
}

function Meter(props: { percent: number | null; label: string }) {
  const value = props.percent ?? 0;
  return (
    <div
      className="progress-meter"
      role="progressbar"
      aria-label={props.label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={value}
      data-testid="meter"
    >
      <svg viewBox="0 0 100 1" preserveAspectRatio="none" aria-hidden="true">
        <rect width={value} height={1} />
      </svg>
    </div>
  );
}

function days(value: number | null, locale: Locale, t: Translate): string {
  return value === null ? t("progress.none") : t("progress.days", { value: formatNumber(value, locale) });
}

function Stats(props: { shown: ProgressIndicators; view: ProgressView; locale: Locale; t: Translate }) {
  const { shown, view, locale, t } = props;
  const rows: { key: string; label: string; value: string; hint?: string }[] = [
    {
      key: "velocity",
      label: t("progress.velocity"),
      value: t("progress.perWeek", { value: formatNumber(shown.velocity, locale) }),
      hint: t("progress.velocityHint", { weeks: view.velocity_weeks }),
    },
    { key: "wip", label: t("progress.wip"), value: String(shown.wip), hint: t("progress.wipHint") },
    { key: "blocked", label: t("progress.blocked"), value: String(shown.blocked) },
    { key: "stale", label: t("progress.stale"), value: String(shown.stale), hint: t("progress.staleHint", { days: view.stale_days }) },
    { key: "lead", label: t("progress.leadTime"), value: days(shown.lead_time_days, locale, t), hint: t("progress.leadHint") },
    { key: "cycle", label: t("progress.cycleTime"), value: days(shown.cycle_time_days, locale, t), hint: t("progress.cycleHint") },
  ];
  return (
    <dl className="progress-stats">
      {rows.map((row) => (
        <div key={row.key} data-testid={`stat-${row.key}`} title={row.hint}>
          <dt>{row.label}</dt>
          <dd>{row.value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Throughput(props: { weeks: ProgressWeek[]; locale: Locale; t: Translate }) {
  const { weeks, locale, t } = props;
  const most = Math.max(1, ...weeks.map((w) => w.done));
  const width = 24;
  const height = 64;
  const top = 14; // room for the count above the tallest bar
  const first = weeks[0];
  const last = weeks[weeks.length - 1];
  const text = weeks.map((w) => t("progress.week", { date: formatDay(w.first_day, locale), count: w.done }));
  return (
    <figure className="progress-chart">
      <figcaption>{t("progress.throughput")}</figcaption>
      <svg viewBox={`0 0 ${weeks.length * width} ${top + height + 1}`} role="img" aria-label={text.join("; ")} data-testid="throughput">
        <line className="grid" x1={0} x2={weeks.length * width} y1={top + height / 2} y2={top + height / 2} />
        <line className="axis" x1={0} x2={weeks.length * width} y1={top + height + 0.5} y2={top + height + 0.5} />
        {weeks.map((w, n) => {
          const bar = Math.round((w.done / most) * height);
          // The latest week carries the accent; the weeks before it are context.
          const latest = n === weeks.length - 1;
          return (
            <g key={w.first_day}>
              <title>{text[n]}</title>
              <rect className="bar" data-current={latest ? "" : undefined} x={n * width + 3} y={top + height - bar} width={width - 6} height={bar} />
              <text x={n * width + width / 2} y={top + height - bar - 4} textAnchor="middle">
                {w.done}
              </text>
            </g>
          );
        })}
      </svg>
      {first !== undefined && last !== undefined && (
        <p className="muted progress-axis" data-testid="throughput-axis">
          <span>{formatDay(first.first_day, locale)}</span>
          <span>{formatDay(last.first_day, locale)}</span>
        </p>
      )}
    </figure>
  );
}

function BurnUp(props: { initiative: ProgressInitiative; locale: Locale; t: Translate }) {
  const { initiative, locale, t } = props;
  const points = initiative.burn;
  const first = points[0];
  const last = points[points.length - 1];
  if (first === undefined || last === undefined) {
    return null;
  }
  const width = 320;
  const height = 120;
  const most = Math.max(1, ...points.map((p) => p.scope));
  const x = (n: number) => (points.length === 1 ? width / 2 : (n / (points.length - 1)) * width);
  const y = (value: number) => height - (value / most) * height;
  const line = (pick: (p: (typeof points)[number]) => number) => points.map((p, n) => `${x(n).toFixed(1)},${y(pick(p)).toFixed(1)}`).join(" ");
  const label = t("progress.burnLabel", { from: formatDay(first.day, locale), to: formatDay(last.day, locale) });
  return (
    <figure className="progress-chart">
      <figcaption>
        {t("progress.burn")}{" "}
        <span className="muted">
          {t("progress.scope")} {last.scope} · {t("progress.doneLine")} {last.done} · {t("progress.left")} {last.scope - last.done}
        </span>
      </figcaption>
      <svg viewBox={`-2 -2 ${width + 4} ${height + 4}`} role="img" aria-label={label} data-testid="burn" preserveAspectRatio="none">
        <polyline className="scope" points={line((p) => p.scope)} />
        <polyline className="done" points={line((p) => p.done)} />
      </svg>
      <p className="muted progress-axis">
        <span>{formatDay(first.day, locale)}</span>
        <span>{formatDay(last.day, locale)}</span>
      </p>
    </figure>
  );
}

// What an event that moved a task did, read with the state it moved the task to:
// a delivery opens a pull request (in review) or merges one (done).
export function movedText(state: string, type: string, t: Translate): string {
  switch (type) {
    case "task.created":
      return t("progress.moved.created");
    case "session.started":
      return t("progress.moved.session");
    case "delivery.observed":
      return t(state === "in_review" ? "progress.moved.prOpened" : "progress.moved.prMerged");
    case "gate.evaluated":
      return t("progress.moved.gate");
    case "dependency.confirmed":
      return t("progress.moved.dependency");
    case "task.cancelled":
      return t("progress.moved.cancelled");
    default:
      return t("progress.moved.other", { type });
  }
}

function Moved(props: { task: ProgressTask; locale: Locale; t: Translate }) {
  const { task, locale, t } = props;
  if (task.moved_by === null) {
    return <>{t("progress.none")}</>;
  }
  const what = movedText(task.state, task.moved_by.type, t);
  return <>{t("progress.when", { what, date: formatDate(task.moved_by.at, locale) })}</>;
}

function Tasks(props: { team: string; initiative: ProgressInitiative; locale: Locale; t: Translate }) {
  const { team, initiative, locale, t } = props;
  const date = (ms: number | null) => (ms === null ? t("progress.none") : formatDate(ms, locale));
  return (
    <div className="progress-table">
      <table data-testid="progress-tasks">
        <caption className="visually-hidden">{t("progress.tasks")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("progress.task")}</th>
            <th scope="col">{t("progress.state")}</th>
            <th scope="col" title={t("progress.weightsHint")}>
              {t("progress.taskProgress")}
            </th>
            <th scope="col">{t("progress.movedBy")}</th>
            <th scope="col">{t("progress.started")}</th>
            <th scope="col">{t("progress.done")}</th>
            <th scope="col">{t("progress.leadTime")}</th>
            <th scope="col">{t("progress.cycleTime")}</th>
          </tr>
        </thead>
        <tbody>
          {initiative.tasks.map((task) => (
            <tr key={task.id} data-testid="progress-task" data-state={task.state}>
              <th scope="row">
                <a href={taskPath(team, task.id)}>{task.title}</a>
                {task.stale && (
                  <>
                    {" "}
                    <span className="tag stale">{t("progress.isStale")}</span>
                  </>
                )}
              </th>
              <td>
                <span className="state" data-state={task.state}>
                  {taskStateTitle(locale, task.state)}
                </span>
              </td>
              <td data-testid="task-percent">
                {task.percent === null
                  ? t("progress.none")
                  : t("progress.taskPercent", { percent: new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(task.percent) })}
              </td>
              <td>
                <Moved task={task} locale={locale} t={t} />
              </td>
              <td>{date(task.started)}</td>
              <td>{date(task.done)}</td>
              <td>{days(task.lead_time_days, locale, t)}</td>
              <td>{days(task.cycle_time_days, locale, t)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Dates(props: { initiative: ProgressInitiative; view: ProgressView; locale: Locale; t: Translate }) {
  const { initiative, view, locale, t } = props;
  return (
    <dl className="progress-dates">
      <div data-testid="started">
        <dt>{t("progress.started")}</dt>
        <dd>{initiative.started === null ? t("progress.notStarted") : formatDate(initiative.started, locale)}</dd>
      </div>
      {initiative.closed !== null ? (
        <div data-testid="closed">
          <dt>{t("progress.closed")}</dt>
          <dd>{formatDate(initiative.closed, locale)}</dd>
        </div>
      ) : (
        initiative.total > initiative.done && (
          <div data-testid="forecast">
            <dt>{t("progress.expected")}</dt>
            <dd>
              {initiative.forecast === null
                ? t("progress.noForecast", { weeks: view.velocity_weeks })
                : formatDate(initiative.forecast, locale)}
            </dd>
          </div>
        )
      )}
      <div>
        <dt>{t("progress.created")}</dt>
        <dd>{formatDate(initiative.created, locale)}</dd>
      </div>
    </dl>
  );
}

function Initiative(props: { team: string; initiative: ProgressInitiative; view: ProgressView; open: boolean; locale: Locale; t: Translate }) {
  const { team, initiative, view, locale, t } = props;
  const cancelled = initiative.by_state.cancelled ?? 0;
  const complete = initiative.percent === null ? t("progress.noTasks") : t("progress.complete", { percent: initiative.percent });
  return (
    <li className="progress-initiative" data-testid="progress-initiative" data-state={initiative.state}>
      <header>
        <a href={initiativePath(team, initiative.id)} title={t("progress.openInitiative")}>
          <strong>{initiative.title}</strong>
        </a>{" "}
        <span className="state" data-state={initiative.state}>
          {taskStateTitle(locale, initiative.state)}
        </span>
        <span className="progress-percent" data-testid="percent">
          {complete}
        </span>
      </header>
      <Meter percent={initiative.percent} label={`${initiative.title}: ${complete}`} />
      <p className="muted">
        {t("progress.doneOf", { done: initiative.done, total: initiative.total })}
        {cancelled > 0 && ` · ${t("progress.cancelledTasks", { count: cancelled })}`}
      </p>
      <Dates initiative={initiative} view={view} locale={locale} t={t} />
      {initiative.tasks.length > 0 && (
        <details data-testid="drill-down" open={props.open}>
          <summary>{t("progress.showTasks")}</summary>
          <Stats shown={initiative} view={view} locale={locale} t={t} />
          <div className="progress-charts">
            <BurnUp initiative={initiative} locale={locale} t={t} />
            <Throughput weeks={initiative.throughput} locale={locale} t={t} />
          </div>
          <Tasks team={team} initiative={initiative} locale={locale} t={t} />
        </details>
      )}
    </li>
  );
}

function Project(props: { team: string; view: ProgressView; opened: string | null; locale: Locale; t: Translate }) {
  const { team, view, locale, t } = props;
  const whole = view.team;
  const complete = whole.percent === null ? t("progress.noTasks") : t("progress.complete", { percent: whole.percent });
  return (
    <section className="team progress" data-team={team}>
      <section className="progress-summary" data-testid="progress-summary">
        <h2>
          {t("progress.project")} <span className="progress-percent">{complete}</span>
        </h2>
        <Meter percent={whole.percent} label={`${t("progress.project")}: ${complete}`} />
        <p className="muted">{t("progress.doneOf", { done: whole.done, total: whole.total })}</p>
        <Stats shown={whole} view={view} locale={locale} t={t} />
        <Throughput weeks={whole.throughput} locale={locale} t={t} />
      </section>
      {view.initiatives.length === 0 ? (
        <EmptyState testId="no-initiatives">{t("progress.empty")}</EmptyState>
      ) : (
        <ol className="progress-initiatives" data-testid="progress-initiatives">
          {view.initiatives.map((initiative) => (
            <Initiative key={initiative.id} team={team} initiative={initiative} view={view} open={initiative.id === props.opened} locale={locale} t={t} />
          ))}
        </ol>
      )}
    </section>
  );
}

export function ProgressPage(props: {
  api: ProgressApi;
  locale: Locale;
  t: Translate;
  search?: string;
  // Minutes east of UTC; the browser's by default.
  utcOffset?: number;
  replace?: (url: string) => void;
}) {
  const { api, locale, t } = props;
  const [offset] = useState(() => props.utcOffset ?? browserOffset());
  const replace = props.replace ?? ((url: string) => window.history.replaceState(null, "", url));
  const read = useCallback((team: string) => api.progress(team, offset), [api, offset]);
  const search = props.search ?? window.location.search;
  const project = useProjectView(api, search, t, read);
  // A link may open one initiative's tasks and indicators: `?initiative=<id>`.
  const [opened] = useState(() => new URLSearchParams(search).get("initiative"));
  const { teams, team } = project;
  const onProject = (next: string) => {
    project.choose(next);
    replace(`${PROGRESS_PATH}?${new URLSearchParams({ project: next }).toString()}`);
  };
  return (
    <>
      <WorkHead title={t("progress.title")} project={project} onProject={onProject} t={t} />
      <p className="intro">{t("progress.intro")}</p>
      <Message message={project.error} />
      {project.view === null && teams?.length !== 0 && project.error === null && <p>{t("loading")}</p>}
      {teams !== null && teams.length === 0 && <NoTeam t={t} />}
      {team !== null && project.view !== null && <Project key={team} team={team} view={project.view} opened={opened} locale={locale} t={t} />}
    </>
  );
}
