// My account, Password (decision a61640f5): set from a passkey session only; a
// password session reads and drafts and never signs.

import { type FormEvent, useCallback, useEffect, useState } from "react";

import type { AccountPassword as State, Api } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import type { Translate } from "./i18n";
import { Button, Field } from "./ui";

const MIN_PASSWORD = 12; // node/src/agatha_node/passwords.py

export function AccountPassword(props: { api: Api; t: Translate }) {
  const { api, t } = props;
  const [state, setState] = useState<State | null>(null);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);

  const reload = useCallback(async () => {
    const found = await api.accountPassword();
    setState(found);
    setUsername(found.username ?? "");
  }, [api]);

  useEffect(() => {
    void api.loginProviders().then((names) => {
      if (names.includes("password")) void reload();
    });
  }, [api, reload]);

  async function run(action: () => Promise<unknown>, done: string) {
    setBusy(true);
    try {
      await action();
      setPassword("");
      setMessage({ text: done, kind: "ok" });
      await reload();
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    } finally {
      setBusy(false);
    }
  }

  if (state === null) return null;

  const save = (event: FormEvent) => {
    event.preventDefault();
    void run(() => api.setAccountPassword(username.trim(), password), t("password.saved"));
  };

  return (
    <section className="draft" data-testid="account-password">
      <h2>{t("password.title")}</h2>
      <p className="muted">{t("password.intro")}</p>
      <Message message={message} />
      {!state.can_set && <p className="note">{t("password.needsPasskey")}</p>}
      {state.can_set && (
        <form onSubmit={save}>
          <Field id="password-username" label={t("login.username")}>
            <input
              id="password-username"
              autoComplete="username"
              autoCapitalize="none"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </Field>
          <Field id="password-new" label={t("password.new", { min: MIN_PASSWORD })}>
            <input
              id="password-new"
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </Field>
          <footer>
            <Button type="submit" variant="primary" disabled={busy || !username.trim() || password.length < MIN_PASSWORD}>
              {t("password.save")}
            </Button>
            {state.username !== null && (
              <Button variant="danger" disabled={busy} onClick={() => void run(() => api.removeAccountPassword(), t("password.removed"))}>
                {t("password.remove")}
              </Button>
            )}
          </footer>
        </form>
      )}
    </section>
  );
}
