// A first passkey at the first signature (decision 9fbbca7d). A person invited by
// email reads and drafts with an account session and no passkey; when a draft of
// theirs waits for a signature, the Sign page offers to create the passkey in one
// click. Its registration is drafted for the admin who invited them, who approves
// it from their inbox with one assertion: a passkey never signs its own
// registration. Until then the page checks every few seconds, and once it is
// approved the drafts are rebuilt on top of it by the node and can be signed.

import { useCallback, useEffect, useState } from "react";

import { type Api, type PasskeyStatus, passkeyPath } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import type { Translate } from "./i18n";
import { Button, Panel } from "./ui";
import { type Credentials, createPasskey } from "./webauthn";

const POLL_MS = 4000;

// The passkey status of each team, on a hosted node only (a local node's person
// creates their passkey with the team or in Settings).
export function usePasskeys(api: Api, teams: string[]) {
  const [hosted, setHosted] = useState<boolean | null>(null);
  const [status, setStatus] = useState<Record<string, PasskeyStatus>>({});
  const key = teams.join(" ");
  // Whether `status` answers for `key`'s teams yet: until then a Sign button says
  // it is checking, instead of showing and then going away.
  const [checked, setChecked] = useState<string | null>(null);
  // Every team at once; each check asks the node again (api.ts keeps reads).
  const refresh = useCallback(async () => {
    const teams = key === "" ? [] : key.split(" ");
    api.forget(...teams.map(passkeyPath));
    const read = await Promise.all(teams.map((team) => api.passkeyStatus(team)));
    const found = Object.fromEntries(teams.map((team, i) => [team, read[i] as PasskeyStatus]));
    setStatus(found);
    setChecked(key);
    return found;
  }, [api, key]);
  useEffect(() => {
    void api.info().then(
      (info) => setHosted(typeof info.hosted === "string"),
      () => setHosted(false),
    );
  }, [api]);
  useEffect(() => {
    if (hosted === true) {
      void refresh().catch(() => setChecked(key));
    }
  }, [hosted, refresh, key]);
  // A team can be signed in unless its status says there is no approved passkey
  // yet; null while that is not known.
  const canSign = (team: string): boolean | null => {
    if (hosted === null || (hosted && checked !== key)) {
      return null;
    }
    return status[team] === undefined || status[team].state === "active";
  };
  return { status, refresh, canSign };
}

export function FirstPasskey(props: {
  api: Api;
  status: Record<string, PasskeyStatus>;
  refresh: () => Promise<Record<string, PasskeyStatus>>;
  onActive: () => void;
  t: Translate;
  credentials?: Credentials;
}) {
  const { api, status, refresh, onActive, t } = props;
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const waiting = Object.values(status).some((s) => s.state === "waiting");
  useEffect(() => {
    if (!waiting) {
      return;
    }
    const timer = window.setInterval(() => {
      void refresh().then(
        (found) => {
          if (!Object.values(found).some((s) => s.state === "waiting")) {
            setMessage({ text: t("passkey.active"), kind: "ok" });
            onActive();
          }
        },
        () => undefined,
      );
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [waiting, refresh, onActive, t]);
  async function create(team: string, approver: string) {
    setBusy(true);
    setMessage(null);
    try {
      const options = await api.addPasskeyOptions(team);
      const registration = await createPasskey(props.credentials ?? navigator.credentials, options);
      await api.addPasskeyVerify(team, registration);
      setMessage({ text: t("passkey.created", { approver }), kind: "ok" });
      await refresh();
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  const shown = Object.entries(status).filter(([, s]) => s.state !== "active");
  if (shown.length === 0 && message === null) {
    return null;
  }
  return (
    <Panel as="section" label={t("passkey.firstTitle")}>
      <div data-testid="first-passkey">
        <h2>{t("passkey.firstTitle")}</h2>
        <Message message={message} />
        {shown.map(([team, s]) => (
          <div key={team} data-team={team} data-state={s.state}>
            {s.state === "none" && s.approver !== null && (
              <>
                <p>{t("passkey.firstIntro", { approver: s.approver })}</p>
                <Button variant="primary" disabled={busy} onClick={() => void create(team, s.approver ?? "")}>
                  {t("passkey.firstButton")}
                </Button>
              </>
            )}
            {s.state === "none" && s.approver === null && <p>{t("passkey.firstNoApprover", { team })}</p>}
            {s.state === "waiting" && (
              <p role="status" data-testid="passkey-waiting">
                {t("passkey.waiting", { approver: s.approver, short: s.draft })}
              </p>
            )}
          </div>
        ))}
      </div>
    </Panel>
  );
}
