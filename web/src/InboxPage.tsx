// The inbox, the app's home (docs/specs/06-web-queues-connectors-report.md):
// the open items of the node's person in each team, triaged by what they need
// from the viewer (P15.15, docs/decisions/0165): sign or choose, answer or
// confirm, or only know. Inside a group items keep the order core's projection
// gives them. A card says in one line what is asked and who asked, the
// recommendation and the main action; alternatives, rules, conflict events,
// violations, anchors, evidence and short ids wait under "Details". Acting on an
// item first previews what signing changes and how many events it signs; only
// then the node makes a person draft (node/src/agatha_node/inbox.py) and the
// person goes to the Sign page, where the passkey signs it like any draft
// (CLAUDE.md, invariant 4). Proposed decisions with a recommendation can be put
// in a batch, drafted together and signed on the Sign page with one passkey
// prompt per project (batch.ts). A conflict shows the action that resolves it,
// as core computed it; when none can, it says so instead of offering one. What
// the person may sign on a proposal is core's (`actions`, decision 0116).

import { type KeyboardEvent as ReactKeyboardEvent, useCallback, useEffect, useRef, useState } from "react";

import type { Api, InboxItem, PasskeyRegistration } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import { AlternativeRule, DisputeClosing, Violations } from "./gates";
import { BATCH_MAX } from "./batch";
import { type Locale, type MessageKey, type Translate, conflictTitle, eventTitle, fieldLabel, kindTitle } from "./i18n";
import {
  alternatives,
  anchorText,
  eventRows,
  itemRows,
  itemTasks,
  queueText,
} from "./items";
import {
  ALL,
  type Filter,
  NEEDS,
  NO_FILTER,
  type Need,
  STALE_DAYS,
  initiativesOf,
  isFiltered,
  isStale,
  loadFilter,
  matches,
  needOf,
  saveFilter,
  triaged,
} from "./inboxGroups";
import { listData, listedText } from "./dependencyLists";
import { type Planned, batchChangeText, countText, itemSubject, onGroup, taskName } from "./inboxPreview";
import { NO_NAMES, type Names, actorCode, actorName, keyName, personName, useNamesByTeam } from "./names";
import { navigate as goTo } from "./nav";
import { formatTime, scopeName, shortId } from "./present";
import { projectsOf } from "./project";
import { QueueOrder } from "./queue";
import { Registrations } from "./Registrations";
import { useRefetchOnFocus } from "./refresh";
import { decisionPath, signPath, taskPath, workPath } from "./routes";
import { Badge, Button, EmptyState, TechnicalDetails } from "./ui";

interface TeamInbox {
  team: string;
  // A project's log; an organization's own log is not offered in the project filter.
  project: boolean;
  person: string;
  items: InboxItem[];
  registrations: PasskeyRegistration[];
}

type Act = (team: string, type: string, data: Record<string, unknown>) => void;
// Plans `type` on proposals as lists of at most LIST_MAX (decision e0e7a851).
type ActAll = (team: string, type: string, proposals: string[]) => void;

// The decision an item is about: a proposed one, or one whose transitions conflict.
function decisionOf(item: InboxItem): string | null {
  return item.kind === "decision" || item.conflict === "decision_concurrent" ? item.subject : null;
}

// A proposed decision's main action: sign the recommended alternative, or,
// without a recommendation, open the details where every alternative is.
function DecisionActions(props: { team: string; item: InboxItem; t: Translate; busy: boolean; act: Act; openDetails: () => void }) {
  const { team, item, t, busy, act } = props;
  const recommended = alternatives(item.entity).find((a) => a.recommended);
  if (recommended === undefined) {
    return (
      <Button variant="primary" disabled={busy} onClick={props.openDetails}>
        {t("inbox.choose")}
      </Button>
    );
  }
  return (
    <Button
      variant="primary"
      disabled={busy}
      onClick={() => act(team, "decision.signed", { proposal: item.subject, choice: recommended.choice })}
    >
      {t("inbox.sign", { title: recommended.title })}
    </Button>
  );
}

// Every alternative of a proposed decision, each with the rule that comes into
// force once it is signed, if any, and its own Sign button; then Reject.
function DecisionChoices(props: { team: string; item: InboxItem; t: Translate; busy: boolean; act: Act }) {
  const { team, item, t, busy, act } = props;
  const subject = typeof item.entity?.subject === "string" ? item.entity.subject : shortId(item.subject);
  const reject = () => {
    if (window.confirm(t("inbox.confirmReject", { subject }))) {
      act(team, "decision.rejected", { proposal: item.subject });
    }
  };
  return (
    <section className="refs">
      <h3>{t("inbox.otherChoices")}</h3>
      <ul className="alternatives">
        {alternatives(item.entity).map((a) => (
          <li key={String(a.choice)} data-testid="alternative">
            <Button
              disabled={busy}
              onClick={() => act(team, "decision.signed", { proposal: item.subject, choice: a.choice })}
            >
              {t(a.recommended ? "inbox.signRecommended" : "inbox.sign", { title: a.title })}
            </Button>
            {a.rule !== undefined && <AlternativeRule alternative={a} onAlternatives t={t} />}
          </li>
        ))}
      </ul>
      <Button disabled={busy} onClick={reject}>
        {t("inbox.reject")}
      </Button>
    </section>
  );
}

function SignalActions(props: { team: string; item: InboxItem; t: Translate; busy: boolean; act: Act }) {
  const { team, item, t, busy, act } = props;
  const [action, setAction] = useState("");
  const done = action.trim();
  return (
    <>
      <label>
        {t("inbox.handleLabel")}
        <input type="text" value={action} onChange={(e) => setAction(e.target.value)} />
      </label>
      <Button
       
        variant="primary"
        disabled={busy || done === ""}
        onClick={() => act(team, "signal.handled", { signal: item.subject, action: done })}
      >
        {t("inbox.handle")}
      </Button>
    </>
  );
}

// The person may dismiss a task, dependency or queue proposal (decision 0116).
function DismissButton(props: { team: string; item: InboxItem; t: Translate; busy: boolean; act: Act }) {
  const { team, item, t, busy, act } = props;
  if (!(item.actions ?? []).includes("proposal.dismissed")) {
    return null;
  }
  return (
    <Button disabled={busy} onClick={() => act(team, "proposal.dismissed", { proposal: item.subject })}>
      {t("inbox.dismiss")}
    </Button>
  );
}

// The proposed title is kept unless the person edits it in the details.
function TaskProposalActions(props: { team: string; item: InboxItem; t: Translate; busy: boolean; act: Act; open: boolean }) {
  const { team, item, t, busy, act, open } = props;
  const proposed = typeof item.entity?.title === "string" ? item.entity.title : "";
  const [title, setTitle] = useState(proposed);
  const wanted = title.trim();
  return (
    <>
      {open && (
        <label>
          {t("inbox.taskTitle")}
          <input type="text" value={title} onChange={(e) => setTitle(e.target.value)} />
        </label>
      )}
      <Button
       
        variant="primary"
        disabled={busy || wanted === ""}
        onClick={() =>
          act(team, "task.created", { initiative: item.entity?.initiative, title: wanted, proposal: item.subject })
        }
      >
        {t("inbox.createTask")}
      </Button>
      <DismissButton {...props} />
    </>
  );
}

// The viewer's own queue is reordered and confirmed in one place, Next and queue
// (P15.24): the Inbox links there. Another person's queue, which Next and queue
// does not show, is confirmed as it is, or reordered in the details.
function QueueProposalActions(props: {
  team: string;
  viewer: string;
  item: InboxItem;
  locale: Locale;
  t: Translate;
  busy: boolean;
  act: Act;
  open: boolean;
}) {
  const { team, viewer, item, locale, t, busy, act, open } = props;
  const proposed = Array.isArray(item.entity?.tasks) ? item.entity.tasks.map(String) : [];
  const [order, setOrder] = useState(proposed);
  const actions = item.actions ?? [];
  if (!actions.includes("queue.confirmed")) {
    return actions.length === 0 ? <p className="note">{t("inbox.noAction")}</p> : <DismissButton {...props} />;
  }
  if (String(item.entity?.person ?? item.person) === viewer) {
    return (
      <>
        <a className="button primary" href={workPath("queue")} data-testid="queue-there">
          {t("inbox.queueThere")}
        </a>
        <DismissButton {...props} />
      </>
    );
  }
  const tasks = proposed.map((id) => ({ id, title: item.task_titles?.[id] ?? shortId(id) }));
  return (
    <div className="queue-actions">
      {open && (
        <>
          <p className="muted">{t("inbox.reorder")}</p>
          <QueueOrder tasks={tasks} order={order} onChange={setOrder} disabled={busy} locale={locale} t={t} />
        </>
      )}
      <Button
       
        variant="primary"
        disabled={busy}
        onClick={() => act(team, "queue.confirmed", { proposal: item.subject, tasks: order })}
      >
        {t("inbox.confirmQueue")}
      </Button>
      <DismissButton {...props} />
    </div>
  );
}

function DependencyProposalActions(props: { team: string; item: InboxItem; t: Translate; busy: boolean; act: Act }) {
  const { team, item, t, busy, act } = props;
  const actions = item.actions ?? [];
  if (actions.length === 0) {
    return <p className="note">{t("inbox.noAction")}</p>;
  }
  return (
    <>
      {actions.includes("dependency.confirmed") && (
        <Button
         
          variant="primary"
          disabled={busy}
          onClick={() => act(team, "dependency.confirmed", { proposal: item.subject })}
        >
          {t("inbox.confirmDependency")}
        </Button>
      )}
      <DismissButton {...props} />
    </>
  );
}

// The open dependency proposals of one initiative and one proposer, folded by core
// into one item (decision e0e7a851): confirm or dismiss all of them with lists, signed
// on the Sign page with one passkey prompt.
function DependencyGroupActions(props: { team: string; item: InboxItem; t: Translate; busy: boolean; actAll: ActAll }) {
  const { team, item, t, busy, actAll } = props;
  const actions = item.actions ?? [];
  const proposals = item.proposals ?? [];
  if (actions.length === 0) {
    return <p className="note">{t("inbox.noAction")}</p>;
  }
  return (
    <>
      {actions.includes("dependency.confirmed") && (
        <Button variant="primary" disabled={busy} onClick={() => actAll(team, "dependency.confirmed", proposals)}>
          {t("inbox.confirmAll", { count: proposals.length })}
        </Button>
      )}
      {actions.includes("proposal.dismissed") && (
        <Button disabled={busy} onClick={() => actAll(team, "proposal.dismissed", proposals)}>
          {t("inbox.dismissAll", { count: proposals.length })}
        </Button>
      )}
    </>
  );
}

// Each dependency of a folded group, by its tasks, to confirm or dismiss those picked.
function DependencyGroupList(props: { team: string; item: InboxItem; t: Translate; busy: boolean; actAll: ActAll }) {
  const { team, item, t, busy, actAll } = props;
  const proposals = item.proposals ?? [];
  const actions = item.actions ?? [];
  const [picked, setPicked] = useState<string[]>(proposals);
  const chosen = proposals.filter((p) => picked.includes(p));
  const toggle = (proposal: string) =>
    setPicked((current) => (current.includes(proposal) ? current.filter((p) => p !== proposal) : [...current, proposal]));
  return (
    <section className="refs" data-testid="dependency-group">
      <h3>{t("inbox.group.dependencies", { count: proposals.length })}</h3>
      <ul className="picked">
        {proposals.map((proposal) => {
          const text = listedText(item, item.entities?.[proposal] ?? {});
          return (
            <li key={proposal}>
              <label>
                <input
                  type="checkbox"
                  aria-label={text}
                  checked={picked.includes(proposal)}
                  disabled={busy || actions.length === 0}
                  onChange={() => toggle(proposal)}
                />{" "}
                <span data-testid="listed-dependency">{text}</span>
              </label>
            </li>
          );
        })}
      </ul>
      {chosen.length > 0 && actions.length > 0 && (
        <div className="actions">
          {actions.includes("dependency.confirmed") && (
            <Button disabled={busy} onClick={() => actAll(team, "dependency.confirmed", chosen)}>
              {t("inbox.confirmPicked", { count: chosen.length })}
            </Button>
          )}
          {actions.includes("proposal.dismissed") && (
            <Button disabled={busy} onClick={() => actAll(team, "proposal.dismissed", chosen)}>
              {t("inbox.dismissPicked", { count: chosen.length })}
            </Button>
          )}
        </div>
      )}
    </section>
  );
}

// Conflict kinds core derives, and the strings that explain them.
const ABOUT: Record<string, MessageKey> = {
  decision_concurrent: "conflict.about.decision_concurrent",
  queue_concurrent: "conflict.about.queue_concurrent",
  role_revoked_concurrently: "conflict.about.role_revoked_concurrently",
  gate_disputed: "conflict.about.gate_disputed",
};
const NONE: Record<string, MessageKey> = {
  decision_concurrent: "conflict.none.decision_concurrent",
  role_revoked_concurrently: "conflict.none.role_revoked_concurrently",
  gate_disputed: "conflict.none.gate_disputed",
};

function ConflictEvents(props: { team: string; item: InboxItem; names: Names; locale: Locale; t: Translate }) {
  const { team, item, names, locale, t } = props;
  const kind = item.conflict ?? "";
  return (
    <section className="conflict">
      <p data-testid="conflict-kind">
        <strong>{conflictTitle(locale, kind)}</strong>
      </p>
      <p className="muted">{t(ABOUT[kind] ?? "conflict.about.other", { person: personName(item.subject, names, t) })}</p>
      <h3>{t("conflict.events")}</h3>
      <ol className="steps">
        {(item.conflict_events ?? []).map((event) => (
          <li key={event.id} data-testid="conflict-event" data-type={event.type}>
            <p className="step-head">
              <strong>{t("names.did", { what: eventTitle(locale, event.type), who: actorName(event.actor, names, t) })}</strong>
            </p>
            <p className="muted">
              <time>{formatTime(event.ms, locale)}</time>
            </p>
            <dl>
              {eventRows(event, item.entity, t("scope.team"), names, t).map((row) => (
                <div key={row.field} className="row">
                  <dt>{fieldLabel(locale, row.field)}</dt>
                  <dd>{row.value}</dd>
                </div>
              ))}
            </dl>
            {event.key !== undefined && (
              <p className="muted">
                <span>{t("gate.signedBy", { key: keyName(event.key, item.keys ?? {}, names, t) })}</span>{" "}
                <span className={event.trusted ? "tag in-force" : "tag"}>{t(event.trusted ? "gate.trusted" : "gate.untrusted")}</span>
              </p>
            )}
            {event.type === "gate.evaluated" && Array.isArray(event.data.violations) && (
              <Violations violations={event.data.violations} team={team} t={t} />
            )}
            <TechnicalDetails
              rows={[
                { label: t("technical.event"), value: event.id },
                { label: t("technical.actor"), value: actorCode(event.actor) },
                event.key === undefined ? null : { label: t("technical.key"), value: event.key },
                typeof event.data.commit === "string" ? { label: t("technical.commit"), value: event.data.commit } : null,
                ...Object.entries(event.data).flatMap(([field, value]) =>
                  typeof value === "string" && value.startsWith("sha256:") ? [{ label: fieldLabel(locale, field), value }] : [],
                ),
              ]}
              t={t}
            />
          </li>
        ))}
      </ol>
    </section>
  );
}

// The event that resolves a conflict, when core says one can and the person may sign it.
function ConflictActions(props: { team: string; item: InboxItem; names: Names; t: Translate; busy: boolean; act: Act }) {
  const { team, item, names, t, busy, act } = props;
  const actions = item.actions ?? [];
  let shown;
  if (item.conflict === "gate_disputed" && item.gate_doc !== undefined) {
    // No person event resolves it: a later evaluation by a trusted evaluator does.
    shown = <DisputeClosing evaluators={item.gate_doc.evaluators ?? []} keys={item.keys ?? {}} names={names} t={t} />;
  } else if (item.resolution === undefined) {
    shown = <p className="note">{t(NONE[item.conflict ?? ""] ?? "conflict.none.other")}</p>;
  } else if (item.resolution === "decision.superseded" && actions.includes(item.resolution)) {
    // The new decision is proposed on the decision's page, linked below.
    shown = <p className="note">{t("conflict.supersede")}</p>;
  } else if (item.resolution === "queue.confirmed" && actions.includes(item.resolution)) {
    shown = (
      <>
        <p className="note">{t("conflict.confirm")}</p>
        {(item.conflict_events ?? []).map((event) => (
          <Button
            key={event.id}
           
            disabled={busy}
            onClick={() =>
              act(team, "queue.confirmed", { proposal: event.data.proposal, tasks: event.data.tasks })
            }
          >
            {t("conflict.keep", { tasks: queueText(event) })}
          </Button>
        ))}
      </>
    );
  } else {
    const key = item.resolution === "queue.confirmed" ? "conflict.notYoursQueue" : "conflict.notYours";
    shown = <p className="note">{t(key)}</p>;
  }
  return (
    <div className="resolution" data-testid="resolution">
      {shown}
    </div>
  );
}

function Actions(props: {
  team: string;
  viewer: string;
  item: InboxItem;
  names: Names;
  locale: Locale;
  t: Translate;
  busy: boolean;
  act: Act;
  actAll: ActAll;
  open: boolean;
  openDetails: () => void;
}) {
  const { item, t } = props;
  const [waiting] = item.drafts;
  if (waiting !== undefined) {
    return (
      <p className="note">
        {t("inbox.prepared")}{" "}
        <a className="button primary" href={signPath(waiting.short)}>
          {t("inbox.signWaiting")}
        </a>
      </p>
    );
  }
  switch (item.kind) {
    case "decision":
      return <DecisionActions {...props} />;
    case "signal":
      return <SignalActions {...props} />;
    case "task_proposal":
      return <TaskProposalActions {...props} />;
    case "queue_proposal":
      return <QueueProposalActions {...props} />;
    case "dependency_proposal":
      return <DependencyProposalActions {...props} />;
    case "dependency_proposals":
      return <DependencyGroupActions {...props} />;
    case "conflict":
      return <ConflictActions {...props} />;
    default:
      return <p className="note">{t("inbox.noAction")}</p>;
  }
}

// What an item asks of the viewer, in one line of plain language.
function askLine(item: InboxItem, names: Names, locale: Locale, t: Translate): string {
  const e = item.entity ?? {};
  switch (item.kind) {
    case "decision":
      return t("inbox.ask.decision", { subject: itemSubject(item) });
    case "signal":
      return t("inbox.ask.signal", { reason: itemSubject(item) });
    case "task_proposal":
      return t("inbox.ask.task_proposal", { title: itemSubject(item) });
    case "queue_proposal": {
      const count = Array.isArray(e.tasks) ? e.tasks.length : 0;
      return t("inbox.ask.queue_proposal", { count, person: personName(e.person ?? item.person, names, t) });
    }
    case "dependency_proposal":
      return t("inbox.ask.dependency_proposal", { from: taskName(item, e.from), to: taskName(item, e.to) });
    case "dependency_proposals":
      return t("inbox.ask.dependency_proposals", {
        count: (item.proposals ?? []).length,
        initiative: scopeName(item.scope, item.scope_title, t("scope.team"), t("names.anInitiative")),
      });
    case "conflict":
      return conflictLine(item, names, t);
    case "rule_violation": {
      const target = item.target;
      if (typeof target === "string" && (item.target_title !== undefined || target.startsWith("pr:"))) {
        return t("inbox.ask.rule_violation", { target: item.target_title ?? target.slice(3) });
      }
      return t("inbox.ask.rule_violation.unknown");
    }
    default:
      return t("inbox.ask.other", { kind: kindTitle(locale, item.kind) });
  }
}

function conflictLine(item: InboxItem, names: Names, t: Translate): string {
  switch (item.conflict) {
    case "decision_concurrent":
      return t("inbox.ask.conflict.decision_concurrent", { subject: itemSubject(item) });
    case "queue_concurrent":
      return t("inbox.ask.conflict.queue_concurrent");
    case "role_revoked_concurrently":
      return t("inbox.ask.conflict.role_revoked_concurrently", { person: personName(item.subject, names, t) });
    case "gate_disputed":
      return t("inbox.ask.conflict.gate_disputed");
    default:
      return t("inbox.ask.conflict.other");
  }
}

// Who asked: the proposer of a decision or a proposal, the raiser of a signal.
function askedBy(item: InboxItem, names: Names, t: Translate): string | null {
  const e = item.entity ?? {};
  const who = e.proposed_by ?? e.raised_by ?? item.proposed_by; // a folded group's proposer
  return who === undefined || who === null ? null : actorName(who, names, t);
}

// A proposed decision whose recommended alternative the person may put in a batch.
function batchable(item: InboxItem): boolean {
  return item.kind === "decision" && item.drafts.length === 0 && alternatives(item.entity).some((a) => a.recommended);
}

function recommendedPlan(team: string, item: InboxItem): Planned | null {
  const recommended = alternatives(item.entity).find((a) => a.recommended);
  return recommended === undefined
    ? null
    : { team, item, type: "decision.signed", data: { proposal: item.subject, choice: recommended.choice } };
}

// Before any draft is made: what changes, how many events are signed and with how
// many passkey prompts. "Continue to sign" takes the keyboard focus, so a person
// who chose from the keyboard confirms with Enter.
function SignPreview(props: {
  planned: Planned[];
  t: Translate;
  names?: Names;
  busy: boolean;
  onContinue: () => void;
  onCancel: () => void;
}) {
  const { planned, t, busy } = props;
  const go = useRef<HTMLButtonElement>(null);
  useEffect(() => go.current?.focus(), []);
  const onKeyDown = (event: ReactKeyboardEvent) => {
    if (event.key === "Escape") {
      props.onCancel();
    }
  };
  return (
    <section className="sign-preview" data-testid="sign-preview" aria-label={t("inbox.preview.title")} onKeyDown={onKeyDown}>
      <h4>{t("inbox.preview.title")}</h4>
      <p data-testid="preview-change">{batchChangeText(planned, t, props.names)}</p>
      {planned.length > 1 && !onGroup(planned) && (
        <ul>
          {planned.map((p) => (
            <li key={`${p.team}:${p.item.subject}`}>{itemSubject(p.item)}</li>
          ))}
        </ul>
      )}
      <p className="muted" data-testid="preview-count">
        {countText(planned, t)}
      </p>
      <div className="actions">
        <button ref={go} type="button" className="primary" disabled={busy} onClick={props.onContinue}>
          {t("inbox.preview.continue")}
        </button>
        <Button disabled={busy} onClick={props.onCancel}>
          {t("inbox.preview.cancel")}
        </Button>
      </div>
    </section>
  );
}

// What the compact card leaves out: where the item is, when it opened, its
// severity, every field, the choices, events, violations, anchors, evidence,
// short ids and the links to its decision and tasks.
// How urgent an item is, in words; the number waits in Technical details.
function urgencyText(severity: number, t: Translate): string {
  if (severity <= 0) {
    return t("inbox.urgency.none");
  }
  return t(severity === 1 ? "inbox.urgency.low" : severity === 2 ? "inbox.urgency.medium" : "inbox.urgency.high");
}

function ItemDetails(props: {
  team: string;
  item: InboxItem;
  names: Names;
  many: boolean;
  stale: boolean;
  locale: Locale;
  t: Translate;
  busy: boolean;
  act: Act;
  actAll: ActAll;
}) {
  const { team, item, names, many, stale, locale, t } = props;
  const decision = decisionOf(item);
  const [waiting] = item.drafts;
  return (
    <div className="item-details" data-testid="item-details">
      <dl>
        <div className="row">
          <dt>{t("inbox.detail.kind")}</dt>
          <dd>{kindTitle(locale, item.kind)}</dd>
        </div>
        {many && (
          <div className="row">
            <dt>{t("inbox.detail.project")}</dt>
            <dd>{team}</dd>
          </div>
        )}
        <div className="row">
          <dt>{fieldLabel(locale, "scope")}</dt>
          <dd>{scopeName(item.scope, item.scope_title, t("scope.team"), t("names.anInitiative"))}</dd>
        </div>
        <div className="row">
          <dt>{fieldLabel(locale, "opened")}</dt>
          <dd>{formatTime(item.ms, locale)}</dd>
        </div>
        {itemRows(item, names, t).map((row) => (
          <div key={row.field} className="row">
            <dt>{fieldLabel(locale, row.field)}</dt>
            <dd>{row.value}</dd>
          </div>
        ))}
      </dl>
      <p className="muted">
        <span className="severity" data-severity={item.severity} data-testid="severity">
          {urgencyText(item.severity, t)}
        </span>
      </p>
      {waiting !== undefined && <p className="note">{t("inbox.waiting", { short: waiting.short })}</p>}
      {stale && (
        <p className="note stale" data-testid="stale">
          {t("inbox.stale", { days: STALE_DAYS })}
        </p>
      )}
      {item.kind === "decision" && waiting === undefined && <DecisionChoices {...props} />}
      {item.kind === "dependency_proposals" && waiting === undefined && <DependencyGroupList {...props} />}
      {item.kind === "conflict" && <ConflictEvents team={team} item={item} names={names} locale={locale} t={t} />}
      {item.kind === "rule_violation" && Array.isArray(item.violations) && (
        <section className="refs">
          <h3>{fieldLabel(locale, "violations")}</h3>
          <Violations violations={item.violations} rules={item.rule_docs ?? {}} team={team} t={t} />
        </section>
      )}
      <section className="refs">
        <h3>{t("inbox.anchors")}</h3>
        {item.anchors.length === 0 ? (
          <p className="muted">{t("inbox.noAnchors")}</p>
        ) : (
          <ul>
            {item.anchors.map((anchor, i) => (
              <li key={i}>
                <code>{anchorText(anchor)}</code>
              </li>
            ))}
          </ul>
        )}
        <h3>{t("inbox.evidence")}</h3>
        {item.evidence.length === 0 ? (
          <p className="muted">{t("inbox.noEvidence")}</p>
        ) : (
          <ul>
            {item.evidence.map((e) => (
              <li key={e.id}>{`${e.kind}: ${e.result}`}</li>
            ))}
          </ul>
        )}
      </section>
      {(decision !== null || itemTasks(item).length > 0) && (
        <p className="links">
          {decision !== null && (
            <a className="button" href={decisionPath(team, decision)}>
              {t("decision.open")}
            </a>
          )}
          {itemTasks(item).map((task) => (
            <a key={task} className="button" href={taskPath(team, task)}>
              {t("task.open", { title: item.task_titles?.[task] ?? (task === item.target ? item.target_title : undefined) ?? t("names.aTask") })}
            </a>
          ))}
        </p>
      )}
      <TechnicalDetails
        rows={[
          { label: t("technical.subject"), value: item.subject },
          item.scope === "team" ? null : { label: t("technical.initiative"), value: item.scope },
          { label: t("technical.severity"), value: String(item.severity) },
          ...item.evidence.map((e) => ({ label: t("technical.evidence", { kind: e.kind }), value: e.id })),
          ...itemTasks(item).map((task) => ({ label: t("technical.task"), value: task })),
        ]}
        t={t}
      />
    </div>
  );
}

interface CardState {
  focused: boolean;
  open: boolean;
  selected: boolean | null; // null: this item cannot join a batch
  preview: Planned[] | null;
}

function ItemCard(props: {
  team: string;
  viewer: string;
  item: InboxItem;
  names: Names;
  many: boolean;
  stale: boolean;
  locale: Locale;
  t: Translate;
  busy: boolean;
  state: CardState;
  plan: (planned: Planned[]) => void;
  toggleOpen: () => void;
  toggleSelected: () => void;
  onFocus: () => void;
  onContinue: () => void;
  onCancel: () => void;
  cardRef: (element: HTMLElement | null) => void;
}) {
  const { team, item, names, many, stale, locale, t, busy, state } = props;
  const act: Act = (actTeam, type, data) => props.plan([{ team: actTeam, item, type, data }]);
  const actAll: ActAll = (actTeam, type, proposals) =>
    props.plan(listData(proposals).map((data) => ({ team: actTeam, item, type, data })));
  const recommended = item.kind === "decision" ? alternatives(item.entity).find((a) => a.recommended) : undefined;
  const who = askedBy(item, names, t);
  const ask = askLine(item, names, locale, t);
  const detailsId = `details-${team}-${item.kind}-${shortId(item.subject)}`;
  return (
    <article
      ref={props.cardRef}
      className={state.focused ? "draft item compact is-focused" : "draft item compact"}
      data-testid="inbox-item"
      data-kind={item.kind}
      data-need={needOf(item)}
      data-subject={shortId(item.subject)}
      aria-label={ask}
      aria-current={state.focused ? "true" : undefined}
      tabIndex={state.focused ? 0 : -1}
      onFocus={(event) => {
        if (event.target === event.currentTarget) {
          props.onFocus();
        }
      }}
    >
      <div className="item-head">
        {state.selected !== null && (
          <label className="select">
            <input type="checkbox" checked={state.selected} disabled={busy} onChange={props.toggleSelected} />
            {t("inbox.select")}
          </label>
        )}
        <h3 className="item-ask" data-testid="item-ask">
          {ask}
        </h3>
      </div>
      {(who !== null || many || stale) && (
        <p className="item-meta muted" data-testid="item-meta">
          {[who === null ? null : t("inbox.by", { who }), many ? team : null, stale ? t("inbox.staleShort") : null]
            .filter((part) => part !== null)
            .join(" · ")}
        </p>
      )}
      {recommended !== undefined && (
        <p className="item-recommended" data-testid="recommended">
          {t("inbox.recommended", { title: recommended.title })}
        </p>
      )}
      <div className="item-actions">
        <Actions
          team={team}
          viewer={props.viewer}
          item={item}
          names={names}
          locale={locale}
          t={t}
          busy={busy}
          act={act}
          actAll={actAll}
          open={state.open}
          openDetails={() => {
            if (!state.open) {
              props.toggleOpen();
            }
          }}
        />
        <Button aria-expanded={state.open} aria-controls={detailsId} onClick={props.toggleOpen}>
          {t(state.open ? "inbox.hideDetails" : "inbox.details")}
        </Button>
      </div>
      {state.preview !== null && (
        <SignPreview
          planned={state.preview}
          t={t}
          names={names}
          busy={busy}
          onContinue={props.onContinue}
          onCancel={props.onCancel}
        />
      )}
      <div id={detailsId}>
        {state.open && (
          <ItemDetails
            team={team}
            item={item}
            names={names}
            many={many}
            stale={stale}
            locale={locale}
            t={t}
            busy={busy}
            act={act}
            actAll={actAll}
          />
        )}
      </div>
    </article>
  );
}

const NAME: Record<Need, MessageKey> = {
  sign: "inbox.need.sign",
  answer: "inbox.need.answer",
  info: "inbox.need.info",
};
const ONE: Record<Need, MessageKey> = {
  sign: "inbox.needCount.sign.one",
  answer: "inbox.needCount.answer.one",
  info: "inbox.needCount.info.one",
};
const OTHER: Record<Need, MessageKey> = {
  sign: "inbox.needCount.sign.other",
  answer: "inbox.needCount.answer.other",
  info: "inbox.needCount.info.other",
};

// "3 items wait for your signature": a group's heading with its count.
function groupTitle(need: Need, count: number, t: Translate): string {
  return t(count === 1 ? ONE[need] : OTHER[need], { count });
}

// The group filter is the summary of the inbox: each group with its count, so
// what waits on the person shows on the first screen whatever comes first.
// Project and initiative narrow it further; the choice is kept in this browser.
// Whatever a filter hides is counted under it, so a filter kept from an earlier
// visit cannot hide an item without saying so.
function Filters(props: {
  filter: Filter;
  items: { team: string; item: InboxItem }[];
  // The projects to filter by, with their names.
  teams: { team: string; name: string }[];
  hidden: number;
  kept: boolean;
  choose: (change: Partial<Filter>) => void;
  t: Translate;
}) {
  const { filter, items, teams, hidden, kept, choose, t } = props;
  const inScope = items.filter(({ team, item }) => matches({ ...filter, group: ALL }, team, item));
  const counts = new Map<Need, number>();
  for (const { item } of inScope) {
    counts.set(needOf(item), (counts.get(needOf(item)) ?? 0) + 1);
  }
  const initiatives = initiativesOf(items.map(({ item }) => item));
  return (
    <section className="inbox-filters" aria-label={t("inbox.filter.label")}>
      <div className="inbox-summary" role="group" aria-label={t("inbox.filter.group")}>
        <button type="button" aria-pressed={filter.group === ALL} onClick={() => choose({ group: ALL })}>
          {t("inbox.filter.allGroups")} <Badge>{inScope.length}</Badge>
        </button>
        {NEEDS.filter((need) => counts.has(need)).map((need) => (
          <button
            key={need}
            type="button"
            data-testid="group-filter"
            data-group={need}
            aria-pressed={filter.group === need}
            onClick={() => choose({ group: need })}
          >
            {t(NAME[need])} <Badge tone={need === "info" ? "neutral" : "signal"}>{counts.get(need)}</Badge>
          </button>
        ))}
      </div>
      {(teams.length > 1 || initiatives.length > 0) && (
        <div className="inbox-selects">
          {teams.length > 1 && (
            <label>
              {t("inbox.filter.team")}
              <select value={filter.team} onChange={(e) => choose({ team: e.target.value })}>
                <option value={ALL}>{t("inbox.filter.allTeams")}</option>
                {teams.map(({ team, name }) => (
                  <option key={team} value={team}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {initiatives.length > 0 && (
            <label>
              {t("inbox.filter.initiative")}
              <select value={filter.initiative} onChange={(e) => choose({ initiative: e.target.value })}>
                <option value={ALL}>{t("inbox.filter.allInitiatives")}</option>
                {initiatives.map((initiative) => (
                  <option key={initiative.id} value={initiative.id}>
                    {scopeName(initiative.id, initiative.title, t("scope.team"), t("names.anInitiative"))}
                  </option>
                ))}
              </select>
            </label>
          )}
        </div>
      )}
      {isFiltered(filter) && (
        <div className="inbox-hidden" role="status">
          {hidden > 0 && (
            <p data-testid="filtered">
              {hidden === items.length
                ? t(hidden === 1 ? "inbox.filter.none.one" : "inbox.filter.none", { count: hidden })
                : t(hidden === 1 ? "inbox.filter.hidden.one" : "inbox.filter.hidden.other", { count: hidden })}
              {kept && ` ${t("inbox.filter.kept")}`}
            </p>
          )}
          <Button variant={hidden > 0 ? "primary" : undefined} onClick={() => choose(NO_FILTER)}>
            {t("inbox.filter.clear")}
          </Button>
        </div>
      )}
    </section>
  );
}

// The batch of recommended choices the person is putting together, and the
// prepared signatures that already wait on the Sign page.
function BatchBar(props: {
  chosen: Planned[];
  prepared: number;
  preview: boolean;
  t: Translate;
  busy: boolean;
  onReview: () => void;
  onClear: () => void;
  onContinue: () => void;
  onCancel: () => void;
}) {
  const { chosen, prepared, t, busy } = props;
  if (chosen.length === 0 && prepared === 0) {
    return null;
  }
  const tooMany = chosen.length > BATCH_MAX;
  return (
    <section className="inbox-batch" data-testid="inbox-batch">
      {prepared > 0 && (
        <p className="note" data-testid="prepared">
          {t(prepared === 1 ? "inbox.batch.prepared.one" : "inbox.batch.prepared.other", { count: prepared })}
        </p>
      )}
      {chosen.length > 0 && !props.preview && (
        <div className="actions">
          <p className="count" data-testid="batch-count">
            {t(chosen.length === 1 ? "inbox.batch.one" : "inbox.batch.other", { count: chosen.length })}
          </p>
          <Button variant="primary" disabled={busy || tooMany} onClick={props.onReview}>
            {t("inbox.batch.review")}
          </Button>
          <Button disabled={busy} onClick={props.onClear}>
            {t("inbox.batch.clear")}
          </Button>
          {tooMany && <p className="note">{t("inbox.batch.max", { max: BATCH_MAX })}</p>}
        </div>
      )}
      {chosen.length > 0 && props.preview && (
        <SignPreview planned={chosen} t={t} busy={busy} onContinue={props.onContinue} onCancel={props.onCancel} />
      )}
    </section>
  );
}

const BATCH = "batch";

function cardKey(team: string, item: InboxItem): string {
  return `${team}:${item.kind}:${item.subject}:${(item.events ?? []).join(",")}`;
}

// Keys that move through the inbox; none while the person types in a field.
function typing(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  );
}

export function InboxPage(props: {
  api: Api;
  locale: Locale;
  t: Translate;
  navigate?: (url: string) => void;
}) {
  const { api, locale, t } = props;
  const navigate = props.navigate ?? goTo;
  const [teams, setTeams] = useState<TeamInbox[] | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const names = useNamesByTeam(api, (teams ?? []).map((inbox) => inbox.team));
  const reload = useCallback(async () => {
    try {
      const info = await api.info();
      const projects = projectsOf(info);
      const found = info.teams.flatMap((team) => {
        const person = info.persons[team];
        return person === undefined ? [] : [{ team, person }];
      });
      setTeams(
        await Promise.all(
          found.map(async ({ team, person }) => {
            const inbox = await api.inbox(team, person);
            return { team, project: projects.includes(team), person, items: inbox.items, registrations: inbox.registrations ?? [] };
          }),
        ),
      );
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    }
  }, [api, t]);
  useEffect(() => {
    void reload();
  }, [reload]);
  // Items arrive while the page is open (agents propose, the node syncs).
  useRefetchOnFocus(api, reload);
  // The planned events shown in a preview, by the card that planned them (or the batch).
  const [preview, setPreview] = useState<{ key: string; planned: Planned[] } | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [open, setOpen] = useState<string[]>([]);
  const [collapsed, setCollapsed] = useState<Need[] | null>(null);
  const [focusedKey, setFocusedKey] = useState<string | null>(null);
  const cardRefs = useRef(new Map<string, HTMLElement>());
  // Only once the person read the preview: one draft per planned event, then the Sign page.
  const draftAll = (planned: Planned[]) => {
    setBusy(true);
    setMessage(null);
    void (async () => {
      try {
        // A team's drafts chain on each other in the order made (node drafts.py),
        // so each team's go one after another; the teams at once.
        const byTeam = new Map<string, Planned[]>();
        for (const p of planned) {
          byTeam.set(p.team, [...(byTeam.get(p.team) ?? []), p]);
        }
        const shorts = await Promise.all(
          [...byTeam.values()].map(async (mine) => {
            let short = "";
            for (const p of mine) {
              short = (await api.draft(p.team, p.type, p.data)).short ?? "";
            }
            return short;
          }),
        );
        navigate(planned.length === 1 ? signPath(shorts[0] ?? "") : "/sign");
      } catch (error) {
        setMessage({ text: describe(error, t), kind: "error" });
        setBusy(false);
        setPreview(null);
        void reload();
      }
    })();
  };
  const [filter, setFilter] = useState<Filter>(loadFilter);
  // A filter this browser kept from an earlier visit, until the person changes it.
  const [kept, setKept] = useState(() => isFiltered(filter));
  const choose = (change: Partial<Filter>) => {
    const next = { ...filter, ...change };
    setFilter(next);
    setKept(false);
    saveFilter(next);
  };
  const now = Date.now();
  const all = teams ?? [];
  const count = all.reduce((n, inbox) => n + inbox.items.length, 0);
  const registrations = all.flatMap((inbox) => inbox.registrations);
  const entries = all.flatMap((inbox) => inbox.items.map((item) => ({ team: inbox.team, item, key: cardKey(inbox.team, item) })));
  const shown = entries.filter(({ team, item }) => matches(filter, team, item));
  const hidden = count - shown.length;
  const many = all.length > 1;
  const viewers = new Map(all.map((inbox) => [inbox.team, inbox.person]));
  const groups = triaged(shown, (entry) => entry.item);
  // The info group starts folded while something needs the person.
  const folded = collapsed ?? (groups.some(([need]) => need !== "info") ? ["info" as Need] : []);
  const visible = groups.flatMap(([need, inGroup]) => (folded.includes(need) ? [] : inGroup));
  const firstNeed = visible.find(({ item }) => needOf(item) !== "info") ?? visible[0];
  const focused = visible.some((entry) => entry.key === focusedKey) ? focusedKey : (firstNeed?.key ?? null);
  const chosen = entries
    .filter((entry) => selected.includes(entry.key) && batchable(entry.item))
    .flatMap(({ team, item }) => recommendedPlan(team, item) ?? []);
  const prepared = entries.filter(({ item }) => item.drafts.length > 0).length;
  const toggle = (list: string[], key: string) => (list.includes(key) ? list.filter((k) => k !== key) : [...list, key]);
  const move = (step: number) => {
    const index = visible.findIndex((entry) => entry.key === focused);
    const next = visible[Math.min(visible.length - 1, Math.max(0, index + step))];
    if (next !== undefined) {
      setFocusedKey(next.key);
      const element = cardRefs.current.get(next.key);
      element?.focus();
      element?.scrollIntoView?.({ block: "nearest" });
    }
  };
  const keys = useRef<(event: KeyboardEvent) => void>(() => undefined);
  keys.current = (event: KeyboardEvent) => {
    if (event.metaKey || event.ctrlKey || event.altKey || typing(event.target) || busy) {
      return;
    }
    const entry = visible.find((e) => e.key === focused);
    if (event.key === "j") {
      move(1);
    } else if (event.key === "k") {
      move(-1);
    } else if (event.key === "o" && entry !== undefined) {
      setOpen((list) => toggle(list, entry.key));
    } else if (event.key === "x" && entry !== undefined && batchable(entry.item)) {
      setSelected((list) => toggle(list, entry.key));
    } else {
      return;
    }
    event.preventDefault();
  };
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => keys.current(event);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  return (
    <>
      <h1>{t("inbox.title")}</h1>
      <p className="intro">{t("inbox.intro")}</p>
      <Message message={message} />
      {teams === null && message === null && <p>{t("loading")}</p>}
      <Registrations api={api} registrations={registrations} onDone={() => void reload()} t={t} />
      {teams !== null && count === 0 && registrations.length === 0 && (
        <EmptyState
          testId="empty"
          next={
            <>
              {t("empty.inboxNext")} <a href={workPath("queue")}>{t("work.next")}</a>.
            </>
          }
        >
          {t("inbox.empty")}
        </EmptyState>
      )}
      {count > 0 && (
        <Filters
          filter={filter}
          items={entries}
          teams={all.filter((inbox) => inbox.project).map((inbox) => ({ team: inbox.team, name: names[inbox.team]?.log ?? inbox.team }))}
          hidden={hidden}
          kept={kept}
          choose={choose}
          t={t}
        />
      )}
      {count > 1 && <p className="muted inbox-keys">{t("inbox.keys")}</p>}
      <BatchBar
        chosen={chosen}
        prepared={prepared}
        preview={preview?.key === BATCH}
        t={t}
        busy={busy}
        onReview={() => setPreview({ key: BATCH, planned: chosen })}
        onClear={() => setSelected([])}
        onContinue={() => draftAll(chosen)}
        onCancel={() => setPreview(null)}
      />
      {groups.map(([need, inGroup]) => {
        const isFolded = folded.includes(need);
        return (
          <section key={need} className="inbox-group" data-group={need} aria-labelledby={`group-${need}`}>
            <header className="group-head">
              <h2 id={`group-${need}`} className="group-title" data-testid="group-title">
                {groupTitle(need, inGroup.length, t)}
              </h2>
              <Button
                aria-expanded={!isFolded}
                aria-controls={`items-${need}`}
                onClick={() => setCollapsed(isFolded ? folded.filter((n) => n !== need) : [...folded, need])}
              >
                {t(isFolded ? "inbox.showGroup" : "inbox.hideGroup", { group: t(NAME[need]) })}
              </Button>
            </header>
            <div id={`items-${need}`}>
              {!isFolded &&
                inGroup.map(({ team, item, key }) => (
                  <ItemCard
                    key={key}
                    team={team}
                    viewer={viewers.get(team) ?? ""}
                    item={item}
                    names={names[team] ?? NO_NAMES}
                    many={many}
                    stale={isStale(item, now)}
                    locale={locale}
                    t={t}
                    busy={busy}
                    state={{
                      focused: key === focused,
                      open: open.includes(key),
                      selected: batchable(item) ? selected.includes(key) : null,
                      preview: preview?.key === key ? preview.planned : null,
                    }}
                    plan={(planned) => setPreview({ key, planned })}
                    toggleOpen={() => setOpen((list) => toggle(list, key))}
                    toggleSelected={() => setSelected((list) => toggle(list, key))}
                    onFocus={() => setFocusedKey(key)}
                    onContinue={() => preview !== null && draftAll(preview.planned)}
                    onCancel={() => {
                      setPreview(null);
                      cardRefs.current.get(key)?.focus();
                    }}
                    cardRef={(element) => {
                      if (element === null) {
                        cardRefs.current.delete(key);
                      } else {
                        cardRefs.current.set(key, element);
                      }
                    }}
                  />
                ))}
            </div>
          </section>
        );
      })}
    </>
  );
}
