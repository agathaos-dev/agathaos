// Invitations and sign-in links from Settings on a hosted node (decisions 9fbbca7d
// and a1be013a, node/src/agatha_node/invites.py). The node drafts the person and
// the role, keeps the invitation on the server and answers with its one-use link,
// which the admin copies and sends by any channel; with an email provider
// configured it also mails the link to an address the admin gives. The admin
// approves both drafts on the Sign page with one passkey prompt (an invitation
// batch, SPEC section 3, decision e8b629c5). A code is kept as its SHA-256, so a
// link is shown only when it is issued: "New link" issues another and revokes the
// old one. A member on a new device gets a sign-in link the same way.

import { type FormEvent, useCallback, useEffect, useState } from "react";

import type { Api, EmailInvitation, IssuedLink, MembersView } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import type { Locale, MessageKey, Translate } from "./i18n";
import { formatTime } from "./present";
import { INVITATIONS_PATH, signPath } from "./routes";
import { Button, CopyLink, Field } from "./ui";

// What an invitation says: to its address when it was mailed, else its state alone.
const MAILED: Record<EmailInvitation["state"], MessageKey> = {
  sent: "invite.emailState.sent",
  used: "invite.emailState.used",
  expired: "invite.emailState.expired",
};
const COPIED: Record<EmailInvitation["state"], MessageKey> = {
  sent: "invite.state.sent",
  used: "invite.state.used",
  expired: "invite.state.expired",
};

// The link just issued, the address it was mailed to ("" if none), and the first
// draft the admin signs next, when the invitation made any.
interface Issued {
  person: string;
  url: string;
  email: string;
  draft: string | null;
}

export function EmailInvites(props: {
  api: Api;
  view: MembersView;
  locale: Locale;
  t: Translate;
  navigate: (url: string) => void;
  heading?: boolean;
}) {
  const { api, view, locale, t, navigate } = props;
  const [person, setPerson] = useState("p_");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState(view.roles.includes("dev") ? "dev" : (view.roles[0] ?? ""));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [invitations, setInvitations] = useState<EmailInvitation[]>([]);
  const [mails, setMails] = useState(false);
  const [issued, setIssued] = useState<Issued | null>(null);
  const load = useCallback(() => {
    api.emailInvitations(view.team).then(
      (found) => {
        setInvitations(found.invitations);
        setMails(found.email);
      },
      () => setInvitations([]),
    );
  }, [api, view.team]);
  useEffect(load, [load]);
  async function run(work: () => Promise<Issued>) {
    setBusy(true);
    setMessage(null);
    try {
      setIssued(await work());
      load();
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    } finally {
      setBusy(false);
    }
  }
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const address = mails ? email.trim() : "";
    void run(async () => {
      const body = { person: person.trim(), name: name.trim(), role, ...(address ? { email: address } : {}) };
      const made = await api.emailInvite(view.team, body);
      return { person: body.person, url: made.url, email: address, draft: made.drafts[0]?.short ?? null };
    });
  };
  const renew = (found: EmailInvitation) =>
    run(async () => {
      const made = await api.newInvitationLink(view.team, found.person);
      return { person: found.person, url: made.url, email: mails ? made.invitation.email : "", draft: null };
    });
  const id = (field: string) => `invite-${field}-${view.team}`;
  return (
    <section className="draft" data-testid="email-invite">
      {props.heading !== false && <h2>{t("invite.emailTitle")}</h2>}
      <p className="muted">{t("invite.emailIntro")}</p>
      <Message message={message} />
      <form onSubmit={submit}>
        <Field id={id("person")} label={t("invite.emailPerson")}>
          <input id={id("person")} type="text" value={person} onChange={(e) => setPerson(e.target.value)} />
        </Field>
        <Field id={id("name")} label={t("invite.emailName")}>
          <input id={id("name")} type="text" value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        {mails && (
          <Field id={id("email")} label={t("invite.emailAddress")}>
            <input id={id("email")} type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} />
          </Field>
        )}
        <Field id={id("role")} label={t("invite.emailRole")}>
          <select id={id("role")} value={role} onChange={(e) => setRole(e.target.value)}>
            {view.roles.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </Field>
        <footer>
          <Button type="submit" variant="primary" disabled={busy || person.trim().length < 3 || role === ""}>
            {t("invite.emailSend")}
          </Button>
        </footer>
      </form>
      {issued !== null && (
        <div className="issued" data-testid="issued-invitation" data-person={issued.person}>
          <p role="status">
            {issued.email
              ? t("invite.readyMailed", { person: issued.person, email: issued.email })
              : t("invite.ready", { person: issued.person })}
          </p>
          <CopyLink url={issued.url} label={t("invite.linkLabel", { person: issued.person })} t={t} />
          {issued.draft !== null && (
            <Button variant="primary" onClick={() => navigate(signPath(issued.draft ?? "", INVITATIONS_PATH))}>
              {t("invite.emailSignDrafts")}
            </Button>
          )}
        </div>
      )}
      {invitations.length > 0 && (
        <>
          <h3>{t("invite.emailListTitle")}</h3>
          <p className="muted">{t("invite.newLinkNote")}</p>
          <ul data-testid="email-invitations">
            {invitations.map((found) => (
              <li key={found.id} data-person={found.person} data-state={found.state}>
                <strong>{found.person}</strong>{" "}
                {t((found.email ? MAILED : COPIED)[found.state], {
                  email: found.email,
                  until: formatTime(found.expires_ms, locale),
                })}{" "}
                {found.state !== "used" && (
                  <Button disabled={busy} onClick={() => void renew(found)}>
                    {t("invite.newLink")}
                  </Button>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

/** "Sign-in link for a new device" (decision a1be013a): a member with a role, a
 * one-use link of 15 minutes the admin copies and sends. It opens an account
 * session; signing still takes the member's passkey. */
export function NewDeviceLink(props: { api: Api; view: MembersView; locale: Locale; t: Translate }) {
  const { api, view, locale, t } = props;
  const members = view.members.filter((m) => m.roles.length > 0);
  const [person, setPerson] = useState(members.find((m) => m.person !== view.person)?.person ?? members[0]?.person ?? "");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [link, setLink] = useState<IssuedLink | null>(null);
  if (members.length === 0) {
    return null;
  }
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    setLink(null);
    api.signInLink(view.team, person).then(
      (made) => {
        setLink(made);
        setBusy(false);
      },
      (error: unknown) => {
        setMessage({ text: describe(error, t), kind: "error" });
        setBusy(false);
      },
    );
  };
  const id = `device-member-${view.team}`;
  return (
    <section className="draft" data-testid="device-link">
      <h2>{t("device.title")}</h2>
      <p className="muted">{t("device.intro")}</p>
      <Message message={message} />
      <form onSubmit={submit}>
        <Field id={id} label={t("device.member")}>
          <select id={id} value={person} onChange={(e) => setPerson(e.target.value)}>
            {members.map((m) => (
              <option key={m.person} value={m.person}>
                {m.name}
              </option>
            ))}
          </select>
        </Field>
        <footer>
          <Button type="submit" disabled={busy || person === ""}>
            {t("device.button")}
          </Button>
        </footer>
      </form>
      {link !== null && (
        <div className="issued" data-testid="issued-sign-in-link" data-person={link.person}>
          <p role="status">{t("device.ready", { person: link.person, until: formatTime(link.expires_ms, locale) })}</p>
          <CopyLink url={link.url} label={t("device.linkLabel", { person: link.person })} t={t} />
        </div>
      )}
    </section>
  );
}
