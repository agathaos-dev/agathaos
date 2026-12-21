// The signed-in devices (Settings): the account sessions of the person signed in
// here, most recently used first (node/src/agatha_node/login.py); on a local node,
// the browsers `agatha open` signed in. A session reads and drafts for 30 days
// after its last use; it never signs (decision 5f7c3535). Signing out a device
// ends its session at once.

import { useCallback, useEffect, useState } from "react";

import type { AccountSession, Api } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import type { Locale, Translate } from "./i18n";
import { formatTime } from "./present";
import { Button } from "./ui";

export function SignedInDevices(props: { api: Api; locale: Locale; t: Translate }) {
  const { api, locale, t } = props;
  const [sessions, setSessions] = useState<AccountSession[] | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const reload = useCallback(async () => {
    try {
      setSessions(await api.accountSessions());
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    }
  }, [api, t]);
  useEffect(() => {
    void reload();
  }, [reload]);
  const revoke = async (session: AccountSession) => {
    setBusy(true);
    try {
      await api.revokeAccountSession(session.id);
      if (session.current) {
        window.location.reload(); // this device is signed out: back to the sign-in page
        return;
      }
      setMessage({ text: t("settings.deviceRevoked"), kind: "ok" });
      await reload();
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="draft" data-testid="devices">
      <h2>{t("settings.devices")}</h2>
      <p className="muted">{t("settings.devicesIntro")}</p>
      <Message message={message} />
      {sessions === null && message === null && <p>{t("loading")}</p>}
      {sessions !== null && (
        <ul className="keys">
          {sessions.map((session) => (
            <li key={session.id} data-session={session.id}>
              <strong>{session.device || t("settings.deviceUnknown")}</strong>
              {session.current && <span className="badge">{t("settings.deviceCurrent")}</span>}
              <p className="muted">
                {t("settings.deviceUsed", {
                  time: formatTime(session.used_ms, locale),
                  expires: formatTime(session.expires_ms, locale),
                })}
              </p>
              <Button disabled={busy} onClick={() => void revoke(session)}>
                {t("settings.deviceRevoke")}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
