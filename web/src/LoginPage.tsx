// Sign-in on a hosted node (node/src/agatha_node/login.py): one WebAuthn
// authentication ceremony with a passkey created for this address, and no team to
// pick: the node opens a session in every team the passkey belongs to (decision
// 438e6989). It answers with a login cookie the page never reads; every later
// request carries it.
//
// A person with no passkey for this address (invited, or on a new device) opens a
// one-use link an admin copied for them in Settings, Invitations, or signs in with
// the password they set in My account, when the server offers it (decision a61640f5).

import { type FormEvent, useEffect, useState } from "react";

import { Api, ApiError } from "./api";
import { describe } from "./feedback";
import type { Translate } from "./i18n";
import { Button, Field } from "./ui";
import { type Credentials, signChallenge } from "./webauthn";

export function LoginPage(props: {
  t: Translate;
  onSignedIn: () => void;
  api?: Api;
  credentials?: Credentials;
}) {
  const { t } = props;
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const [withPassword, setWithPassword] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  useEffect(() => {
    let live = true;
    void (props.api ?? new Api(null)).loginProviders().then((names) => {
      if (live) setWithPassword(names.includes("password"));
    });
    return () => {
      live = false;
    };
  }, [props.api]);

  async function attempt(sign: (api: Api) => Promise<unknown>) {
    const api = props.api ?? new Api(null);
    setBusy(true);
    setFailure(null);
    try {
      await sign(api);
      props.onSignedIn();
    } catch (error) {
      // The node says why it refused (a passkey of another address, a wrong password).
      setFailure(error instanceof ApiError ? error.message : describe(error, t));
    } finally {
      setBusy(false);
    }
  }

  const signIn = () =>
    attempt(async (api) => {
      const options = await api.signInOptions();
      const assertion = await signChallenge(props.credentials ?? navigator.credentials, options);
      await api.signIn(assertion);
    });

  const signInWithPassword = (event: FormEvent) => {
    event.preventDefault();
    void attempt((api) => api.signInWithPassword(username.trim(), password));
  };

  return (
    <section data-testid="login">
      <h1>{t("login.title")}</h1>
      <p>{t("login.intro")}</p>
      <Button variant="primary" disabled={busy} onClick={() => void signIn()}>
        {t("login.button")}
      </Button>
      {withPassword && (
        <form data-testid="login-password" onSubmit={signInWithPassword}>
          <Field id="login-username" label={t("login.username")}>
            <input
              id="login-username"
              autoComplete="username"
              autoCapitalize="none"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </Field>
          <Field id="login-password-input" label={t("login.password")}>
            <input
              id="login-password-input"
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          <Button type="submit" disabled={busy || username.trim() === "" || password === ""}>
            {t("login.passwordButton")}
          </Button>
        </form>
      )}
      {failure !== null && (
        <p role="alert" data-testid="login-failed">
          {t("login.failed", { message: failure })}
        </p>
      )}
      <p className="gate-help" data-testid="login-help">
        {t("login.help")}
      </p>
    </section>
  );
}
