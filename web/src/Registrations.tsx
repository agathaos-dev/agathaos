// First passkeys waiting for this admin (decision 9fbbca7d): one inbox item per
// passkey a person invited by email created, "<person> registered a passkey on
// <device>", with its fingerprint words (P15.23), the ones the person's invitation
// page shows. Approving signs the `key.registered` draft the
// node made for this admin, with one passkey assertion. The invitation went to the
// invited address, so nobody reads the fingerprint aloud; it stays visible.

import { useState } from "react";

import type { Api, PasskeyRegistration } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import type { Translate } from "./i18n";
import { Phrase, Technical } from "./phrase";
import { Button, Panel, ShortId } from "./ui";
import { type Credentials, signChallenge } from "./webauthn";

export function Registrations(props: {
  api: Api;
  registrations: PasskeyRegistration[];
  onDone: () => void;
  t: Translate;
  credentials?: Credentials;
}) {
  const { api, t } = props;
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  async function approve(found: PasskeyRegistration) {
    setBusy(true);
    setMessage(null);
    try {
      const options = await api.signOptions(found.draft);
      const assertion = await signChallenge(props.credentials ?? navigator.credentials, options);
      const result = await api.submit(found.draft, assertion);
      setMessage(
        result.status === "valid"
          ? { text: t("inbox.registrationApproved", { person: found.person }), kind: "ok" }
          : { text: `${result.reason ?? result.status}: ${result.detail ?? ""}`, kind: "error" },
      );
      props.onDone();
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  if (props.registrations.length === 0 && message === null) {
    return null;
  }
  return (
    <section className="inbox-group" data-testid="registrations" aria-labelledby="registrations-title">
      <h2 id="registrations-title" className="group-name">
        {t("inbox.registrationsTitle")}
      </h2>
      <Message message={message} />
      {props.registrations.map((found) => (
        <Panel key={found.draft} as="article" label={found.person}>
          <div data-testid="registration" data-person={found.person}>
            <h3>
              {found.device === null
                ? t("inbox.registrationNoDevice", { person: found.person })
                : t("inbox.registration", { person: found.person, device: found.device })}
            </h3>
            <p>
              {t("inbox.registrationFingerprint")}: <Phrase words={found.fingerprint_phrase} />
            </p>
            <Technical
              t={t}
              rows={[
                [t("phrase.fingerprintHex"), <code data-testid="fingerprint">{found.fingerprint}</code>],
                [t("phrase.shortId"), <ShortId id={found.draft} shown={found.short} />],
              ]}
            />
            <p className="note">{t("inbox.registrationWhy", { person: found.person })}</p>
            <Button variant="primary" disabled={busy} onClick={() => void approve(found)}>
              {t("inbox.registrationApprove")}
            </Button>
          </div>
        </Panel>
      ))}
    </section>
  );
}
