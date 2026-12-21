// Add a server (P15.5), the steps of docs/dogfood/hosted.md section 4 in Settings:
// the server's origin, its person with the observer role, a temporary passkey
// registered from the server's request token once the admin says the
// fingerprints match, the server's computer and encryption keys (signed on the
// server with that passkey), and the passkey's revocation. Each step is read from
// the members view, so the flow resumes where it was. Every change is a person
// draft signed on the Sign page; access events are signed one at a time (SPEC
// section 3, "Batch signatures"). The page never registers a key by itself
// (CLAUDE.md, invariants 4 and 5).

import { type FormEvent, useState } from "react";

import type { Api, KeyRequestCheck, Member, MembersView } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import type { MessageKey, Translate } from "./i18n";
import { SETUP_PATH, signPath } from "./routes";
import { Command } from "./StartPage";
import { Badge, Button, Field } from "./ui";

export const SERVER_PERSON = "p_agatha_server";
const TEMPORARY = "agatha-server (temporary)";
const LOCAL = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/;

type StepName = "origin" | "person" | "passkey" | "keys" | "revoke";

const TITLES: Record<StepName, MessageKey> = {
  origin: "server.origin.title",
  person: "server.person.title",
  passkey: "server.passkey.title",
  keys: "server.keys.title",
  revoke: "server.revoke.title",
};

/** The origin a server was added at: one that is not this computer's, or else the
    latest one added after the team's first (a second local node stands in for it). */
export function serverOrigin(view: MembersView): string {
  const origins = view.origins ?? [];
  return origins.find((o) => !LOCAL.test(o)) ?? (origins.length > 1 ? (origins[origins.length - 1] ?? "") : "");
}

function activeKeys(member: Member | undefined, keyClass: string) {
  return member?.keys.filter((k) => k.key_class === keyClass && k.active) ?? [];
}

/** Which steps are done, from the log as the members view shows it. */
export function serverSteps(view: MembersView, origin: string, person: string): Record<StepName, boolean> {
  const member = view.members.find((m) => m.person === person);
  const keys = activeKeys(member, "node").length > 0 && activeKeys(member, "encryption").length > 0;
  return {
    origin: origin !== "" && (view.origins ?? []).includes(origin),
    person: member?.roles.some((r) => r.role === "observer" && r.scope === view.kind) ?? false,
    passkey: member?.keys.some((k) => k.key_class === "presence") ?? false,
    keys,
    revoke: keys && activeKeys(member, "presence").length === 0,
  };
}

function Fingerprint(props: {
  check: KeyRequestCheck;
  busy: boolean;
  t: Translate;
  onMatch: () => void;
  onMismatch: () => void;
}) {
  const { check, t } = props;
  return (
    <div className="compare" data-testid="server-compare">
      <p>{t("server.passkey.compare")}</p>
      <p className="fingerprint" data-testid="server-fingerprint" title={check.fingerprint}>
        {check.phrase}
      </p>
      <footer>
        <Button variant="primary" disabled={props.busy} onClick={props.onMatch}>
          {t("server.passkey.matches")}
        </Button>
        <Button variant="danger" disabled={props.busy} onClick={props.onMismatch}>
          {t("server.passkey.mismatch")}
        </Button>
      </footer>
    </div>
  );
}

export function AddServer(props: {
  api: Api;
  view: MembersView;
  t: Translate;
  navigate: (url: string) => void;
  heading?: boolean;
  // Where the Sign page links back to: Settings → Setup (P15.21).
  back?: string;
}) {
  const { api, view, t, navigate } = props;
  const [typed, setOrigin] = useState("");
  const origin = typed || serverOrigin(view);
  const [person, setPerson] = useState(SERVER_PERSON);
  const [name, setName] = useState("Agatha server");
  const [token, setToken] = useState("");
  const [check, setCheck] = useState<KeyRequestCheck | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const done = serverSteps(view, origin, person);
  const order: StepName[] = ["origin", "person", "passkey", "keys", "revoke"];
  const current = order.find((s) => !done[s]) ?? null;
  const member = view.members.find((m) => m.person === person);
  const run = (work: () => Promise<void>) => {
    setBusy(true);
    setMessage(null);
    work()
      .catch((error: unknown) => setMessage({ text: describe(error, t), kind: "error" }))
      .finally(() => setBusy(false));
  };
  const signed = (short: string | null) => navigate(signPath(short ?? "", props.back ?? SETUP_PATH));
  const addOrigin = (event: FormEvent) => {
    event.preventDefault();
    run(async () => signed((await api.draft(view.team, "team.origin_added", { origin: origin.trim() })).short));
  };
  const addPerson = (event: FormEvent) => {
    event.preventDefault();
    run(async () => {
      const first =
        member === undefined ? await api.draft(view.team, "person.added", { person, name: name.trim() }) : null;
      const role = await api.draft(view.team, "role.granted", { person, role: "observer", scope: view.kind });
      signed((first ?? role).short);
    });
  };
  const checkToken = (event: FormEvent) => {
    event.preventDefault();
    run(async () => setCheck(await api.keyRequest(view.team, token.trim())));
  };
  const matches = () =>
    run(async () => {
      const made = await api.keyRequest(view.team, token.trim(), true);
      if (made.draft !== undefined) {
        signed(made.draft.short);
      }
    });
  const mismatch = () => {
    setCheck(null);
    setToken("");
    setMessage({ text: t("server.passkey.refused"), kind: "error" });
  };
  const revoke = (key: string) =>
    run(async () => signed((await api.draft(view.team, "key.revoked", { key })).short));
  const body = (step: StepName) => {
    switch (step) {
      case "origin":
        return done.origin ? (
          <p>{t("server.origin.done", { origin })}</p>
        ) : (
          <form onSubmit={addOrigin}>
            <Field id={`server-origin-${view.team}`} label={t("server.origin.label")} hint={t("server.origin.hint")}>
              <input
                id={`server-origin-${view.team}`}
                type="url"
                required
                placeholder="https://app.example.com"
                aria-describedby={`server-origin-${view.team}-hint`}
                value={origin}
                onChange={(e) => setOrigin(e.target.value)}
              />
            </Field>
            <Button type="submit" variant="primary" disabled={busy || origin.trim() === ""}>
              {t("server.origin.add")}
            </Button>
          </form>
        );
      case "person":
        return done.person ? (
          <p>{t("server.person.done", { person })}</p>
        ) : (
          <form onSubmit={addPerson}>
            <Field id={`server-person-${view.team}`} label={t("server.person.id")}>
              <input id={`server-person-${view.team}`} value={person} onChange={(e) => setPerson(e.target.value)} />
            </Field>
            <Field id={`server-name-${view.team}`} label={t("server.person.name")}>
              <input id={`server-name-${view.team}`} value={name} onChange={(e) => setName(e.target.value)} />
            </Field>
            <Button type="submit" variant="primary" disabled={busy || name.trim() === ""}>
              {t("server.person.add")}
            </Button>
          </form>
        );
      case "passkey":
        if (done.passkey) {
          const [key] = member?.keys.filter((k) => k.key_class === "presence") ?? [];
          return <p>{t("server.passkey.done", { key: key?.key ?? "" })}</p>;
        }
        return (
          <>
            <p>{t("server.passkey.command", { name: TEMPORARY })}</p>
            <Command command={`agatha sync && agatha key request --presence --person ${person} --no-open`} t={t} />
            <form onSubmit={checkToken}>
              <Field id={`server-token-${view.team}`} label={t("server.passkey.token")}>
                <textarea
                  id={`server-token-${view.team}`}
                  rows={3}
                  value={token}
                  onChange={(e) => {
                    setToken(e.target.value);
                    setCheck(null);
                  }}
                />
              </Field>
              <Button type="submit" disabled={busy || token.trim() === ""}>
                {t("server.passkey.check")}
              </Button>
            </form>
            {check !== null && (
              <Fingerprint check={check} busy={busy} t={t} onMatch={matches} onMismatch={mismatch} />
            )}
          </>
        );
      case "keys":
        return done.keys ? (
          <p>{t("server.keys.done")}</p>
        ) : (
          <>
            <p>{t("server.keys.command")}</p>
            <Command command="agatha sync && agatha key register --node --encryption --no-open" t={t} />
            <p className="muted" role="status">
              {t("server.keys.waiting")}
            </p>
          </>
        );
      case "revoke":
        return (
          <>
            <p>{t("server.revoke.intro")}</p>
            {activeKeys(member, "presence").map((key) => (
              <Button key={key.key} variant="danger" disabled={busy} onClick={() => revoke(key.key)}>
                {t("server.revoke.button", { key: key.key })}
              </Button>
            ))}
          </>
        );
    }
  };
  return (
    <section className="draft" data-testid="add-server">
      {props.heading !== false && <h2>{t("server.title")}</h2>}
      <p className="muted">{t("server.intro")}</p>
      <Message message={message} />
      {current === null && (
        <p className="done" data-testid="server-done">
          {t("server.done")}
        </p>
      )}
      <ol className="onboarding">
        {order.map((step, i) => {
          const state = done[step] ? "done" : "todo";
          return (
            <li
              key={step}
              data-testid="server-step"
              data-step={step}
              data-state={state}
              aria-current={step === current ? "step" : undefined}
            >
              <header>
                <h3>
                  {t("server.step", { n: i + 1, total: order.length })}: {t(TITLES[step])}
                </h3>
                <Badge tone={done[step] ? "ok" : "neutral"}>{t(`start.state.${state}`)}</Badge>
              </header>
              {(step === current || (done[step] && step !== "revoke")) && body(step)}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
