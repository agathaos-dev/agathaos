// The Task view (docs/specs/06-web-queues-connectors-report.md): one task with
// its computed state and why it holds, one timeline of sessions, attempts,
// deliveries, evidence and gate evaluations (with their violations) in
// canonical order, its pull requests per repository, the decisions in its
// scope, gate results with the evaluation behind each and the disputes on the
// task and its PRs, and anchors (a file or symbol linked to its History), as the
// node serves them from core's projection (node/src/agatha_node/tasks.py).
// Next to them (decision 0121), what an agent reads to continue the task: its
// brief with who wrote it, the decisions it implements (choice, rule in force or
// not, implementation, rationale, where a supersession chain ends), the open
// questions about it and its dependencies both ways.
// The page computes no state, and no control moves it by hand (spec 06, Board):
// the actions are an update (title, decisions, brief) and a cancellation, events
// the person signs on the Sign page with the passkey (CLAUDE.md, invariant 4),
// offered when core says they may. Session summaries, the brief and rationale
// appear only when the node decrypted them for this person.

import { type FormEvent, useCallback, useEffect, useState } from "react";

import { AnchorList } from "./anchors";
import type { Api, ImplementedDecision, TaskDependency, TaskSession, TaskView, TimelineEntry } from "./api";
import { Authored } from "./brief";
import { type Feedback, Message, describe } from "./feedback";
import { Dispute, Evaluation, Violations, resultText } from "./gates";
import {
  type Locale,
  type MessageKey,
  type Translate,
  fieldLabel,
  prStateTitle,
  stateTitle,
  taskStateTitle,
} from "./i18n";
import { type Names, actorCode, actorName, invalidText, keyName, useNames } from "./names";
import { navigate as goTo } from "./nav";
import { alternativeTitle, formatTime, ruleText, scopeName, shortId } from "./present";
import { useRefetchOnFocus } from "./refresh";
import { type WorkView, decisionPath, initiativePath, signPath, taskPath, workFrom } from "./routes";
import { basisText, deliveryCommits, entryText, entryTitle, implementationTitle, prsByRepo, taskName } from "./tasks";
import { Button, TechnicalDetails, type TechnicalRow } from "./ui";

// Draft an action; `brief` is the new brief the node seals into it.
type Act = (type: string, data: Record<string, unknown>, brief?: string) => void;

// The back link names the Work view the task was opened from (P15.19).
const WORK_LABELS: Record<WorkView, MessageKey> = { board: "work.board", queue: "work.next", initiatives: "work.initiatives" };

function Actions(props: { view: TaskView; back: string; t: Translate; busy: boolean; act: Act }) {
  const { view, back, t, busy, act } = props;
  const [waiting] = view.drafts;
  if (waiting !== undefined) {
    return (
      <p className="note">
        {t("inbox.waiting", { short: waiting.short })} <a href={signPath(waiting.short, back)}>{t("inbox.signWaiting")}</a>
      </p>
    );
  }
  if (view.actions.includes("task.cancelled")) {
    const cancel = () => {
      if (window.confirm(t("task.confirmCancel", { title: view.task.title }))) {
        act("task.cancelled", { task: view.id });
      }
    };
    return (
      <Button disabled={busy} onClick={cancel}>
        {t("task.cancel")}
      </Button>
    );
  }
  const finished = ["done", "deployed", "cancelled"].includes(view.task.state);
  return finished ? null : <p className="note">{t("task.cannotCancel")}</p>;
}

function Summary(props: { session: TaskSession | undefined; t: Translate }) {
  const summary = props.session?.summary;
  const { t } = props;
  if (summary === undefined) {
    return null;
  }
  if (summary.state === "available") {
    return (
      <div className="summary" data-testid="summary">
        <p className="muted">{t("task.summary")}</p>
        <p>{summary.text}</p>
      </div>
    );
  }
  return (
    <p className="muted" data-testid="summary">
      {summary.state === "suppressed"
        ? t("task.summarySuppressed")
        : t("task.summaryUnavailable", { reason: summary.reason })}
    </p>
  );
}

// The ids behind an entry: the event, its actor as recorded, the gate, commits,
// dependency or proposal it names, and why core found it invalid.
function entryRows(entry: TimelineEntry, t: Translate): TechnicalRow[] {
  const data = entry.data;
  const rows: TechnicalRow[] = [
    { label: t("technical.event"), value: entry.id },
    { label: t("technical.actor"), value: actorCode(entry.actor) },
  ];
  if (entry.type === "gate.evaluated" && typeof data.gate === "string") {
    rows.push({ label: t("technical.gate"), value: data.gate });
  }
  if (entry.type === "delivery.observed") {
    rows.push(...deliveryCommits(data, t));
  }
  if (typeof data.dependency === "string") {
    rows.push({ label: t("technical.dependency"), value: data.dependency });
  }
  if (typeof data.proposal === "string") {
    rows.push({ label: t("technical.proposal"), value: data.proposal });
  }
  if (entry.invalid !== undefined) {
    rows.push({ label: t("technical.reason"), value: entry.invalid });
  }
  return rows;
}

function Entry(props: { entry: TimelineEntry; view: TaskView; team: string; names: Names; locale: Locale; t: Translate }) {
  const { entry, view, team, names, locale, t } = props;
  const line = entryText(entry, view, locale, t);
  const ended = entry.type === "session.ended" ? view.sessions[String(entry.data.session)] : undefined;
  return (
    <li
      id={`event-${shortId(entry.id)}`}
      className={entry.invalid === undefined ? undefined : "invalid"}
      data-testid="entry"
      data-type={entry.type}
    >
      <p className="step-head">
        <strong>{t("names.did", { what: entryTitle(entry, locale), who: actorName(entry.actor, names, t) })}</strong>
      </p>
      <p className="muted">
        <time>{formatTime(entry.ms, locale)}</time>
      </p>
      {line !== null && <p>{line}</p>}
      {entry.type === "gate.evaluated" && Array.isArray(entry.data.violations) && (
        <Violations violations={entry.data.violations} team={team} t={t} />
      )}
      <Summary session={ended} t={t} />
      {entry.invalid !== undefined && <p className="note">{invalidText(entry.invalid, t)}</p>}
      <TechnicalDetails rows={entryRows(entry, t)} t={t} />
    </li>
  );
}

function Basis(props: { view: TaskView; team: string; names: Names; locale: Locale; t: Translate }) {
  const { view, team, names, locale, t } = props;
  return (
    <ul data-testid="basis">
      {view.basis.map((entry, i) => (
        <li key={i}>
          <span>{basisText(entry, view, locale, t, names)}</span>
          {entry.code === "blocked_by" && (
            <>
              {" "}
              <a href={taskPath(team, entry.task)}>{t("task.open", { title: taskName(view, entry.task, t) })}</a>
            </>
          )}
        </li>
      ))}
    </ul>
  );
}

function PullRequests(props: { view: TaskView; locale: Locale; t: Translate }) {
  const { view, locale, t } = props;
  const groups = prsByRepo(view.task.prs);
  if (groups.length === 0) {
    return <p className="muted">{t("task.noPrs")}</p>;
  }
  return (
    <>
      {groups.map((group) => (
        <div key={group.repo} data-testid="repo">
          <h3>{group.repo}</h3>
          <ul>
            {group.prs.map((pr) => (
              <li key={pr.number} data-testid="pr">
                {`#${pr.number} · ${prStateTitle(locale, pr.state)}`}
              </li>
            ))}
          </ul>
        </div>
      ))}
      <TechnicalDetails
        rows={view.task.prs.map((pr) =>
          pr.merge_commit === undefined
            ? null
            : { label: t("technical.mergeCommit", { pr: `${pr.repo}#${pr.number}` }), value: pr.merge_commit },
        )}
        t={t}
      />
    </>
  );
}

function Refs(props: { view: TaskView; team: string; names: Names; locale: Locale; t: Translate }) {
  const { view, team, names, locale, t } = props;
  const evidence = Object.entries(view.evidence);
  const gates = Object.entries(view.gate_results);
  // Task targets by title: this task and the tasks it names.
  const titles = Object.fromEntries([[view.id, view.task.title], ...Object.entries(view.tasks).map(([id, task]) => [id, task.title])]);
  const empty = evidence.length === 0 && gates.length === 0 && view.anchors.length === 0;
  return (
    <section className="task-section refs" data-testid="refs">
      <h2>{t("task.refs")}</h2>
      {empty && <p className="muted">{t("task.refsEmpty")}</p>}
      {evidence.length > 0 && <h3>{t("inbox.evidence")}</h3>}
      {evidence.length > 0 && (
        <ul data-testid="evidence">
          {evidence.map(([evidenceId, e]) => (
            <li key={evidenceId}>
              <span>{`${e.kind}: ${e.result}`}</span>
              {e.task !== view.id && (
                <>
                  {" · "}
                  <span className="muted">{t("task.viaPr")}</span>
                </>
              )}
              <p className="muted">
                <span>{actorName(e.actor, names, t)}</span> · <time>{formatTime(e.ms, locale)}</time>
              </p>
            </li>
          ))}
        </ul>
      )}
      {evidence.length > 0 && (
        <TechnicalDetails
          rows={evidence.map(([evidenceId, e]) => ({ label: t("technical.evidence", { kind: e.kind }), value: evidenceId }))}
          t={t}
        />
      )}
      {gates.length > 0 && <h3>{t("task.gates")}</h3>}
      {gates.length > 0 && (
        <ul className="gates">
          {gates.map(([gateId, results]) => {
            const gate = view.gates[gateId];
            const name = gate === undefined ? t("names.aGate") : t("names.gate", { point: gate.point });
            const evaluators = gate?.evaluators ?? [];
            const disputes = view.disputes.filter((d) => d.gate === gateId);
            return (
              <li key={gateId} data-testid="gate" data-gate={shortId(gateId)}>
                <span>{gate?.strict ? `${name} · ${t("decision.strict")}` : name}</span>
                <p className="muted" data-testid="evaluators">
                  {evaluators.length === 0
                    ? t("gate.noEvaluators")
                    : t("gate.evaluators", { keys: evaluators.map((k) => keyName(k, view.keys, names, t)).join(", ") })}
                </p>
                <TechnicalDetails
                  rows={[
                    { label: t("technical.gate"), value: gateId },
                    { label: t("technical.evaluators"), value: evaluators.join(", ") },
                  ]}
                  t={t}
                />
                <ul>
                  {Object.entries(results).map(([target, r]) => {
                    const evaluation = view.evaluations[r.evaluation];
                    return (
                      <li key={target} data-testid="gate-result">
                        <p>
                          {target.startsWith("pr:") ? (
                            target.slice(3)
                          ) : (
                            <a href={taskPath(team, target)}>{taskName(view, target, t)}</a>
                          )}
                          {`: ${resultText(r.result, t)}`}
                        </p>
                        {evaluation !== undefined && (
                          <ol className="steps">
                            <Evaluation
                              evaluation={evaluation}
                              team={team}
                              keys={view.keys}
                              names={names}
                              titles={titles}
                              locale={locale}
                              t={t}
                            />
                          </ol>
                        )}
                      </li>
                    );
                  })}
                </ul>
                {disputes.length > 0 && <h4>{t("gate.disputes")}</h4>}
                {disputes.map((d) => (
                  <Dispute
                    key={d.events.map((e) => e.id).join(",")}
                    dispute={d}
                    evaluators={evaluators}
                    team={team}
                    keys={view.keys}
                    names={names}
                    titles={titles}
                    locale={locale}
                    t={t}
                  />
                ))}
              </li>
            );
          })}
        </ul>
      )}
      {view.anchors.length > 0 && <h3>{t("inbox.anchors")}</h3>}
      {view.anchors.length > 0 && <AnchorList team={team} anchors={view.anchors} t={t} />}
    </section>
  );
}

// The decisions a person may name in `implements`: those it implements now and
// those in its scope, by subject.
function candidates(view: TaskView): { id: string; subject: string }[] {
  const found = new Map<string, string>();
  for (const d of view.implements) {
    found.set(d.id, d.subject);
  }
  for (const d of view.decisions) {
    if (!found.has(d.id)) {
      found.set(d.id, d.subject);
    }
  }
  return [...found].map(([id, subject]) => ({ id, subject }));
}

// Title, decisions and brief, drafted as one `task.updated` with what changed.
function EditTask(props: { view: TaskView; locale: Locale; t: Translate; busy: boolean; act: Act }) {
  const { view, locale, t, busy, act } = props;
  const current = view.implements.map((d) => d.id);
  const before = view.brief.state === "available" ? view.brief.text : "";
  const [title, setTitle] = useState(view.task.title);
  const [chosen, setChosen] = useState<string[]>(current);
  const [brief, setBrief] = useState(before);
  const changes: Record<string, unknown> = {};
  if (title.trim() !== "" && title.trim() !== view.task.title) {
    changes.title = title.trim();
  }
  const implementsNow = [...chosen].sort();
  if (implementsNow.join(" ") !== [...current].sort().join(" ")) {
    changes.implements = implementsNow;
  }
  const newBrief = brief.trim() !== "" && brief !== before ? brief : undefined;
  const changed = Object.keys(changes).length > 0 || newBrief !== undefined;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    act("task.updated", { task: view.id, changes }, newBrief);
  };
  const toggle = (id: string, on: boolean) =>
    setChosen((was) => (on ? [...was.filter((d) => d !== id), id] : was.filter((d) => d !== id)));
  return (
    <details className="edit" data-testid="edit-task">
      <summary>{t("task.edit")}</summary>
      <form onSubmit={submit}>
        <p className="muted">{t("task.editNote")}</p>
        <label>
          {fieldLabel(locale, "title")}
          <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
        <fieldset>
          <legend>{t("task.editImplements")}</legend>
          {candidates(view).length === 0 && <p className="muted">{t("task.noDecisions")}</p>}
          {candidates(view).map((d) => (
            <label key={d.id} className="check">
              <input type="checkbox" checked={chosen.includes(d.id)} onChange={(e) => toggle(d.id, e.target.checked)} />{" "}
              {d.subject}
            </label>
          ))}
        </fieldset>
        <label>
          {t("brief.markdown")}
          <textarea rows={12} value={brief} onChange={(e) => setBrief(e.target.value)} />
        </label>
        <Button type="submit" variant="primary" disabled={busy || !changed}>
          {t("task.saveDraft")}
        </Button>
      </form>
    </details>
  );
}

function Brief(props: { view: TaskView; names: Names; locale: Locale; t: Translate; busy: boolean; act: Act }) {
  const { view, names, locale, t } = props;
  const mayEdit = view.actions.includes("task.updated");
  return (
    <section className="task-section" data-testid="brief-section">
      <h2>{t("brief.title")}</h2>
      <Authored text={view.brief} none={t("brief.none")} testId="brief" locale={locale} t={t} names={names} />
      {mayEdit && view.drafts.length === 0 && (
        <EditTask
          // A new brief, title or decision list read from the node starts the form again.
          key={`${view.brief.state === "available" ? (view.brief.event ?? "") : ""}|${view.task.title}|${view.implements.map((d) => d.id).join(",")}`}
          view={view}
          locale={locale}
          t={t}
          busy={props.busy}
          act={props.act}
        />
      )}
      {!mayEdit && <p className="note">{t("task.cannotEdit")}</p>}
    </section>
  );
}

function Implemented(props: { decision: ImplementedDecision; team: string; names: Names; locale: Locale; t: Translate }) {
  const { decision: d, team, names, locale, t } = props;
  const chosen = d.choice === undefined ? null : alternativeTitle(d.choice, d.alternatives);
  const state = stateTitle(locale, d.state);
  return (
    <li data-testid="implemented" data-state={d.state} data-implementation={d.implementation}>
      <p>
        <a href={decisionPath(team, d.id)}>{d.subject}</a>{" "}
        <span className="muted">{chosen === null ? state : `${state} · ${chosen}`}</span>
        {d.implementation !== undefined && (
          <>
            {" "}
            <span className="tag" data-testid="implementation" data-state={d.implementation}>
              {implementationTitle(d.implementation, t)}
            </span>
          </>
        )}
      </p>
      {d.rule !== undefined && (
        <p className="muted" data-testid="rule">
          {t(d.in_force ? "task.ruleInForce" : "task.ruleNotInForce")}
        </p>
      )}
      {d.chain_end !== undefined && <ChainEnd end={d.chain_end} team={team} locale={locale} t={t} />}
      <TechnicalDetails
        rows={[
          { label: t("technical.decision"), value: d.id },
          d.rule === undefined ? null : { label: t("technical.rule"), value: ruleText(d.rule) },
        ]}
        t={t}
      />
      {d.rationale.state !== "none" && (
        <details className="rationale">
          <summary>{t("rationale.title")}</summary>
          <Authored text={d.rationale} none={t("rationale.none")} testId="rationale" locale={locale} t={t} names={names} />
        </details>
      )}
    </li>
  );
}

// "Superseded: the chain ends at <link> (signed).", the link where the sentence puts it.
function ChainEnd(props: { end: { id: string; state: string; subject: string }; team: string; locale: Locale; t: Translate }) {
  const { end, team, locale, t } = props;
  const [before, after] = t("task.chainEnd", { state: stateTitle(locale, end.state).toLowerCase() }).split("{subject}");
  return (
    <p className="note" data-testid="chain-end">
      {before}
      <a href={decisionPath(team, end.id)}>{end.subject}</a>
      {after}
    </p>
  );
}

function Dependencies(props: { list: TaskDependency[]; team: string; locale: Locale; t: Translate; testId: string }) {
  const { list, team, locale, t, testId } = props;
  return (
    <ul data-testid={testId}>
      {list.map((d) => (
        <li key={d.dependency}>
          <a href={taskPath(team, d.task)}>{d.title ?? t("names.aTask")}</a>{" "}
          <span className="muted">
            {`${taskStateTitle(locale, d.task_state)} · ${t("task.dependencyState", { state: d.state })}`}
          </span>
        </li>
      ))}
    </ul>
  );
}

// The future of the work: what it implements, the other decisions in its scope,
// what is still open, what it waits for. Each decision is listed once, and a
// group with nothing in it is left out.
function Plan(props: { view: TaskView; team: string; names: Names; locale: Locale; t: Translate }) {
  const { view, team, names, locale, t } = props;
  const implemented = new Set(view.implements.map((d) => d.id));
  const others = view.decisions.filter((d) => !implemented.has(d.id));
  const empty =
    view.implements.length + others.length + view.open_questions.length + view.depends_on.length + view.blocks.length === 0;
  return (
    <section className="task-section refs" data-testid="plan">
      <h2>{t("task.plan")}</h2>
      {empty && <p className="muted">{t("task.planEmpty")}</p>}
      {view.implements.length > 0 && (
        <>
          <h3>{t("task.implements")}</h3>
          <ul className="implements" data-testid="implements">
            {view.implements.map((d) => (
              <Implemented key={d.id} decision={d} team={team} names={names} locale={locale} t={t} />
            ))}
          </ul>
        </>
      )}
      {others.length > 0 && (
        <>
          <h3>{t(view.implements.length > 0 ? "task.otherDecisions" : "task.decisions")}</h3>
          <ul data-testid="decisions">
            {others.map((d) => {
              const chosen = d.choice === undefined ? null : alternativeTitle(d.choice, d.alternatives);
              const state = stateTitle(locale, d.state);
              return (
                <li key={d.id}>
                  <a href={decisionPath(team, d.id)}>{d.subject}</a>{" "}
                  <span className="muted">{chosen === null ? state : `${state} · ${chosen}`}</span>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {view.open_questions.length > 0 && (
        <>
          <h3>{t("task.openQuestions")}</h3>
          <ul data-testid="questions">
            {view.open_questions.map((q) => (
              <li key={q.id}>
                <a href={decisionPath(team, q.id)}>{q.subject}</a>{" "}
                <span className="muted">
                  {`${stateTitle(locale, q.state)} · ${q.why.map((w) => t(`task.why.${w}` as MessageKey)).join(", ")}`}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      {view.depends_on.length > 0 && (
        <>
          <h3>{t("task.dependsOn")}</h3>
          <Dependencies list={view.depends_on} team={team} locale={locale} t={t} testId="depends-on" />
        </>
      )}
      {view.blocks.length > 0 && (
        <>
          <h3>{t("task.blocks")}</h3>
          <Dependencies list={view.blocks} team={team} locale={locale} t={t} testId="blocks" />
        </>
      )}
    </section>
  );
}

// Under the title, what a reader looks for first: the state, the initiative,
// the latest pull request, what it waits for and who worked on it last (the
// person of its latest session; the Board's owner also reads the queues, which
// this view does not carry).
function SummaryStrip(props: { view: TaskView; team: string; names: Names; locale: Locale; t: Translate }) {
  const { view, team, names, locale, t } = props;
  const pr = view.task.prs.at(-1);
  const blockers = view.task.blocked_by ?? [];
  const latest = view.task.sessions.at(-1);
  const actor = latest === undefined ? undefined : view.sessions[latest]?.actor;
  return (
    <dl className="task-summary" aria-label={t("task.summaryStrip")} data-testid="summary-strip">
      <div>
        <dt>{t("task.state")}</dt>
        <dd>
          <span className="state" data-testid="state" data-state={view.task.state}>
            {taskStateTitle(locale, view.task.state)}
          </span>
        </dd>
      </div>
      <div>
        <dt>{fieldLabel(locale, "initiative")}</dt>
        <dd>
          <a href={initiativePath(team, view.task.initiative)}>
            {scopeName(view.task.initiative, view.initiative_title, t("scope.team"), t("names.anInitiative"))}
          </a>
        </dd>
      </div>
      <div>
        <dt>{t("task.latestPr")}</dt>
        <dd data-testid="latest-pr">{pr === undefined ? t("task.none") : `${pr.repo}#${pr.number} · ${prStateTitle(locale, pr.state)}`}</dd>
      </div>
      <div>
        <dt>{t("task.blockedBy")}</dt>
        <dd data-testid="blocked-by">
          {blockers.length === 0
            ? t("task.none")
            : blockers.map((blocker, i) => (
                <span key={blocker}>
                  {i > 0 && ", "}
                  <a href={taskPath(team, blocker)}>{taskName(view, blocker, t)}</a>
                </span>
              ))}
        </dd>
      </div>
      {actor !== undefined && (
        <div>
          <dt>{t("task.lastSession")}</dt>
          <dd>{actorName(actor, names, t)}</dd>
        </div>
      )}
    </dl>
  );
}

function Task(props: { view: TaskView; team: string; names: Names; locale: Locale; t: Translate; busy: boolean; act: Act }) {
  const { view, team, names, locale, t } = props;
  const from = workFrom(window.location.search);
  return (
    <article className="task-page" data-state={view.task.state}>
      {from !== null && (
        <p className="back">
          <a href={from.path} data-testid="back">
            <span aria-hidden="true">← </span>
            {t(WORK_LABELS[from.view])}
          </a>
        </p>
      )}
      <h1>{view.task.title}</h1>
      <SummaryStrip view={view} team={team} names={names} locale={locale} t={t} />
      <TechnicalDetails
        rows={[
          { label: t("technical.task"), value: view.id },
          { label: t("technical.initiative"), value: view.task.initiative },
        ]}
        t={t}
      />
      <div className="task-panel">
        <section className="task-section" data-testid="why">
          <h2>{t("task.why")}</h2>
          <Basis view={view} team={team} names={names} locale={locale} t={t} />
          <p className="muted">{t("task.noControl")}</p>
          <footer>
            <Actions view={view} back={taskPath(team, view.id)} t={t} busy={props.busy} act={props.act} />
          </footer>
        </section>
        <Brief view={view} names={names} locale={locale} t={t} busy={props.busy} act={props.act} />
        <Plan view={view} team={team} names={names} locale={locale} t={t} />
        <section className="task-section" data-testid="prs">
          <h2>{t("task.prs")}</h2>
          <PullRequests view={view} locale={locale} t={t} />
        </section>
        <section className="task-section" data-testid="timeline">
          <h2>{t("task.timeline")}</h2>
          <ol className="steps">
            {view.timeline.map((entry) => (
              <Entry key={entry.id} entry={entry} view={view} team={team} names={names} locale={locale} t={t} />
            ))}
          </ol>
        </section>
        <Refs view={view} team={team} names={names} locale={locale} t={t} />
      </div>
    </article>
  );
}

export function TaskPage(props: {
  api: Api;
  team: string;
  id: string;
  locale: Locale;
  t: Translate;
  navigate?: (url: string) => void;
}) {
  const { api, team, id, locale, t } = props;
  const navigate = props.navigate ?? goTo;
  const [view, setView] = useState<TaskView | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const names = useNames(api, team);
  const reload = useCallback(async () => {
    try {
      setView(await api.task(team, id));
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    }
  }, [api, team, id, t]);
  useEffect(() => {
    void reload();
  }, [reload]);
  // Sessions, deliveries and gates arrive while the page is open.
  useRefetchOnFocus(api, reload);
  const act: Act = (type, data, brief) => {
    setBusy(true);
    setMessage(null);
    api.draft(team, type, data, brief).then(
      (draft) => navigate(signPath(draft.short ?? "", taskPath(team, id))),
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
      {view !== null && <Task view={view} team={team} names={names} locale={locale} t={t} busy={busy} act={act} />}
    </>
  );
}
