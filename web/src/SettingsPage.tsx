// The Settings view (docs/specs/06-web-queues-connectors-report.md): the team's
// members, the roles they hold and their keys (passkeys, computers and
// encryption keys), as the node serves them from core's projection
// (node/src/agatha_node/members.py). Every change is a person draft signed on
// the Sign page with a passkey (CLAUDE.md, invariant 4): a second passkey of the
// person, signed by one already registered; a person added; a role granted or
// revoked; a key revoked, after the warnings core computed. An invitation is a
// one-use link through which another member creates their passkey; the node's
// person signs its registration. The team's gates are configured below
// (GatesSettings.tsx). The signed-in devices come first (SignedInDevices.tsx).
// One Settings area (P15.17, decision abb19ccf), regrouped in P15.21 so that
// each section holds one kind of action, at `/settings/<section>`: My account
// holds what is the person's own (devices, profile and passkeys); Members the
// member cards, their roles shown once, granting and revoking roles and revoking
// a member's key (your own passkeys stay in My account); Invitations an invitation by
// email, adding a person by id and the pending invitations; Gates the team's
// gates; Organizations the organizations of a local node (OrganizationsPage.tsx);
// Setup, read-only, agents and MCP, registered servers (adding one,
// AddServer.tsx), trackers, GitHub, the team's repositories, the log repository
// and the scanner baseline; Integrations the ClickUp and Shortcut pickers, for a
// dev (ClickUpSettings.tsx and ShortcutSettings.tsx, decisions 0188 and 0192); Appearance the theme and the language,
// kept in this browser. All but My account, Integrations and Appearance are for
// a person who runs a team (`isAdmin`); others are told so. What the node has no API for yet is
// read-only, its commands folded under a help link. Drafts waiting about members
// or newcomers link to Drafts instead of being listed again.

import { type FormEvent, type ReactElement, type ReactNode, useCallback, useEffect, useState } from "react";

import { AddServer } from "./AddServer";
import { ClickUpSettings } from "./ClickUpSettings";
import { EmailInvites, NewDeviceLink } from "./EmailInvites";
import type { AccessDraft, Api, InvitationLink, Member, MemberKey, MemberRole, MembersView } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import { GatesSettings } from "./GatesSettings";
import { LOCALES, type Locale, type MessageKey, type Translate } from "./i18n";
import {
  draftsAboutMembers,
  keyClassText,
  keyDetail,
  me,
  revocationText,
  roleScopeText,
  warningText,
} from "./members";
import { navigate as goTo } from "./nav";
import { Organizations } from "./OrganizationsPage";
import { useRefetchOnFocus } from "./refresh";
import {
  ADMIN_SECTIONS,
  MEMBERS_PATH,
  SETTINGS_PATH,
  SETUP_PATH,
  type SettingsSection,
  signPath,
} from "./routes";
import { ShortcutSettings } from "./ShortcutSettings";
import { AccountPassword } from "./AccountPassword";
import { SignedInDevices } from "./SignedInDevices";
import { Command } from "./StartPage";
import { isAdmin } from "./teamAdmin";
import { THEMES, THEME_CHOICES, THEME_NAMES, type Look, type ThemeChoice, chooseTheme, loadThemeFonts, storedTheme, themeOf } from "./theme";
import { Button, CopyLink, Disclosure, Field, NoTeam } from "./ui";
import { type Credentials, PASSKEY_NAME_MAX, createPasskey, deviceName } from "./webauthn";

type Act = (made: () => Promise<{ short: string | null }>) => void;

// Drafts about members or newcomers that wait for a passkey: one line that links
// to Drafts, where they are signed, instead of listing them again.
function Waiting(props: { drafts: AccessDraft[]; t: Translate }) {
  const { drafts, t } = props;
  if (drafts.length === 0) {
    return null;
  }
  return (
    <p className="note" data-testid="waiting">
      {t("settings.waitingCount", { count: drafts.length })} <a href="/sign">{t("settings.openDrafts")}</a>
    </p>
  );
}

// Every revocation is confirmed here first, with what it does and core's warnings.
function Confirm(props: {
  title: string;
  lines: string[];
  warnings: string[];
  busy: boolean;
  t: Translate;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const { t } = props;
  return (
    <div className="confirm" role="alertdialog" aria-label={props.title} data-testid="confirm">
      <p className="confirm-title">{props.title}</p>
      {props.lines.map((line) => (
        <p key={line}>{line}</p>
      ))}
      {props.warnings.length > 0 && (
        <ul className="warnings" data-testid="warnings">
          {props.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      <footer>
        <Button variant="danger" disabled={props.busy} onClick={props.onConfirm}>
          {t("settings.revoke")}
        </Button>
        <Button disabled={props.busy} onClick={props.onCancel}>
          {t("settings.keep")}
        </Button>
      </footer>
    </div>
  );
}

function KeyRow(props: { view: MembersView; keyDoc: MemberKey; busy: boolean; t: Translate; act: Act; api: Api }) {
  const { view, keyDoc: key, busy, t, act, api } = props;
  const [confirming, setConfirming] = useState(false);
  const revocable = key.actions.includes("key.revoked");
  const lines = [revocationText(key, t)];
  if (key.this_node) {
    lines.push(t("settings.revokes.thisComputer"));
  }
  return (
    <li className={key.active ? "key" : "key revoked"} data-testid="key" data-key={key.key} data-class={key.key_class}>
      <span className="key-head">
        {key.name !== undefined && <strong data-testid="key-name">{key.name}</strong>}
        <span>{keyClassText(key, t)}</span> {key.name === undefined && <code>{key.key}</code>}
      </span>
      <span className="muted">{keyDetail(key, t)}</span>
      {revocable && !confirming && (
        <Button disabled={busy} onClick={() => setConfirming(true)}>
          {t("settings.revokeKey")}
        </Button>
      )}
      {confirming && (
        <Confirm
          title={t("settings.confirmRevokeKey", { key: key.key })}
          lines={lines}
          warnings={key.warnings.map((w) => warningText(w, key.person, t))}
          busy={busy}
          t={t}
          onCancel={() => setConfirming(false)}
          onConfirm={() => act(() => api.draft(view.team, "key.revoked", { key: key.key }))}
        />
      )}
    </li>
  );
}

function RoleRow(props: {
  view: MembersView;
  member: Member;
  role: MemberRole;
  busy: boolean;
  t: Translate;
  act: Act;
  api: Api;
}) {
  const { view, member, role, busy, t, act, api } = props;
  const [confirming, setConfirming] = useState(false);
  const revocable = view.role_scopes.some((s) => s.scope === role.scope);
  const where = roleScopeText(role.scope, role.title, t);
  const data = { person: member.person, role: role.role, scope: role.scope };
  return (
    <li data-testid="role" data-role={role.role} data-scope={role.scope}>
      <span>
        <span className="tag">{role.role}</span> {where}
      </span>
      {revocable && !confirming && (
        <Button disabled={busy} onClick={() => setConfirming(true)}>
          {t("settings.revokeRole")}
        </Button>
      )}
      {confirming && (
        <Confirm
          title={t("settings.confirmRevokeRole", { role: role.role, person: member.person, scope: where })}
          lines={[]}
          warnings={role.warnings.map((w) => warningText(w, member.person, t))}
          busy={busy}
          t={t}
          onCancel={() => setConfirming(false)}
          onConfirm={() => act(() => api.draft(view.team, "role.revoked", data))}
        />
      )}
    </li>
  );
}

function RoleChoice(props: {
  view: MembersView;
  idPrefix: string;
  role: string;
  scope: string;
  allowNone?: boolean;
  t: Translate;
  onRole: (role: string) => void;
  onScope: (scope: string) => void;
}) {
  const { view, idPrefix, t } = props;
  return (
    <>
      <Field id={`${idPrefix}-role`} label={t("settings.role")}>
        <select id={`${idPrefix}-role`} value={props.role} onChange={(e) => props.onRole(e.target.value)}>
          {props.allowNone && <option value="">{t("settings.noRole")}</option>}
          {view.roles.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
      </Field>
      <Field id={`${idPrefix}-scope`} label={t("settings.scope")}>
        <select id={`${idPrefix}-scope`} value={props.scope} onChange={(e) => props.onScope(e.target.value)}>
          {view.role_scopes.map((s) => (
            <option key={s.scope} value={s.scope}>
              {roleScopeText(s.scope, s.title, t)}
            </option>
          ))}
        </select>
      </Field>
    </>
  );
}

function GrantRole(props: { view: MembersView; member: Member; busy: boolean; t: Translate; act: Act; api: Api }) {
  const { view, member, busy, t, act, api } = props;
  const [role, setRole] = useState(view.roles[0] ?? "");
  const [scope, setScope] = useState(view.role_scopes[0]?.scope ?? "team");
  if (view.role_scopes.length === 0) {
    return null;
  }
  const grant = (event: FormEvent) => {
    event.preventDefault();
    act(() => api.draft(view.team, "role.granted", { person: member.person, role, scope }));
  };
  return (
    <form className="grant" onSubmit={grant}>
      <RoleChoice
        view={view}
        idPrefix={`grant-${view.team}-${member.person}`}
        role={role}
        scope={scope}
        t={t}
        onRole={setRole}
        onScope={setScope}
      />
      <Button type="submit" disabled={busy}>
        {t("settings.grant")}
      </Button>
    </form>
  );
}

function Invitation(props: { link: InvitationLink; mine: boolean; t: Translate }) {
  const { link, t } = props;
  return (
    <div className="invitation" data-testid="invitation">
      <p>{t(props.mine ? "settings.linkMine" : "settings.linkOther", { person: link.person })}</p>
      <CopyLink url={link.url} label={t("settings.link")} t={t} testId="invitation-link" />
    </div>
  );
}

// A member as one card: name, whether they can sign and their roles, each role
// once with its revocation. Their id, granting a role and their keys are folded;
// your own passkeys are in My account, not here.
function MemberCard(props: { view: MembersView; member: Member; busy: boolean; t: Translate; act: Act; api: Api }) {
  const { view, member, busy, t, act, api } = props;
  const mine = member.person === view.person;
  const signs = member.keys.some((k) => k.active && k.key_class === "presence");
  // Your passkeys are listed, revoked and added in My account only.
  const keys = mine ? member.keys.filter((k) => k.key_class !== "presence") : member.keys;
  return (
    <article className="member" data-testid="member" data-person={member.person}>
      <header>
        <h3>{member.name}</h3>
        {mine && <span className="tag">{t("settings.you")}</span>}
        <span className="muted" data-testid="member-signs">
          {t(signs ? "team.signs" : "team.cannotSign")}
        </span>
      </header>
      {member.roles.length === 0 ? (
        <p className="muted">{t("settings.noRoles")}</p>
      ) : (
        <ul className="roles member-roles">
          {member.roles.map((role) => (
            <RoleRow key={`${role.scope}:${role.role}`} view={view} member={member} role={role} busy={busy} t={t} act={act} api={api} />
          ))}
        </ul>
      )}
      <details className="details member-more">
        <summary>{t("team.more", { name: member.name })}</summary>
        <p className="muted">
          {t("team.id")} <span className="short">{member.person}</span>
        </p>
        <GrantRole view={view} member={member} busy={busy} t={t} act={act} api={api} />
        <h4>{t("settings.keys")}</h4>
        {keys.length === 0 ? (
          <p className="muted">{t("settings.noKeys")}</p>
        ) : (
          <ul className="keys">
            {keys.map((key) => (
              <KeyRow key={key.key} view={view} keyDoc={key} busy={busy} t={t} act={act} api={api} />
            ))}
          </ul>
        )}
        {mine && (
          <p className="muted" data-testid="own-passkeys">
            {t("members.ownPasskeys")} <a href={SETTINGS_PATH}>{t("section.account")}</a>
          </p>
        )}
      </details>
    </article>
  );
}

// What a log's part of Settings shares: its message, the busy flag, the one-use
// link just issued, and making a draft that the Sign page
// signs and then sends the person back to `back`.
function useLogActions(props: {
  api: Api;
  view: MembersView;
  t: Translate;
  navigate: (url: string) => void;
  reload: () => Promise<void>;
  back: string;
}) {
  const { api, view, t, navigate, back } = props;
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState<InvitationLink | null>(null);
  const run = (work: () => Promise<void>) => {
    setBusy(true);
    setMessage(null);
    work().then(
      () => setBusy(false),
      (error: unknown) => {
        setMessage({ text: describe(error, t), kind: "error" });
        setBusy(false);
        void props.reload();
      },
    );
  };
  // A draft made here is signed on the Sign page, which links back here.
  const act: Act = (made) =>
    run(async () => {
      const draft = await made();
      navigate(signPath(draft.short ?? "", back));
    });
  const invite = (person: string) =>
    run(async () => {
      setLink(await api.invite(view.team, person));
    });
  return { message, busy, link, run, act, invite };
}

interface LogProps {
  api: Api;
  view: MembersView;
  locale: Locale;
  t: Translate;
  heading: boolean;
  navigate: (url: string) => void;
  reload: () => Promise<void>;
  credentials: Credentials;
  hosted: boolean;
}

// Account: the person's own passkeys in one log, and adding one, its name asked
// only once the person chooses to add it.
function AccountPasskeys(props: LogProps) {
  const { api, view, t, navigate } = props;
  const { message, busy, link, run, act, invite } = useLogActions({ ...props, back: SETTINGS_PATH });
  const [adding, setAdding] = useState(false);
  const [passkeyName, setPasskeyName] = useState(() => deviceName(navigator.userAgent));
  const own = me(view);
  const addHere = () =>
    run(async () => {
      const options = await api.addPasskeyOptions(view.team);
      const registration = await createPasskey(props.credentials, options, passkeyName);
      const { draft } = await api.addPasskeyVerify(view.team, registration);
      navigate(signPath(draft.short ?? "", SETTINGS_PATH));
    });
  const passkeys = own?.keys.filter((k) => k.key_class === "presence") ?? [];
  const may = own?.actions.includes("key.registered") ?? false;
  return (
    <section className="team-settings" data-team={view.team}>
      {props.heading && <h2 className="team-name">{logHeading(view.team, view.kind, t)}</h2>}
      <Message message={message} />
      {own !== undefined && (
        <section className="draft" data-testid="profile">
          <h2>{t("profile.title")}</h2>
          <p className="muted">{t("profile.intro")}</p>
          <dl className="profile">
            <dt>{t("profile.name")}</dt>
            <dd data-testid="profile-name">{own.name}</dd>
            <dt>{t("profile.id")}</dt>
            <dd>
              <span className="short">{own.person}</span>
            </dd>
          </dl>
        </section>
      )}
      <section className="draft" data-testid="passkeys">
        <h2>{t("settings.yourPasskeys")}</h2>
        <p className="muted">{t("settings.passkeysIntro")}</p>
        <ul className="keys">
          {passkeys.map((key) => (
            <KeyRow key={key.key} view={view} keyDoc={key} busy={busy} t={t} act={act} api={api} />
          ))}
        </ul>
        {may && !adding && (
          <footer>
            <Button disabled={busy} onClick={() => setAdding(true)}>
              {t("account.addPasskey")}
            </Button>
          </footer>
        )}
        {may && adding && (
          <>
            <Field id={`passkey-name-${view.team}`} label={t("settings.passkeyName")} hint={t("settings.passkeyNameHint")}>
              <input
                id={`passkey-name-${view.team}`}
                aria-describedby={`passkey-name-${view.team}-hint`}
                value={passkeyName}
                maxLength={PASSKEY_NAME_MAX}
                disabled={busy}
                onChange={(e) => setPasskeyName(e.target.value)}
              />
            </Field>
            <footer>
              <Button variant="primary" disabled={busy} onClick={addHere}>
                {t("settings.addHere")}
              </Button>
              <Button disabled={busy} onClick={() => invite(view.person)}>
                {t("settings.addElsewhere")}
              </Button>
            </footer>
          </>
        )}
        {link !== null && link.person === view.person && <Invitation link={link} mine t={t} />}
      </section>
    </section>
  );
}

// Members: the people of the log, one card each. Role and key changes are shown
// only where core says the person may sign them.
function MembersLog(props: LogProps) {
  const { api, view, t } = props;
  const { message, busy, act } = useLogActions({ ...props, back: MEMBERS_PATH });
  return (
    <section className="team-settings" data-team={view.team}>
      {props.heading && <h2 className="team-name">{logHeading(view.team, view.kind, t)}</h2>}
      <Message message={message} />
      {!isAdmin(view) && (
        <p className="note" data-testid="not-admin">
          {t("team.notAdmin")}
        </p>
      )}
      <section className="draft" data-testid="members">
        {view.members.map((member) => (
          <MemberCard key={member.person} view={view} member={member} busy={busy} t={t} act={act} api={api} />
        ))}
      </section>
      <Waiting drafts={draftsAboutMembers(view)} t={t} />
    </section>
  );
}

// Invitations (decision a1be013a, record 0179): on a hosted project, Invite a
// person with its link to copy, the invitations with New link, and a sign-in link
// for a member's new device, which also serves a member with no passkey yet: they
// create it the first time they sign. A local node or an organization log has no
// links to copy: people are added there from the terminal, whose commands this
// shows (docs/quickstart/admin-add-a-developer.md).
function InvitationsLog(props: LogProps) {
  const { api, view, locale, t, navigate } = props;
  const adds = view.actions.includes("person.added");
  const links = props.hosted && view.kind === "team";
  return (
    <section className="team-settings" data-team={view.team}>
      {props.heading && <h2 className="team-name">{logHeading(view.team, view.kind, t)}</h2>}
      {!adds && (
        <p className="note" data-testid="not-admin">
          {t("team.notAdmin")}
        </p>
      )}
      {adds && links && <EmailInvites api={api} view={view} locale={locale} t={t} navigate={navigate} />}
      {adds && links && <NewDeviceLink api={api} view={view} locale={locale} t={t} />}
      {adds && !links && (
        <section className="draft" data-testid="add-from-terminal">
          <h2>{t("invitations.terminal")}</h2>
          <p className="muted">{t("invitations.terminalBody")}</p>
          <Command command={`agatha person add --person p_<name> --name <name> --project ${view.team}`} t={t} />
          <Command command={`agatha role grant --person p_<name> --role dev --project ${view.team}`} t={t} />
        </section>
      )}
    </section>
  );
}

// Gates: the gates of each log the person runs (GatesSettings.tsx).
function GatesLog(props: LogProps) {
  const { api, view, locale, t, navigate } = props;
  if (!isAdmin(view)) {
    return null;
  }
  return (
    <section className="team-settings" data-team={view.team} data-testid="gates-log">
      {props.heading && <h2 className="team-name">{logHeading(view.team, view.kind, t)}</h2>}
      <GatesSettings api={api} team={view.team} locale={locale} t={t} navigate={navigate} heading={false} />
    </section>
  );
}

function logHeading(team: string, kind: MembersView["kind"] | undefined, t: Translate): string {
  return kind === "organization" ? t("settings.organization", { team }) : t("inbox.team", { team });
}

// What the node has no API for yet (P15.17): what it is, and the commands that
// set it up folded under a help link (P15.21). Setup says once that it is
// read-only.
function ReadOnly(props: {
  // The key of its title; its text is at the same key with `Body`.
  part: "connections.agents" | "connections.servers" | "connections.trackers" | "connections.github" | "repos.linked" | "repos.log" | "repos.baseline";
  commands: string[];
  testId: string;
  t: Translate;
  children?: ReactNode;
}) {
  const { t } = props;
  return (
    <section className="draft" data-testid={props.testId}>
      <h2>{t(props.part)}</h2>
      <p className="muted">{t(`${props.part}Body`)}</p>
      {props.children}
      <details className="details" data-testid="setup-help">
        <summary>{t("setup.howTo")}</summary>
        {props.commands.map((command) => (
          <Command key={command} command={command} t={t} />
        ))}
      </details>
    </section>
  );
}

// Setup: agent tools and MCP, registered servers, trackers and GitHub, then the
// team's repositories, the log repository and its sync, and the baseline. Adding
// a server is the one part with an API: the steps of AddServer.tsx, for each
// team log where core says the person may add people.
function Setup(props: { views: MembersView[]; api: Api; t: Translate; navigate: (url: string) => void }) {
  const { api, t, navigate } = props;
  const servers = props.views.filter((view) => view.kind === "team" && view.actions.includes("person.added"));
  return (
    <>
      <p className="note" data-testid="read-only">
        {t("settings.readOnly")}
      </p>
      <ReadOnly
        part="connections.agents"
        commands={["agatha hooks install --tool claude-code", "agatha hooks install --tool codex", "agatha hooks install --tool git"]}
        testId="connections-agents"
        t={t}
      />
      <ReadOnly
        part="connections.servers"
        commands={["agatha relay set https://app.example.com", "agatha account set https://app.example.com"]}
        testId="connections-servers"
        t={t}
      >
        {servers.map((view) => (
          <Disclosure
            key={view.team}
            title={servers.length > 1 ? `${t("server.title")} · ${view.team}` : t("server.title")}
            testId="fold-add-server"
          >
            <AddServer api={api} view={view} t={t} navigate={navigate} heading={false} back={SETUP_PATH} />
          </Disclosure>
        ))}
      </ReadOnly>
      <ReadOnly
        part="connections.trackers"
        commands={["agatha shortcut token", "agatha shortcut map --epic <epic> --initiative <initiative>", "agatha shortcut poll"]}
        testId="connections-trackers"
        t={t}
      />
      <ReadOnly
        part="connections.github"
        commands={["agatha ingest git", "agatha ingest ci"]}
        testId="connections-github"
        t={t}
      />
      <ReadOnly
        part="repos.linked"
        commands={["agatha repo link --path <checkout>", "agatha ingest git"]}
        testId="repos-linked"
        t={t}
      />
      <ReadOnly part="repos.log" commands={["agatha sync"]} testId="repos-log" t={t} />
      <ReadOnly
        part="repos.baseline"
        commands={["agatha baseline graph --repo <checkout>", "agatha baseline --repo <checkout> --since <YYYY-MM-DD>"]}
        testId="repos-baseline"
        t={t}
      />
    </>
  );
}

// The language names, each in its own language, as a person looks for theirs.
const LANGUAGES: Record<Locale, string> = { en: "English", es: "Español", "pt-BR": "Português (Brasil)" };

// A type specimen, not a word: the same in every language, like the logotype.
const SPECIMEN = "Aa";

/** A small card of a look: its sidebar strip, a title in its display font on its
 * page, a button in its shape and a dot of its accent. data-theme scopes the look's
 * tokens to the card. */
function ThemePreview(props: { look: Look }) {
  return (
    <span className="preview" data-theme={props.look}>
      <span className="preview-bar" />
      <span className="preview-page">
        <span className="preview-panel">
          <span className="preview-title">{SPECIMEN}</span>
          <span className="preview-actions">
            <span className="preview-primary" />
            <span className="preview-signal" />
          </span>
        </span>
      </span>
    </span>
  );
}

// Appearance: the theme and the language of this browser; nothing reaches the log.
// The themes are a grid of preview cards, each a radio button with the theme's
// name (the same in every language) and its translated tagline: arrows move
// between them and choosing one applies it at once. Ours comes three times: as
// the system is (the default), always light and always dark (decision 0181).
function Appearance(props: { t: Translate; locale: Locale | null; onLocale: (locale: Locale | null) => void }) {
  const { t } = props;
  const [theme, setTheme] = useState<ThemeChoice>(storedTheme);
  // The cards draw every theme's title in its font: load them while this page shows.
  useEffect(() => {
    for (const each of THEMES) {
      void loadThemeFonts(each);
    }
  }, []);
  return (
    <section className="draft appearance" data-testid="appearance">
      <fieldset className="themes">
        <legend>{t("appearance.theme")}</legend>
        {THEME_CHOICES.map((choice) => (
          <label key={choice} className="swatch" data-choice={choice}>
            <input
              type="radio"
              name="theme"
              value={choice}
              className="visually-hidden"
              checked={theme === choice}
              onChange={() => {
                chooseTheme(choice);
                setTheme(choice);
              }}
            />
            <span className="swatch-preview" aria-hidden="true">
              {choice === "system" ? (
                <>
                  <ThemePreview look="ours-light" />
                  <ThemePreview look="ours-dark" />
                </>
              ) : (
                <ThemePreview look={choice} />
              )}
            </span>
            <span className="swatch-name">
              <svg className="swatch-check" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
                <path d="M5 12.5l4.5 4.5L19 7.5" />
              </svg>
              {THEME_NAMES[themeOf(choice)]}
            </span>
            <span className="swatch-tagline">{t(`look.${choice}`)}</span>
          </label>
        ))}
      </fieldset>
      <fieldset>
        <legend>{t("appearance.language")}</legend>
        {[null, ...LOCALES].map((choice) => (
          <label key={choice ?? "browser"} className="choice">
            <input
              type="radio"
              name="language"
              value={choice ?? ""}
              checked={props.locale === choice}
              onChange={() => props.onLocale(choice)}
            />
            {choice === null ? t("appearance.browser") : <span lang={choice}>{LANGUAGES[choice]}</span>}
          </label>
        ))}
      </fieldset>
    </section>
  );
}

const TITLES: Record<SettingsSection, MessageKey> = {
  account: "account.title",
  members: "section.members",
  invitations: "section.invitations",
  gates: "section.gates",
  organizations: "section.organizations",
  setup: "section.setup",
  integrations: "section.integrations",
  appearance: "section.appearance",
};

// Gates has none: GatesSettings says what a gate is.
const INTROS: Partial<Record<SettingsSection, MessageKey>> = {
  account: "account.intro",
  members: "members.intro",
  invitations: "invitations.intro",
  organizations: "org.intro",
  setup: "setup.intro",
  integrations: "integrations.intro",
  appearance: "appearance.intro",
};

// The sections shown once per log of the node, and what each shows of one.
const PER_LOG: Partial<Record<SettingsSection, (props: LogProps) => ReactElement | null>> = {
  account: AccountPasskeys,
  members: MembersLog,
  invitations: InvitationsLog,
  gates: GatesLog,
};

// One log of the node: its members view, or why it could not be read. A log that
// fails shows its error alone; the others still render.
type Log = { team: string; view: MembersView } | { team: string; error: string };

export function SettingsPage(props: {
  api: Api;
  locale: Locale;
  t: Translate;
  navigate?: (url: string) => void;
  credentials?: Credentials;
  section?: SettingsSection;
  // The language chosen in Appearance (null: the browser's), and choosing one.
  chosenLocale?: Locale | null;
  onLocale?: (locale: Locale | null) => void;
}) {
  const { api, locale, t } = props;
  const section = props.section ?? "account";
  const navigate = props.navigate ?? goTo;
  const credentials = props.credentials ?? navigator.credentials;
  const [logs, setLogs] = useState<Log[] | null>(null);
  const [projects, setProjects] = useState<string[]>([]);
  const [hosted, setHosted] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const reload = useCallback(async () => {
    if (section === "appearance") {
      return; // Appearance reads nothing from the node
    }
    try {
      const info = await api.info();
      setHosted(typeof info.hosted === "string");
      setProjects(info.teams.filter((team) => info.kinds?.[team] !== "organization"));
      const read = await Promise.allSettled(info.teams.map((team) => api.members(team)));
      setLogs(
        read.map((result, i) => {
          const team = info.teams[i] ?? "";
          return result.status === "fulfilled"
            ? { team, view: result.value }
            : { team, error: describe(result.reason, t) };
        }),
      );
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    }
  }, [api, section, t]);
  useEffect(() => {
    void reload();
  }, [reload]);
  // The person comes back from the Sign page or the terminal: show what changed.
  useRefetchOnFocus(api, reload);
  const views = logs?.flatMap((log) => ("view" in log ? [log.view] : [])) ?? [];
  const admin = views.some(isAdmin);
  // Every section but My account and Appearance, for a person who runs a team only.
  const allowed = !ADMIN_SECTIONS.includes(section) || admin;
  const Log = PER_LOG[section];
  const intro = INTROS[section];
  const perLog = Log !== undefined;
  return (
    <>
      <h1>{t(TITLES[section])}</h1>
      {intro !== undefined && <p className="intro">{t(intro)}</p>}
      <Message message={message} />
      {section === "appearance" && (
        <Appearance t={t} locale={props.chosenLocale ?? null} onLocale={props.onLocale ?? (() => undefined)} />
      )}
      {section !== "appearance" && logs === null && message === null && <p>{t("loading")}</p>}
      {section === "account" && <SignedInDevices api={api} locale={locale} t={t} />}
      {section === "account" && <AccountPassword api={api} t={t} />}
      {logs !== null && !allowed && (
        <p className="note" data-testid="admin-only">
          {t("settings.adminOnly")}
        </p>
      )}
      {perLog && logs !== null && logs.length === 0 && <NoTeam t={t} />}
      {Log !== undefined &&
        allowed &&
        logs?.map((log) =>
          "view" in log ? (
            <Log
              key={log.team}
              api={api}
              view={log.view}
              locale={locale}
              t={t}
              heading={logs.length > 1}
              navigate={navigate}
              reload={reload}
              credentials={credentials}
              hosted={hosted}
            />
          ) : (
            <section className="team-settings" data-team={log.team} data-testid="log-failed" key={log.team}>
              {logs.length > 1 && <h2 className="team-name">{logHeading(log.team, undefined, t)}</h2>}
              <Message message={{ text: t("settings.logFailed", { team: log.team, error: log.error }), kind: "error" }} />
            </section>
          ),
        )}
      {section === "organizations" && logs !== null && allowed && <Organizations api={api} t={t} />}
      {section === "setup" && logs !== null && allowed && <Setup views={views} api={api} t={t} navigate={navigate} />}
      {section === "integrations" && logs !== null && logs.length === 0 && <NoTeam t={t} />}
      {section === "integrations" && logs !== null && logs.length > 0 && (
        <>
          <ClickUpSettings api={api} teams={projects} t={t} navigate={navigate} />
          <ShortcutSettings api={api} teams={projects} t={t} navigate={navigate} />
        </>
      )}
    </>
  );
}
