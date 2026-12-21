// The Drafts to sign page (docs/specs/04-decisions-inbox.md; P15.3): each draft
// says in one sentence what signing it does and shows the words to compare with
// what the terminal printed (P15.23). Drafts fall in two groups: signed here
// (several with one passkey prompt, an invitation, or one prompt each) and signed
// on another device (the person's account or another address). After a signature
// the page lists what became of each draft and what is left.

import { type ReactNode, useCallback, useEffect, useMemo, useState } from "react";

import type { Api, BatchResult, DraftSummary, SignResult } from "./api";
import {
  BATCH_MAX,
  ChallengeMismatch,
  type Unselectable,
  groups,
  isCreation,
  selection,
  signBatch as signIds,
  toggle,
  unselectable,
} from "./batch";
import { entryText } from "./dependencyLists";
import { explain } from "./explain";
import { FirstPasskey, usePasskeys } from "./FirstPasskey";
import { type Feedback, Message, describe } from "./feedback";
import { type Locale, type MessageKey, type Translate, fieldLabel, typeTitle } from "./i18n";
import { warningText } from "./members";
import { rows } from "./present";
import { Phrase, Technical } from "./phrase";
import { useRefetchOnFocus } from "./refresh";
import { type Back, type WorkView, backFrom, workView } from "./routes";
import { Button, EmptyState, ShortId } from "./ui";
import { type Credentials, signChallenge } from "./webauthn";

// Why access events take one passkey prompt each: SPEC section 3, "Batch
// signatures" (decision 740c4c76 confirms it); an invitation is the exception
// (decision e8b629c5).
export const BATCH_DOCS = "https://github.com/agathaos-dev/agathaos/blob/main/spec/SPEC.md#3-canonical-form-id-and-signature";

export function resultText(result: Pick<SignResult, "status" | "reason">, short: string, t: Translate): string {
  if (result.status === "valid") {
    return t("result.valid", { short });
  }
  if (result.status === "pending") {
    return t("result.pending", { short });
  }
  return t("result.invalid", { short, reason: result.reason });
}

export async function sign(
  api: Api,
  draft: DraftSummary,
  credentials: Credentials = navigator.credentials,
): Promise<SignResult> {
  if (draft.id === null) {
    throw new Error("draft has no id");
  }
  const options = await api.signOptions(draft.id);
  const assertion = await signChallenge(credentials, options);
  return api.submit(draft.id, assertion);
}

// One passkey prompt for the reviewed drafts, in signing order (decision 0113).
// The page computes the batch challenge from the ids it showed and asks for no
// prompt when the node's differs (batch.ts). A single draft keeps the single scheme.
async function signBatch(api: Api, credentials: Credentials, reviewed: DraftSummary[]): Promise<BatchResult[]> {
  const [first] = reviewed;
  if (first === undefined) {
    return [];
  }
  if (reviewed.length === 1) {
    const result = await sign(api, first, credentials);
    const { id, status, reason, detail, duplicate } = result;
    return [{ id, short: first.short ?? "", type: first.type, status, reason, detail, duplicate }];
  }
  return signIds(api, credentials, first.team, reviewed.map((d) => d.id ?? ""));
}

function batchResultText(result: BatchResult, t: Translate): string {
  if (result.status === "not_submitted") {
    return t("batch.notSubmitted", { short: result.short });
  }
  return resultText({ status: result.status, reason: result.reason }, result.short, t);
}

function unselectableText(why: Unselectable, t: Translate): string {
  if (why.reason === "after") {
    return t("batch.after", { short: why.short });
  }
  if (why.reason === "too_many") {
    return t("batch.tooMany", { max: BATCH_MAX });
  }
  return t(why.reason === "excluded" ? "batch.alone" : "batch.notReady");
}

function countText(count: number, t: Translate): string {
  return count === 1 ? t("batch.countOne") : t("batch.count", { count });
}

// Whether a draft is in the batch being chosen, and why it cannot be when it cannot.
interface Select {
  checked: boolean;
  unselectable: Unselectable | null;
  onChange: (checked: boolean) => void;
}

// The origin a draft is signed at: this page's when it may, else its team's first.
function signedAt(draft: DraftSummary): string | undefined {
  const here = window.location.origin;
  return draft.origins === undefined || draft.origins.includes(here) ? here : draft.origins[0];
}

// The words to compare with what the terminal printed; the short id is in the details.
function Words(props: { draft: DraftSummary; t: Translate }) {
  const { draft, t } = props;
  if (typeof draft.phrase !== "string") {
    return null;
  }
  return (
    <span className="words" title={t("phrase.label")}>
      <Phrase words={draft.phrase} />
    </span>
  );
}

// What signing the draft does, in one sentence.
function What(props: { draft: DraftSummary; locale: Locale }) {
  const text = explain(props.locale, props.draft, signedAt(props.draft));
  return text === null ? null : (
    <p className="what" data-testid="what">
      {text}
    </p>
  );
}

// Team, data rows with the titles the node added, and content, one click away;
// warnings stay in sight.
function DraftDetails(props: { draft: DraftSummary; locale: Locale; t: Translate; open?: boolean }) {
  const { draft, locale, t } = props;
  return (
    <>
      <Warnings draft={draft} t={t} />
      <details className="details" open={props.open}>
        <summary>{t("sign.details")}</summary>
        <dl>
          <dt>{t("sign.team")}</dt>
          <dd>{draft.team}</dd>
          {draft.short !== null && (
            <div className="row">
              <dt>{t("phrase.shortId")}</dt>
              <dd data-testid="short-id">
                <ShortId id={draft.id} shown={draft.short} />
              </dd>
            </div>
          )}
          {rows(draft, t("scope.team")).map((row) => (
            <div key={row.field} className="row">
              <dt>{fieldLabel(locale, row.field)}</dt>
              <dd>{row.value}</dd>
            </div>
          ))}
        </dl>
        <Listed draft={draft} />
        <Content draft={draft} t={t} />
      </details>
    </>
  );
}

// Every proposal a list confirms or dismisses (decision e0e7a851), as the node shows
// it: one prompt approves each of them, so each one is there to read.
function Listed(props: { draft: DraftSummary }) {
  const listed = props.draft.context.listed;
  if (!Array.isArray(listed) || listed.length === 0) {
    return null;
  }
  return (
    <ol className="listed" data-testid="listed">
      {listed.map((entry: Record<string, unknown>) => (
        <li key={String(entry.id)} data-testid="listed-entry">
          {entryText(entry)}
        </li>
      ))}
    </ol>
  );
}

// The decrypted content the node attached to a draft (a task's brief, a
// decision's rationale), shown as plain text.
function Content(props: { draft: DraftSummary; t: Translate }) {
  const content = props.draft.content;
  if (content === undefined || typeof content.text !== "string") {
    return null;
  }
  return (
    <section className="content" data-testid="content" data-kind={content.kind}>
      <h3>{props.t("sign.content")}</h3>
      <p>{content.text}</p>
    </section>
  );
}

export function DraftCard(props: {
  draft: DraftSummary;
  locale: Locale;
  t: Translate;
  busy: boolean;
  focus?: boolean;
  onSign?: () => void;
  // The page still checks whether this draft may be signed here (a first passkey).
  checking?: boolean;
  onDiscard?: () => void;
  select?: Select;
  children?: ReactNode;
}) {
  const { draft, locale, t, select } = props;
  const blocked = draft.blocked_by.length > 0;
  return (
    <article
      className={props.focus ? "draft focus" : "draft"}
      data-testid="draft"
      data-type={draft.type}
      data-short={draft.short ?? ""}
    >
      <header>
        <h2>{typeTitle(locale, draft.type)}</h2>
        <Words draft={draft} t={t} />
      </header>
      <What draft={draft} locale={locale} />
      <DraftDetails draft={draft} locale={locale} t={t} />
      {blocked && <p className="note">{t("sign.blocked", { short: draft.blocked_by[0] })}</p>}
      {select !== undefined && (
        <>
          <label className="check select">
            <input
              type="checkbox"
              checked={select.checked}
              disabled={props.busy || select.unselectable !== null}
              onChange={(e) => select.onChange(e.target.checked)}
            />{" "}
            {t("batch.select")}
          </label>
          {select.unselectable !== null && (
            <p className="note" data-testid="unselectable">
              {unselectableText(select.unselectable, t)}
            </p>
          )}
        </>
      )}
      <footer>
        {props.children}
        {props.onSign !== undefined && (
          <Button variant="primary" disabled={props.busy || blocked} onClick={props.onSign}>
            {t("sign.sign")}
          </Button>
        )}
        {props.onSign === undefined && props.checking === true && (
          <Button variant="primary" disabled>
            {t("sign.checking")}
          </Button>
        )}
        {props.onDiscard !== undefined && (
          <Button disabled={props.busy} onClick={props.onDiscard}>
            {t("sign.discard")}
          </Button>
        )}
      </footer>
    </article>
  );
}

// What signing a revocation leaves behind, as core computed it (agatha_core.members).
function Warnings(props: { draft: DraftSummary; t: Translate }) {
  const { draft, t } = props;
  // Any local process with the node's API token can draft a passkey registration
  // (docs/spec-questions/0006): only the person who just created the passkey knows.
  // A requested passkey's fingerprint was printed by its person's node (decision 0129).
  if (draft.type === "key.registered" && draft.data.key_class === "presence") {
    const person = String(draft.data.person ?? "");
    const { fingerprint, fingerprint_phrase: words } = draft.context;
    return (
      <div className="note" data-testid="passkey-registration">
        <p>{t("sign.passkeyRegistration", { person })}</p>
        {typeof words === "string" && (
          <p>
            {t("sign.fingerprint", { person })} <Phrase words={words} testId="fingerprint-phrase" />
          </p>
        )}
        {typeof fingerprint === "string" && (
          <Technical t={t} rows={[[t("phrase.fingerprintHex"), <code data-testid="fingerprint">{fingerprint}</code>]]} />
        )}
      </div>
    );
  }
  const warnings = draft.context.warnings;
  if (!Array.isArray(warnings) || warnings.length === 0) {
    return null;
  }
  const person = String(draft.context.key_person ?? draft.data.person ?? "");
  return (
    <ul className="warnings" data-testid="warnings">
      {warnings.map((w) => (
        <li key={String(w)}>{warningText(String(w), person, t)}</li>
      ))}
    </ul>
  );
}

export function useDrafts(api: Api, t: Translate) {
  const [drafts, setDrafts] = useState<DraftSummary[] | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const reload = useCallback(async () => {
    try {
      setDrafts(await api.drafts());
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    }
  }, [api, t]);
  useEffect(() => {
    void reload();
  }, [reload]);
  // The person comes back from the terminal with a new draft: show it.
  useRefetchOnFocus(api, reload);
  const run = useCallback(
    async (action: () => Promise<Feedback | null>) => {
      setBusy(true);
      setMessage(null);
      try {
        setMessage(await action());
      } catch (error) {
        setMessage({ text: describe(error, t), kind: "error" });
      } finally {
        // Busy until the node's list is read again: signing may make new drafts
        // (a new project's roles), which the page shows before saying none are left.
        await reload();
        setBusy(false);
      }
    },
    [reload, t],
  );
  // A draft just signed or discarded leaves the page at once, before the node's
  // list is read again.
  const drop = useCallback((ids: (string | null)[]) => {
    setDrafts((was) => was?.filter((d) => d.id === null || !ids.includes(d.id)) ?? was);
  }, []);
  return { drafts, message, busy, run, drop };
}

// `/sign?draft=<short>`: the inbox, a decision's, a task's or an initiative's
// page, Settings or the Board made that draft and sent the person here;
// `&back=<path>` names that page.
const FROM = {
  decision: "sign.fromDecision",
  task: "sign.fromTask",
  initiative: "sign.fromInitiative",
  settings: "sign.fromSettings",
  team: "sign.fromTeam",
  connections: "sign.fromConnections",
  integrations: "sign.fromIntegrations",
  board: "sign.fromBoard",
  start: "sign.fromStart",
} as const;
const BACK = {
  decision: "decision.back",
  task: "task.back",
  initiative: "initiative.back",
  settings: "settings.back",
  team: "org.back",
  connections: "connections.back",
  integrations: "integrations.back",
  board: "board.back",
  start: "start.back",
} as const;

// Back to Work names the view it returns to, as the sidebar does (P15.24).
const WORK_BACK: Record<WorkView, MessageKey> = { board: "board.back", queue: "work.backQueue", initiatives: "work.backInitiatives" };

function backLabel(back: Back): MessageKey {
  return back.page === "board" ? WORK_BACK[workView(back.path.split("?")[1] ?? "")] : BACK[back.page];
}

function focusedDraft(): string | null {
  return new URLSearchParams(window.location.search).get("draft");
}

// The drafts under review, in signing order, and the one passkey prompt that signs them.
function BatchReview(props: {
  drafts: DraftSummary[];
  locale: Locale;
  t: Translate;
  busy: boolean;
  onSign: () => void;
  onBack: () => void;
}) {
  const { drafts, locale, t } = props;
  return (
    <section className="review" data-testid="batch-review">
      <h2>{t("batch.reviewTitle")}</h2>
      <p className="note">{t("batch.reviewIntro", { team: drafts[0]?.team ?? "" })}</p>
      <ol>
        {drafts.map((draft) => (
          <li
            key={draft.id ?? ""}
            className="draft"
            data-testid="review-draft"
            data-type={draft.type}
            data-short={draft.short ?? ""}
          >
            <header>
              <h3>{typeTitle(locale, draft.type)}</h3>
              <Words draft={draft} t={t} />
            </header>
            <What draft={draft} locale={locale} />
            <DraftDetails draft={draft} locale={locale} t={t} open />
          </li>
        ))}
      </ol>
      <p className="count" data-testid="batch-count">
        {countText(drafts.length, t)}
      </p>
      <footer>
        <Button variant="primary" disabled={props.busy} onClick={props.onSign}>
          {t("batch.sign")}
        </Button>
        <Button disabled={props.busy} onClick={props.onBack}>
          {t("batch.back")}
        </Button>
      </footer>
    </section>
  );
}

// A signature's result for one draft, with what the draft did.
interface Signed {
  result: BatchResult;
  what: string | null;
}

// What became of each draft signed on this visit, newest signature last, and
// what is left to sign.
function Results(props: { signed: Signed[]; left: number; t: Translate }) {
  const { t } = props;
  return (
    <section className="batch-results" data-testid="batch-results">
      <h2>{t("sign.results")}</h2>
      <ul>
        {props.signed.map(({ result, what }) => (
          <li key={result.id} data-testid="batch-result" data-status={result.status} data-short={result.short}>
            <span data-testid="result-text">{batchResultText(result, t)}</span>
            {what !== null && <span className="what"> {what}</span>}
          </li>
        ))}
      </ul>
      {props.left > 0 && (
        <p className="count" data-testid="left">
          {props.left === 1 ? t("sign.leftOne") : t("sign.left", { count: props.left })}
        </p>
      )}
    </section>
  );
}

export function SignPage(props: { api: Api; locale: Locale; t: Translate; credentials?: Credentials }) {
  const { api, locale, t } = props;
  const credentials = props.credentials ?? navigator.credentials;
  const { drafts, message, busy, run, drop } = useDrafts(api, t);
  const teams = useMemo(
    () => [...new Set((drafts ?? []).filter((d) => !isCreation(d.type)).map((d) => d.team))].sort(),
    [drafts],
  );
  const passkeys = usePasskeys(api, teams);
  const focus = useMemo(focusedDraft, []);
  const back = useMemo(() => backFrom(window.location.search), []);
  const here = window.location.origin;
  const [selected, setSelected] = useState<string[]>([]);
  const [review, setReview] = useState<DraftSummary[] | null>(null);
  const [signed, setSigned] = useState<Signed[]>([]);
  const chosen = drafts === null ? [] : selection(drafts, selected);
  const grouped = drafts === null ? null : groups(drafts, here);
  const record = (results: BatchResult[], from: DraftSummary[]) =>
    setSigned((before) => [
      ...before.filter((s) => !results.some((r) => r.id === s.result.id)),
      ...results.map((result) => {
        const draft = from.find((d) => d.id === result.id);
        return { result, what: draft === undefined ? null : explain(locale, draft, signedAt(draft)) };
      }),
    ]);
  const onSign = (draft: DraftSummary) =>
    run(async () => {
      const { id, status, reason, detail, duplicate } = await sign(api, draft, credentials);
      if (status !== "invalid") {
        drop([draft.id]); // an invalid signature leaves the draft to sign again
      }
      record([{ id, short: draft.short ?? "", type: draft.type, status, reason, detail, duplicate }], [draft]);
      return null;
    });
  const onSignBatch = (reviewed: DraftSummary[]) =>
    run(async () => {
      try {
        const results = await signBatch(api, credentials, reviewed);
        drop(results.filter((r) => r.status === "valid" || r.status === "pending").map((r) => r.id));
        record(results, reviewed);
        setSelected([]);
        setReview(null);
        return null;
      } catch (error) {
        if (error instanceof ChallengeMismatch) {
          setReview(null);
          return { text: t("batch.mismatch"), kind: "error" };
        }
        throw error;
      }
    });
  const onDiscard = (draft: DraftSummary) => {
    if (draft.id === null || !window.confirm(t("sign.confirmDiscard", { short: draft.short ?? "" }))) {
      return;
    }
    const id = draft.id;
    void run(async () => {
      await api.discard(id);
      drop([id]);
      return { text: t("result.discarded", { short: draft.short ?? "" }), kind: "ok" };
    });
  };
  const card = (draft: DraftSummary, select?: Select, children?: ReactNode) => (
    <DraftCard
      key={draft.id ?? draft.team}
      draft={draft}
      locale={locale}
      t={t}
      busy={busy}
      focus={focus !== null && draft.short === focus}
      onSign={
        draft.ready && children === undefined && passkeys.canSign(draft.team) === true ? () => void onSign(draft) : undefined
      }
      checking={draft.ready && children === undefined && passkeys.canSign(draft.team) === null}
      onDiscard={draft.id !== null ? () => onDiscard(draft) : undefined}
      select={select}
    >
      {children ??
        (!draft.ready && (
          <a className="button primary" href="/register">
            {t("sign.register")}
          </a>
        ))}
    </DraftCard>
  );
  const selectOf = (all: DraftSummary[], draft: DraftSummary): Select => ({
    checked: chosen.some((d) => d.id === draft.id),
    unselectable: unselectable(all, draft),
    onChange: (checked) => setSelected(toggle(all, chosen.map((d) => d.id ?? ""), draft, checked)),
  });
  return (
    <>
      <h1>{t("sign.title")}</h1>
      <p className="intro">{t("sign.intro")}</p>
      <p className="note" data-testid="origin">
        {t("sign.origin", { origin: here })}
      </p>
      {focus !== null && drafts?.some((d) => d.short === focus) && (
        <p className="note" data-testid="from-inbox">
          {t(back === null ? "sign.fromInbox" : FROM[back.page], { short: focus })}
        </p>
      )}
      {back !== null && (
        <p>
          <a href={back.path}>{t(backLabel(back))}</a>
        </p>
      )}
      <Message message={message} />
      <FirstPasskey
        api={api}
        status={passkeys.status}
        refresh={passkeys.refresh}
        onActive={() => void run(async () => null)}
        t={t}
        credentials={props.credentials}
      />
      {signed.length > 0 && <Results signed={signed} left={drafts?.length ?? 0} t={t} />}
      {review !== null && (
        <BatchReview
          drafts={review}
          locale={locale}
          t={t}
          busy={busy}
          onSign={() => void onSignBatch(review)}
          onBack={() => setReview(null)}
        />
      )}
      {review === null && chosen.length > 0 && (
        <section className="batch-bar" data-testid="batch-bar">
          <p className="count" data-testid="batch-count">
            {countText(chosen.length, t)}
          </p>
          <Button variant="primary" disabled={busy} onClick={() => setReview(chosen)}>
            {t("batch.review")}
          </Button>
          <Button disabled={busy} onClick={() => setSelected([])}>
            {t("batch.clear")}
          </Button>
        </section>
      )}
      {drafts === null && <p>{t("loading")}</p>}
      {drafts !== null && drafts.length === 0 && !busy && <EmptyState
          testId="empty"
          next={t("empty.draftsNext")}
        >
          {t("sign.empty")}
        </EmptyState>}
      {review === null && drafts !== null && grouped !== null && (
        <>
          {grouped.together.length + grouped.invitation.length + grouped.alone.length > 0 && (
            <section className="group" data-testid="group-here">
              <h2>{t("sign.hereTitle")}</h2>
              {grouped.together.length > 0 && (
                <div data-testid="group-together">
                  <p className="note">{t("sign.togetherIntro")}</p>
                  {grouped.together.map(([team, members]) => {
                    const ready = members.filter((d) => unselectable(drafts, d) === null).slice(0, BATCH_MAX);
                    return (
                      <div key={team} className="team-group" data-testid="team-group" data-team={team}>
                        {grouped.together.length > 1 && <h3>{team}</h3>}
                        {ready.length > 1 && (
                          <Button
                            variant="primary"
                            disabled={busy}
                            onClick={() => {
                              setSelected(ready.map((d) => d.id ?? ""));
                              setReview(ready);
                            }}
                          >
                            {t("sign.together", { count: ready.length })}
                          </Button>
                        )}
                        {members.map((draft) => card(draft, selectOf(drafts, draft)))}
                      </div>
                    );
                  })}
                </div>
              )}
              {grouped.invitation.map((invited) => {
                const person = String(invited[0]?.data["person"] ?? "");
                return (
                  <div key={invited[0]?.id ?? person} data-testid="group-invitation" data-person={person}>
                    <h3>{t("sign.invitationTitle", { person })}</h3>
                    <p className="note">{t("sign.invitationIntro", { person, count: invited.length })}</p>
                    <Button
                      variant="primary"
                      disabled={busy}
                      onClick={() => {
                        setSelected(invited.map((d) => d.id ?? ""));
                        setReview(invited);
                      }}
                    >
                      {t("sign.invitationApprove")}
                    </Button>
                    {invited.map((draft) => card(draft))}
                  </div>
                );
              })}
              {grouped.alone.length > 0 && (
                <div data-testid="group-alone">
                  <p className="note" data-testid="alone-why">
                    {t("sign.aloneWhy")}{" "}
                    <a href={BATCH_DOCS} target="_blank" rel="noreferrer">
                      {t("sign.why")}
                    </a>
                  </p>
                  {grouped.alone.map((draft) => card(draft))}
                </div>
              )}
            </section>
          )}
          {grouped.account.length + grouped.elsewhere.length > 0 && (
            <section className="group" data-testid="group-other">
              <h2>{t("sign.otherTitle")}</h2>
              <p className="note">{t("sign.otherIntro")}</p>
              {grouped.account.map((draft) =>
                card(
                  draft,
                  undefined,
                  <p className="note" data-testid="account">
                    {t("sign.account", { origin: draft.kept_by ?? "" })}{" "}
                    <a href={`${draft.kept_by ?? ""}/sign?draft=${draft.short ?? ""}`}>{t("sign.openThere")}</a>
                  </p>,
                ),
              )}
              {grouped.elsewhere.map((draft) =>
                card(
                  draft,
                  undefined,
                  <p className="note" data-testid="elsewhere">
                    {t("sign.elsewhere", { origin: draft.origins?.[0] ?? "" })}{" "}
                    <a href={`${draft.origins?.[0] ?? ""}/sign?draft=${draft.short ?? ""}`}>{t("sign.openThere")}</a>
                  </p>,
                ),
              )}
            </section>
          )}
        </>
      )}
    </>
  );
}
