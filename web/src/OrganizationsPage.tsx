// The organizations of a local node (docs/specs/08-organizations-and-projects.md;
// docs/decisions/0147): create one, and create a project of one, as a new log or
// an existing team log on this node. Both are drafts the person signs with a
// passkey on the Register or Sign page (CLAUDE.md, invariant 4); the node serves
// them through node/src/agatha_node/organizations.py. A section of Settings for
// admins (P15.21): the organizations and their projects first, each form behind
// the button that asks for it. The forms are the ones Get started shows
// (StartPage.tsx): the founder is the signed-in person, not a field to type.

import { type FormEvent, type ReactNode, useCallback, useEffect, useState } from "react";

import type { Api, NodeInfo } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import type { Translate } from "./i18n";
import { Button, EmptyState, Field } from "./ui";

const ORG_PREFIX = "org_";

export function lines(text: string): string[] {
  return text
    .split(/[\n,]+/)
    .map((l) => l.trim())
    .filter((l) => l !== "");
}

// The persons this node acts as, one per log; usually one person.
function persons(info: NodeInfo): string[] {
  return [...new Set(Object.values(info.persons))];
}

// The founder: the signed-in person, shown and not typed. A node with no log yet
// knows no person (the first run), so there the id is asked; a node acting as
// several persons offers them.
function Founder(props: { id: string; info: NodeInfo; person: string; t: Translate; onPerson: (person: string) => void }) {
  const { id, t } = props;
  const known = persons(props.info);
  if (known.length === 1) {
    return (
      <p className="muted" data-testid="org-founder">
        {t("org.founder", { person: props.person })}
      </p>
    );
  }
  return (
    <Field id={id} label={t("org.person")}>
      {known.length === 0 ? (
        <input id={id} value={props.person} required onChange={(e) => props.onPerson(e.target.value)} />
      ) : (
        <select id={id} value={props.person} onChange={(e) => props.onPerson(e.target.value)}>
          {known.map((person) => (
            <option key={person} value={person}>
              {person}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

/** A new organization: its name, its id (following the name until typed), the
 * founder and the empty repository of its log. `onDrafted` gets the page that
 * signs its creation (`register` or `sign`). */
export function OrganizationForm(props: {
  api: Api;
  info: NodeInfo;
  t: Translate;
  idPrefix: string;
  testId: string;
  onDrafted: (page: string, organization: string) => void;
  children?: ReactNode;
}) {
  const { api, idPrefix, t } = props;
  const [name, setName] = useState("");
  const [organization, setOrganization] = useState("");
  const [person, setPerson] = useState(persons(props.info)[0] ?? "p_");
  const [remote, setRemote] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<Feedback | null>(null);
  const id = organization || `${ORG_PREFIX}${name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "")}`;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    api
      .createOrganization({ organization: id, name: name.trim(), person: person.trim(), log_remote: remote.trim() })
      .then((made) => props.onDrafted(made.page, id))
      .catch((error: unknown) => setMessage({ text: describe(error, t), kind: "error" }))
      .finally(() => setBusy(false));
  };
  return (
    <form className="create" data-testid={props.testId} id={props.testId} onSubmit={submit}>
      <Field id={`${idPrefix}-name`} label={t("org.name")}>
        <input id={`${idPrefix}-name`} value={name} required onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field id={`${idPrefix}-id`} label={t("org.id")}>
        <input id={`${idPrefix}-id`} value={id} required onChange={(e) => setOrganization(e.target.value)} />
      </Field>
      <Founder id={`${idPrefix}-person`} info={props.info} person={person} t={t} onPerson={setPerson} />
      <Field id={`${idPrefix}-remote`} label={t("org.logRemote")}>
        <input id={`${idPrefix}-remote`} value={remote} required onChange={(e) => setRemote(e.target.value)} />
      </Field>
      <Button type="submit" variant="primary" disabled={busy}>
        {t("org.submit")}
      </Button>
      <Message message={message} />
      {props.children}
    </form>
  );
}

/** A new project of `org`: its name, its repositories, and a new log (an
 * optional id and an empty repository) or, where `teams` lists any, an existing
 * team log on this node. `onDrafted` gets how many drafts wait to be signed. */
export function ProjectForm(props: {
  api: Api;
  org: string;
  t: Translate;
  idPrefix: string;
  testId: string;
  // The team logs that belong to no organization yet; none offers no choice.
  teams?: string[];
  onDrafted: (count: number) => void;
  children?: ReactNode;
}) {
  const { api, org, idPrefix, t } = props;
  const teams = props.teams ?? [];
  const [name, setName] = useState("");
  const [project, setProject] = useState("");
  const [repos, setRepos] = useState("");
  const [existing, setExisting] = useState(false);
  const [remote, setRemote] = useState("");
  const [team, setTeam] = useState(teams[0] ?? "");
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    const where = existing ? { team } : { log_remote: remote.trim(), ...(project.trim() === "" ? {} : { project: project.trim() }) };
    api
      .createProject(org, { name: name.trim(), repos: lines(repos), ...where })
      .then((made) => props.onDrafted(made.length))
      .catch((error: unknown) => setMessage({ text: describe(error, t), kind: "error" }))
      .finally(() => setBusy(false));
  };
  return (
    <form className="create" data-testid={props.testId} id={`${props.testId}-${org}`} onSubmit={submit}>
      <Field id={`${idPrefix}-name`} label={t("project.name")}>
        <input id={`${idPrefix}-name`} value={name} required onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field id={`${idPrefix}-repos`} label={t("project.repos")}>
        <textarea id={`${idPrefix}-repos`} value={repos} required rows={2} onChange={(e) => setRepos(e.target.value)} />
      </Field>
      {props.teams !== undefined && (
        <>
          <label>
            <input type="radio" name={`${idPrefix}-log`} checked={!existing} onChange={() => setExisting(false)} />
            {t("project.newLog")}
          </label>
          <label>
            <input
              type="radio"
              name={`${idPrefix}-log`}
              checked={existing}
              disabled={teams.length === 0}
              onChange={() => setExisting(true)}
            />
            {t("project.existing")}
          </label>
        </>
      )}
      {existing ? (
        <Field id={`${idPrefix}-team`} label={t("project.team")}>
          <select id={`${idPrefix}-team`} value={team} onChange={(e) => setTeam(e.target.value)}>
            {teams.map((name) => (
              <option key={name} value={name}>
                {name}
              </option>
            ))}
          </select>
        </Field>
      ) : (
        <>
          <Field id={`${idPrefix}-id`} label={t("project.id")}>
            <input id={`${idPrefix}-id`} value={project} onChange={(e) => setProject(e.target.value)} />
          </Field>
          <Field id={`${idPrefix}-remote`} label={t("project.logRemote")}>
            <input id={`${idPrefix}-remote`} value={remote} required onChange={(e) => setRemote(e.target.value)} />
          </Field>
        </>
      )}
      <Button type="submit" variant="primary" disabled={busy}>
        {t("project.submit")}
      </Button>
      <Message message={message} />
      {props.children}
    </form>
  );
}

// A form shown once the person asks for it, by a button that names what it makes.
function Opens(props: { label: string; controls: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button aria-expanded={open} aria-controls={props.controls} onClick={() => setOpen(!open)}>
        {props.label}
      </Button>
      {open && props.children}
    </>
  );
}

function NewOrganization(props: { api: Api; info: NodeInfo; t: Translate }) {
  const { t } = props;
  const [drafted, setDrafted] = useState<{ page: string; organization: string } | null>(null);
  return (
    <OrganizationForm
      api={props.api}
      info={props.info}
      t={t}
      idPrefix="new-org"
      testId="new-organization"
      onDrafted={(page, organization) => setDrafted({ page, organization })}
    >
      {drafted !== null && (
        <>
          <Message message={{ text: t("org.drafted", { org: drafted.organization }), kind: "ok" }} />
          <a className="button primary" href={`/${drafted.page}`}>
            {t("org.continue")}
          </a>
        </>
      )}
    </OrganizationForm>
  );
}

function NewProject(props: { api: Api; org: string; teams: string[]; t: Translate }) {
  const { t } = props;
  const [drafted, setDrafted] = useState<number | null>(null);
  return (
    <ProjectForm
      api={props.api}
      org={props.org}
      teams={props.teams}
      t={t}
      idPrefix={`new-project-${props.org}`}
      testId="new-project"
      onDrafted={setDrafted}
    >
      {drafted !== null && (
        <>
          <Message message={{ text: t("project.drafted", { count: drafted }), kind: "ok" }} />
          <a className="button primary" href="/sign">
            {t("org.continue")}
          </a>
        </>
      )}
    </ProjectForm>
  );
}

/** The Organizations section of Settings: the organizations of this node and
 * their projects, creating either. A hosted node creates none. */
export function Organizations(props: { api: Api; t: Translate }) {
  const { api, t } = props;
  const [info, setInfo] = useState<NodeInfo | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const load = useCallback(() => {
    api
      .info()
      .then(setInfo)
      .catch((error: unknown) => setMessage({ text: describe(error, t), kind: "error" }));
  }, [api, t]);
  useEffect(load, [load]);
  if (info === null) {
    return <Message message={message} />;
  }
  if (typeof info.hosted === "string") {
    return (
      <p className="note" data-testid="org-hosted">
        {t("org.hosted")}
      </p>
    );
  }
  const organizations = info.organizations ?? {};
  // The team logs that belong to no organization yet: candidates for a project.
  const inOrganizations = new Set(Object.values(organizations).flat());
  const loose = info.teams.filter((name) => !name.startsWith(ORG_PREFIX) && !inOrganizations.has(name));
  const orgs = Object.keys(organizations).filter((name) => info.teams.includes(name));
  return (
    <>
      <Message message={message} />
      {orgs.length === 0 && (
        <EmptyState testId="org-none" next={t("empty.orgNext")}>
          {t("org.none")}
        </EmptyState>
      )}
      {orgs.map((org) => (
        <section key={org} className="draft" data-testid="organization">
          <h2>{org}</h2>
          <p>{t("org.projects", { org, logs: (organizations[org] ?? []).filter((l) => l !== org).join(", ") || "—" })}</p>
          <Opens label={t("project.create", { org })} controls={`new-project-${org}`}>
            <NewProject api={api} org={org} teams={loose} t={t} />
          </Opens>
        </section>
      ))}
      <Opens label={t("org.create")} controls="new-organization">
        <NewOrganization api={api} info={info} t={t} />
      </Opens>
    </>
  );
}
