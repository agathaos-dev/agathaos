// "Return to this decision" (task "Decision graph (4/4)"; decisions 2b48a131 and
// 1b7ac920, record 0196), on the Decisions map's panel and on the decision's page.
// A return undoes every merge after the decision's point: a person signs a return
// decision and a task whose brief is the revert plan; an agent session later
// reverts the merges on a branch and opens a pull request that a person merges.
// Nothing here reverts, pushes or rewrites history.
//
// The action shows only to a person who may sign it: `decider` in the team (their
// roles, as core lists them in the members view) and an initiative where core lets
// them create a task (the Board's `actions`), which is what the node checks again
// (`agatha_node.returns.check_roles`, 403 otherwise); and only when the node's plan
// lists merges to revert (`GET .../return-plan`), else the section says why.
//
// The dialog lists what will be undone, says what merging the revert PR does,
// asks for the return task's initiative and for the decision's short id typed
// back, then drafts the return (`POST .../return`) and signs its three drafts with
// one passkey prompt (the batch routes, batch.ts). It signs only drafts that revert
// the merges it showed; on a failure it discards them (`DELETE /api/drafts/{id}`).
// WCAG 2.2 AA: a modal alertdialog whose description is the destructive warning,
// focus kept inside, Escape and Cancel close it and give the focus back.

import { type KeyboardEvent, type ReactNode, useCallback, useEffect, useId, useRef, useState } from "react";

import { type Api, ApiError, type BatchResult, type ReturnDrafts, type ReturnPlanView } from "./api";
import { ChallengeMismatch, signBatch } from "./batch";
import { type Feedback, Message, describe } from "./feedback";
import type { Locale, Translate } from "./i18n";
import { Merged, PrLink, formatDate, reasonText } from "./mergeLinks";
import { me } from "./members";
import { shortId } from "./present";
import { decisionPath, taskPath } from "./routes";
import { Button } from "./ui";
import type { Credentials } from "./webauthn";

export type ReturnApi = Pick<Api, "members" | "board" | "returnPlan" | "returnTo" | "batchOptions" | "submitBatch" | "discard">;

interface Initiative {
  id: string;
  title: string;
}

type Access = { kind: "loading" } | { kind: "denied" } | { kind: "allowed"; initiatives: Initiative[] } | { kind: "error"; text: string };

type Plan = { kind: "loading" } | { kind: "ready"; plan: ReturnPlanView } | { kind: "why"; text: string } | { kind: "error"; text: string };

// The node's reasons for nothing to return to (agatha_node.returns, record 0196).
const WHY = new Set(["not_signed", "no_merge_before", "nothing_after"]);

function whyOf(failure: unknown, t: Translate): Plan {
  if (failure instanceof ApiError && failure.status === 409) {
    const reason = failure.reason ?? "";
    return { kind: "why", text: WHY.has(reason) ? t(`decisions.return.why.${reason}` as "decisions.return.why.nothing_after") : failure.message };
  }
  return { kind: "error", text: describe(failure, t) };
}

// Whether the person may return to a decision of `team`, and where its task may go.
function useAccess(api: ReturnApi, team: string, t: Translate): Access {
  const [access, setAccess] = useState<Access>({ kind: "loading" });
  useEffect(() => {
    let current = true;
    const read = async (): Promise<Access> => {
      const view = await api.members(team);
      const decider = me(view)?.roles.some((role) => role.role === "decider" && role.scope === view.kind) === true;
      if (!decider) {
        return { kind: "denied" };
      }
      const board = await api.board(team);
      const initiatives = board.initiatives
        .filter((initiative) => initiative.actions?.includes("task.created") === true)
        .map((initiative) => ({ id: initiative.id, title: initiative.title }));
      return initiatives.length === 0 ? { kind: "denied" } : { kind: "allowed", initiatives };
    };
    read().then(
      (found) => current && setAccess(found),
      (failure: unknown) => current && setAccess({ kind: "error", text: describe(failure, t) }),
    );
    return () => {
      current = false;
    };
  }, [api, team, t]);
  return access;
}

class PlanChanged extends Error {}

// Whether the drafts revert what the dialog showed: a return to this decision whose
// commit anchors are the plan's merge commits, newest first (agatha_node.returns.draft).
export function sameAsShown(plan: ReturnPlanView, made: ReturnDrafts): boolean {
  const proposal = made.drafts.find((draft) => draft.id === made.batch[0]);
  if (made.decision !== plan.decision || made.batch.length !== 3 || proposal === undefined) {
    return false;
  }
  if (proposal.type !== "decision.proposed" || proposal.data["returns_to"] !== plan.decision) {
    return false;
  }
  const anchors = Array.isArray(proposal.data["anchors"]) ? (proposal.data["anchors"] as Record<string, unknown>[]) : [];
  const commits = anchors.filter((anchor) => anchor["kind"] === "commit").map((anchor) => `${String(anchor["repo"])} ${String(anchor["sha"])}`);
  const shown = plan.merges.map((merge) => `${merge.repo} ${merge.merge_commit ?? ""}`);
  return commits.length === shown.length && commits.every((commit, i) => commit === shown[i]);
}

const signed = (result: BatchResult) => result.status === "valid" || result.status === "pending";

// Discards what was not signed: the proposal takes the drafts that name it along
// (`DELETE /api/drafts/{proposal}`); once it is in the log, the rest one by one.
async function discard(api: ReturnApi, made: ReturnDrafts, results: BatchResult[]): Promise<void> {
  const [first] = results;
  const ids = first === undefined || !signed(first) ? made.batch.slice(0, 1) : results.filter((r) => !signed(r)).map((r) => r.id);
  for (const id of ids) {
    await api.discard(id).catch(() => undefined); // gone already: nothing to discard
  }
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

function Listed(props: { title: string; testId: string; count: number; t: Translate; children: ReactNode }) {
  return (
    <section className="return-list">
      <h3 data-testid={`${props.testId}-title`}>{props.title}</h3>
      {props.count === 0 ? (
        <p className="muted">{props.t("decisions.return.none")}</p>
      ) : (
        <ul data-testid={props.testId}>{props.children}</ul>
      )}
    </section>
  );
}

function ReturnDialog(props: {
  api: ReturnApi;
  team: string;
  plan: ReturnPlanView;
  initiatives: Initiative[];
  credentials: Credentials;
  onClose: () => void;
  onSigned: () => void;
  onStale: () => void;
  locale: Locale;
  t: Translate;
}) {
  const { api, team, plan, initiatives, credentials, locale, t } = props;
  const short = shortId(plan.decision);
  const [typed, setTyped] = useState("");
  const [initiative, setInitiative] = useState(() => (initiatives.some((i) => i.id === plan.initiative) ? (plan.initiative ?? "") : ""));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const doneHeading = useRef<HTMLHeadingElement>(null);
  const ids = { title: useId(), warning: useId(), confirm: useId(), initiative: useId() };

  // A modal dialog: the rest of the page is inert while it is open (the top layer).
  useEffect(() => {
    const el = dialog.current;
    if (el !== null && !el.open) {
      if (typeof el.showModal === "function") {
        el.showModal();
      } else {
        el.setAttribute("open", "");
      }
    }
    heading.current?.focus();
    return () => {
      if (el?.open === true) {
        el.close();
      }
    };
  }, []);
  useEffect(() => {
    if (done !== null) {
      doneHeading.current?.focus();
    }
  }, [done]);

  // Closing waits for no ceremony: drafts in flight are discarded by `sign` itself.
  const close = () => {
    if (busy) {
      return;
    }
    dialog.current?.close();
    props.onClose();
  };
  const onKeyDown = (event: KeyboardEvent<HTMLDialogElement>) => {
    if (event.key === "Escape") {
      // The dialog's own: the map's panel, around it, closes on Escape too.
      event.preventDefault();
      event.stopPropagation();
      close();
      return;
    }
    if (event.key !== "Tab" || dialog.current === null) {
      return;
    }
    const inside = [...dialog.current.querySelectorAll<HTMLElement>(FOCUSABLE)];
    const first = inside[0];
    const last = inside.at(-1);
    if (first === undefined || last === undefined) {
      return;
    }
    const active = document.activeElement;
    if (event.shiftKey && (active === first || active === heading.current || active === doneHeading.current || !dialog.current.contains(active))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && (active === last || !dialog.current.contains(active))) {
      event.preventDefault();
      first.focus();
    }
  };

  const sign = async () => {
    setBusy(true);
    setMessage(null);
    let made: ReturnDrafts | null = null;
    try {
      made = await api.returnTo(team, plan.decision, initiative);
      if (!sameAsShown(plan, made)) {
        throw new PlanChanged();
      }
      const results = await signBatch(api, credentials, team, made.batch);
      const failed = results.find((result) => !signed(result));
      if (failed !== undefined) {
        await discard(api, made, results);
        const first = results[0];
        const left = first !== undefined && signed(first) ? t("decisions.return.discardedRest") : t("decisions.return.discarded");
        setMessage({ kind: "error", text: `${t("decisions.return.failed", { short: failed.short, reason: failed.reason })} ${left}` });
        return;
      }
      setDone(made.drafts.find((draft) => draft.type === "task.created")?.id ?? made.batch.at(-1) ?? null);
      props.onSigned();
    } catch (failure) {
      if (made !== null) {
        await discard(api, made, []);
      }
      const why = failure instanceof PlanChanged ? t("decisions.return.changed") : failure instanceof ChallengeMismatch ? t("batch.mismatch") : describe(failure, t);
      setMessage({ kind: "error", text: made === null ? why : `${why} ${t("decisions.return.discarded")}` });
      if (failure instanceof PlanChanged) {
        props.onStale();
      }
    } finally {
      setBusy(false);
    }
  };

  const ready = typed.trim().toLowerCase() === short && initiative !== "" && !busy;
  const undone = (pick: (entry: ReturnPlanView["merges"][number]) => string[]) => [...new Set(plan.merges.flatMap(pick))];
  const decisions = undone((entry) => entry.decisions);
  const tasks = undone((entry) => entry.tasks);
  return (
    <dialog
      ref={dialog}
      className="return-dialog"
      role="alertdialog"
      aria-modal="true"
      aria-labelledby={ids.title}
      aria-describedby={ids.warning}
      data-testid="return-dialog"
      onKeyDown={onKeyDown}
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
    >
      <h2 id={ids.title} ref={heading} tabIndex={-1}>
        {t("decisions.return.dialogTitle", { short, subject: plan.subject })}
      </h2>
      <p id={ids.warning} className="return-warning" data-testid="return-warning">
        <strong>{t("decisions.return.destructive")}</strong> {t("decisions.return.warning")}
      </p>
      {done !== null ? (
        <section className="return-done" data-testid="return-done" aria-labelledby={`${ids.title}-done`}>
          <h3 id={`${ids.title}-done`} ref={doneHeading} tabIndex={-1}>
            {t("decisions.return.done")}
          </h3>
          <p>{t("decisions.return.doneNote")}</p>
          <p>
            <a href={taskPath(team, done)}>{t("decisions.return.openTask")}</a>
          </p>
          <div className="return-actions">
            <Button onClick={close}>{t("decisions.return.close")}</Button>
          </div>
        </section>
      ) : (
        <>
          <p data-testid="return-point">
            {t("decisions.return.point", { date: formatDate(plan.point.merged_at, locale) })} <PrLink merge={plan.point} />
          </p>
          <section className="return-list">
            <h3 data-testid="return-merges-title">{t("decisions.return.merges", { count: plan.merges.length })}</h3>
            <ol data-testid="return-merges">
              {plan.merges.map((entry) => (
                <li key={`${entry.repo}#${entry.number}`} data-testid="return-merge">
                  <Merged merge={entry} locale={locale} t={t} />
                </li>
              ))}
            </ol>
          </section>
          <Listed title={t("decisions.return.decisions", { count: decisions.length })} testId="return-decisions" count={decisions.length} t={t}>
            {decisions.map((id) => (
              <li key={id}>
                <a href={decisionPath(team, id)}>{plan.decisions[id]?.subject ?? shortId(id)}</a>
              </li>
            ))}
          </Listed>
          <Listed title={t("decisions.return.tasks", { count: tasks.length })} testId="return-tasks" count={tasks.length} t={t}>
            {tasks.map((id) => (
              <li key={id}>
                <a href={taskPath(team, id)}>{plan.tasks[id]?.title ?? t("decisions.task", { short: shortId(id) })}</a>
              </li>
            ))}
          </Listed>
          {plan.unrevertable.length > 0 && (
            <Listed title={t("decisions.return.unrevertable", { count: plan.unrevertable.length })} testId="return-unrevertable" count={plan.unrevertable.length} t={t}>
              {plan.unrevertable.map((entry) => (
                <li key={`${entry.repo}#${entry.number}`}>
                  <Merged merge={entry} locale={locale} t={t} />
                  {" · "}
                  <span className="muted">{reasonText(entry.reason, t)}</span>
                </li>
              ))}
            </Listed>
          )}
          <div className="return-form">
            <label htmlFor={ids.initiative}>{t("decisions.return.initiative")}</label>
            <select
              id={ids.initiative}
              value={initiative}
              required
              disabled={busy}
              aria-describedby={`${ids.initiative}-hint`}
              onChange={(event) => setInitiative(event.target.value)}
            >
              {plan.initiative === null || !initiatives.some((i) => i.id === plan.initiative) ? <option value="">{t("decisions.return.pickInitiative")}</option> : null}
              {initiatives.map((each) => (
                <option key={each.id} value={each.id}>
                  {each.title}
                </option>
              ))}
            </select>
            <p id={`${ids.initiative}-hint`} className="muted">
              {t("decisions.return.initiativeHint")}
            </p>
            <label htmlFor={ids.confirm}>{t("decisions.return.confirm", { short })}</label>
            <input
              id={ids.confirm}
              type="text"
              value={typed}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              disabled={busy}
              aria-describedby={`${ids.confirm}-hint`}
              onChange={(event) => setTyped(event.target.value)}
            />
            <p id={`${ids.confirm}-hint`} className="muted">
              {t("decisions.return.confirmHint")}
            </p>
            {busy && (
              <p className="muted" role="status">
                {t("decisions.return.signing")}
              </p>
            )}
            <Message message={message} />
            <div className="return-actions">
              <Button onClick={close} disabled={busy}>
                {t("decisions.return.cancel")}
              </Button>
              <Button variant="danger" disabled={!ready} onClick={() => void sign()}>
                {t("decisions.return.sign")}
              </Button>
            </div>
          </div>
        </>
      )}
    </dialog>
  );
}

/** The "Return to this decision" section: the button and its dialog, or why not.
 * `pointed` false: the decision has no point, and the node is not asked. */
export function ReturnSection(props: {
  api: ReturnApi;
  team: string;
  decision: string;
  pointed?: boolean;
  level: 2 | 3;
  className?: string;
  onSigned?: () => void;
  credentials?: Credentials;
  locale: Locale;
  t: Translate;
}) {
  const { api, team, decision, locale, t } = props;
  const access = useAccess(api, team, t);
  const [plan, setPlan] = useState<Plan>({ kind: "loading" });
  const [version, setVersion] = useState(0);
  const [open, setOpen] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const title = useId();
  const asking = access.kind === "allowed" && props.pointed !== false;
  useEffect(() => {
    if (!asking) {
      return;
    }
    let current = true;
    // Read again (`version`) without leaving what is shown, so an open dialog stays.
    api.returnPlan(team, decision).then(
      (found) => current && setPlan({ kind: "ready", plan: found }),
      (failure: unknown) => current && setPlan(whyOf(failure, t)),
    );
    return () => {
      current = false;
    };
  }, [api, team, decision, asking, version, t]);
  const onClose = useCallback(() => {
    setOpen(false);
    opener.current?.focus();
  }, []);
  const Heading = props.level === 2 ? "h2" : "h3";
  let body: ReactNode;
  if (access.kind === "loading") {
    body = null;
  } else if (access.kind === "error") {
    body = <Message message={{ text: access.text, kind: "error" }} />;
  } else if (access.kind === "denied") {
    body = <p className="muted">{t("decisions.return.roles")}</p>;
  } else if (props.pointed === false) {
    body = (
      <p className="muted" data-testid="return-why">
        {t("decisions.return.why.no_point")}
      </p>
    );
  } else if (plan.kind === "loading") {
    body = <p className="muted">{t("decisions.return.loading")}</p>;
  } else if (plan.kind === "why") {
    body = (
      <p className="muted" data-testid="return-why">
        {plan.text}
      </p>
    );
  } else if (plan.kind === "error") {
    body = <Message message={{ text: plan.text, kind: "error" }} />;
  } else {
    const count = plan.plan.merges.length;
    body = (
      <>
        <p data-testid="return-summary">{count === 1 ? t("decisions.return.summaryOne") : t("decisions.return.summary", { count })}</p>
        <button type="button" className="danger" ref={opener} onClick={() => setOpen(true)}>
          {t("decisions.return.button")}
        </button>
        {open && (
          <ReturnDialog
            api={api}
            team={team}
            plan={plan.plan}
            initiatives={access.initiatives}
            credentials={props.credentials ?? navigator.credentials}
            onClose={onClose}
            onSigned={() => props.onSigned?.()}
            onStale={() => setVersion((n) => n + 1)}
            locale={locale}
            t={t}
          />
        )}
      </>
    );
  }
  return (
    <section className={props.className ?? "return-section"} aria-labelledby={title} data-testid="return-section">
      <Heading id={title}>{t("decisions.return.title")}</Heading>
      {body}
    </section>
  );
}
