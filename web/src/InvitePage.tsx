// The invitation page (`/invite#c=<code>`, decision 0066): a member of a team
// creates their passkey here, through a one-use link that the Settings page
// made for them. The code becomes an invitation session, which reaches only
// this registration, once; the page signs nothing. The passkey signs once its
// `key.registered`, which the node's person signs on the Sign page, is in the
// log: an admin for another person's first passkey (spec section 9).
//
// A key request (`agatha key request --presence`, decision 0129) opens this
// page on the person's own node: the page shows the request token, which an
// admin registers on their node, and the fingerprint words both of them compare
// (P15.23). A passkey made through an invitation shows the same words as the
// admin's inbox item that approves it (Registrations.tsx).

import { useEffect, useState } from "react";

import {
  Api,
  type DraftSummary,
  type InvitationInfo,
  type KeyRequest,
  codeFromLocation,
  localhostUrl,
  whenShown,
} from "./api";
import { type Feedback, Message, describe } from "./feedback";
import type { Translate } from "./i18n";
import { Phrase, Technical } from "./phrase";
import { Button, ShortId } from "./ui";
import { type Credentials, createPasskey } from "./webauthn";

export type InviteState =
  | { state: "starting" }
  | { state: "missing" }
  | { state: "expired" }
  | { state: "moving" }
  | { state: "ready"; api: Api; info: InvitationInfo }
  | { state: "done"; info: InvitationInfo; draft: DraftSummary }
  | { state: "requested"; info: InvitationInfo; request: KeyRequest };

// One exchange per code, even if an effect runs twice (React StrictMode in
// development) or the code is still in the address bar while a prerendered page
// waits to be shown (whenShown in api.ts).
const exchanges = new Map<string, Promise<InviteState>>();

export function invitation(location: Location, makeApi: () => Api = () => new Api(null)): Promise<InviteState> {
  const moved = localhostUrl(location);
  if (moved !== null) {
    location.replace(moved);
    return Promise.resolve({ state: "moving" });
  }
  const code = codeFromLocation(location);
  if (code === null) {
    const last = [...exchanges.values()].pop();
    return last ?? Promise.resolve({ state: "missing" });
  }
  const known = exchanges.get(code);
  if (known !== undefined) {
    return known;
  }
  const api = makeApi();
  const exchange = whenShown(document)
    .then(() => {
      window.history.replaceState(null, "", location.pathname + location.search);
      return api.exchangeInvitation(code);
    })
    .then(
      (info): InviteState => ({ state: "ready", api, info }),
      (): InviteState => ({ state: "expired" }),
    );
  exchanges.set(code, exchange);
  return exchange;
}

export function InvitePage(props: { t: Translate; start?: () => Promise<InviteState>; credentials?: Credentials }) {
  const { t } = props;
  const credentials = props.credentials ?? navigator.credentials;
  const [current, setCurrent] = useState<InviteState>({ state: "starting" });
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const start = props.start;
  useEffect(() => {
    void (start ?? (() => invitation(window.location)))().then(setCurrent);
  }, [start]);
  if (current.state === "starting") {
    return <p>{t("loading")}</p>;
  }
  if (current.state === "moving") {
    return <p>{t("auth.localhost")}</p>;
  }
  if (current.state === "missing" || current.state === "expired") {
    return <p data-testid="auth">{t("invite.expired")}</p>;
  }
  const { info } = current;
  const mine = info.person === info.invited_by;
  if (current.state === "requested") {
    return <Requested request={current.request} t={t} />;
  }
  if (current.state === "done") {
    const { draft } = current;
    const words = draft.context.fingerprint_phrase;
    return (
      <>
        <h1>{t("invite.title")}</h1>
        <section className="done" data-testid="invited">
          <p>{t(mine ? "invite.doneMine" : "invite.done", { person: info.person, signer: draft.person })}</p>
          {typeof words === "string" && (
            <p>
              {t("invite.fingerprint")} <Phrase words={words} />
            </p>
          )}
          <Technical t={t} rows={[[t("phrase.shortId"), <ShortId id={draft.id} shown={draft.short ?? ""} />]]} />
        </section>
      </>
    );
  }
  const { api } = current;
  const create = () => {
    setBusy(true);
    setMessage(null);
    (async () => {
      const options = await api.invitationOptions();
      const registration = await createPasskey(credentials, options);
      const { draft, request } = await api.invitationVerify(registration);
      if (request !== undefined) {
        setCurrent({ state: "requested", info, request });
      } else if (draft !== undefined) {
        setCurrent({ state: "done", info, draft });
      }
    })().catch((error: unknown) => {
      setMessage({ text: describe(error, t), kind: "error" });
      setBusy(false);
    });
  };
  return (
    <>
      <h1>{t("invite.title")}</h1>
      <p className="intro">
        {t(info.request === true ? "invite.introRequest" : mine ? "invite.introMine" : "invite.intro", {
          person: info.person,
          team: info.name,
          by: info.invited_by,
        })}
      </p>
      {info.origin !== undefined && (
        <p className="note" data-testid="invite-domain">
          {t("invite.domain", { origin: info.origin, rp_id: info.rp_id ?? "" })}
        </p>
      )}
      <Message message={message} />
      <section className="draft" data-testid="invitation-card">
        <dl>
          <dt>{t("sign.team")}</dt>
          <dd>{info.team}</dd>
          <div className="row">
            <dt>{t("settings.personId")}</dt>
            <dd>{info.person}</dd>
          </div>
        </dl>
        <footer>
          <Button variant="primary" disabled={busy} onClick={create}>
            {t("register.create")}
          </Button>
        </footer>
      </section>
    </>
  );
}

// The request token and its fingerprint words, for the person to send and compare.
function Requested(props: { request: KeyRequest; t: Translate }) {
  const { request, t } = props;
  return (
    <>
      <h1>{t("invite.title")}</h1>
      <section className="done" data-testid="key-request">
        <p>{t("invite.doneRequest", { person: request.person, team: request.team })}</p>
        <label>
          {t("invite.token")}
          <textarea readOnly rows={4} value={request.token} onFocus={(e) => e.currentTarget.select()} />
        </label>
        <p>
          {t("invite.fingerprint")} <Phrase words={request.phrase} />
        </p>
        <Technical t={t} rows={[[t("phrase.fingerprintHex"), <code data-testid="fingerprint">{request.fingerprint}</code>]]} />
      </section>
    </>
  );
}
