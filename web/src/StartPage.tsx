// Get started (`/start`, P15.5): from an empty node to a first signed decision.
// The node reads each step from its config, drafts and core's projection
// (node/src/agatha_node/onboarding.py), so the page holds no progress of its
// own: a person who leaves and comes back lands on the step they were on.
// Every change is a person draft signed with a passkey on the Register or Sign
// page, which links back here (CLAUDE.md, invariant 4); what only a terminal
// can do (linking a checkout, starting an agent session) is shown as a command,
// and the page waits until the log shows it done. The organization and project
// forms are those of Settings → Organizations (OrganizationsPage.tsx).

import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import type { Api, NodeInfo, Onboarding, OnboardingStep, OnboardingStepName } from "./api";
import { type Creatable, NewInitiative, NewTask } from "./create";
import { type Feedback, Message, describe } from "./feedback";
import type { Locale, MessageKey, Translate } from "./i18n";
import { navigate } from "./nav";
import { OrganizationForm, ProjectForm } from "./OrganizationsPage";
import { useRefetchOnFocus } from "./refresh";
import { START_PATH, decisionPath } from "./routes";
import { Badge, Button } from "./ui";

const POLL_MS = 3000;
const BACK = `back=${encodeURIComponent(START_PATH)}`;
const TONES = { done: "ok", waiting: "signal", todo: "neutral" } as const;

/** A command for the terminal, whole and selectable, with a copy button. */
export function Command(props: { command: string; t: Translate }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    navigator.clipboard
      ?.writeText(props.command)
      .then(() => {
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1500);
      })
      .catch(() => undefined); // no clipboard: the command stays selectable
  };
  return (
    <div className="command" data-testid="command">
      <span className="hint">{props.t("start.command")}</span>
      <pre>
        <code>{props.command}</code>
      </pre>
      <Button onClick={copy}>{props.t(copied ? "start.copied" : "start.copy")}</Button>
    </div>
  );
}

// What the current step asks for: a form, a link to sign, or a command.
function StepBody(props: {
  step: OnboardingStep;
  api: Api;
  info: NodeInfo;
  locale: Locale;
  t: Translate;
  go: (url: string) => void;
}): ReactNode {
  const { step, api, info, locale, t, go } = props;
  const project = step.project ?? "";
  switch (step.step) {
    case "organization":
      if (step.state === "done") {
        return <p>{t("start.organization.done", { org: step.organization ?? "" })}</p>;
      }
      if (step.state === "waiting") {
        return (
          <>
            <p>{t("start.organization.waiting", { org: step.organization ?? "" })}</p>
            <a className="button primary" href={`/${step.page ?? "register"}?${BACK}`}>
              {t(step.page === "sign" ? "start.organization.sign" : "start.organization.register")}
            </a>
          </>
        );
      }
      return (
        <OrganizationForm
          api={api}
          info={info}
          t={t}
          idPrefix="start-org"
          testId="start-organization"
          onDrafted={(page) => go(`/${page}?${BACK}`)}
        />
      );
    case "project":
      if (step.state === "done") {
        return <p>{t("start.project.done", { project })}</p>;
      }
      if (step.state === "waiting") {
        return (
          <>
            <p>{t("start.project.waiting")}</p>
            <a className="button primary" href={`/${step.page ?? "sign"}?${BACK}`}>
              {t("start.project.continue")}
            </a>
          </>
        );
      }
      return (
        <ProjectForm
          api={api}
          org={step.organization ?? ""}
          t={t}
          idPrefix="start-project"
          testId="start-project"
          onDrafted={() => go(`/sign?${BACK}`)}
        />
      );
    case "repository":
      if (step.state === "done") {
        return <p>{t("start.repository.done", { linked: (step.linked ?? []).join(", ") })}</p>;
      }
      return (
        <>
          <p>{t("start.repository.intro", { repos: (step.repos ?? []).join(", ") })}</p>
          <Command command={`agatha repo link --team ${project} --repo ${step.repos?.[0] ?? "<host/owner/name>"}`} t={t} />
        </>
      );
    case "passkey":
      if (step.state === "done") {
        return <p>{t("start.passkey.done", { person: step.person ?? "", project })}</p>;
      }
      return (
        <>
          <p>{t("start.passkey.todo", { person: step.person ?? "", project })}</p>
          <a className="button primary" href="/settings">
            {t("start.passkey.settings")}
          </a>
        </>
      );
    case "session": {
      if (step.state === "done") {
        return <p>{t("start.session.done")}</p>;
      }
      const initiatives: Creatable[] = (step.initiatives ?? []).map((i) => ({ ...i, decisions: [] }));
      if (step.task === null || step.task === undefined) {
        return (
          <>
            <p>{t("start.session.noTask")}</p>
            {initiatives.length === 0 ? (
              <NewInitiative team={project} back={START_PATH} api={api} navigate={go} locale={locale} t={t} />
            ) : (
              <NewTask team={project} initiatives={initiatives} back={START_PATH} api={api} navigate={go} locale={locale} t={t} />
            )}
          </>
        );
      }
      return (
        <>
          <p>{t("start.session.intro")}</p>
          <Command command={`agatha session start --team ${project} --task ${step.task}`} t={t} />
          <p className="muted" role="status">
            {t("start.session.waiting")}
          </p>
        </>
      );
    }
    case "decision": {
      if (step.state === "done") {
        return <p>{t("start.decision.done")}</p>;
      }
      const [first] = step.proposed ?? [];
      return (
        <>
          <p>{t("start.decision.intro")}</p>
          {first !== undefined && (
            <>
              <p>{t("start.decision.waiting", { count: step.proposed?.length ?? 0 })}</p>
              <a className="button primary" href={decisionPath(project, first)}>
                {t("start.decision.open")}
              </a>
            </>
          )}
        </>
      );
    }
  }
}

const TITLES: Record<OnboardingStepName, MessageKey> = {
  organization: "start.organization.title",
  project: "start.project.title",
  repository: "start.repository.title",
  passkey: "start.passkey.title",
  session: "start.session.title",
  decision: "start.decision.title",
};

const INTROS: Partial<Record<OnboardingStepName, MessageKey>> = {
  organization: "start.organization.intro",
  project: "start.project.intro",
  passkey: "start.passkey.intro",
};

export function StartPage(props: {
  api: Api;
  locale: Locale;
  t: Translate;
  navigate?: (url: string) => void;
  pollMs?: number;
}) {
  const { api, locale, t } = props;
  const go = props.navigate ?? navigate;
  const pollMs = props.pollMs ?? POLL_MS;
  const [state, setState] = useState<{ onboarding: Onboarding; info: NodeInfo } | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  // Polls, the first read and a refresh may overlap: only the latest one shows.
  const latest = useRef(0);
  const load = useCallback(async () => {
    const mine = ++latest.current;
    try {
      const [onboarding, info] = await Promise.all([api.onboarding(), api.info()]);
      if (mine !== latest.current) {
        return;
      }
      setState({ onboarding, info });
      setMessage(null);
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    }
  }, [api, t]);
  const current = state?.onboarding.current ?? null;
  useEffect(() => {
    void load();
  }, [load]);
  useRefetchOnFocus(api, load);
  // Steps done in a terminal or by an agent show up in the log: watch for them.
  useEffect(() => {
    if (pollMs <= 0 || current === null) {
      return;
    }
    const timer = window.setInterval(() => {
      api.forget("/api/onboarding", "/api"); // a poll asks the node, not the cache
      void load();
    }, pollMs);
    return () => window.clearInterval(timer);
  }, [api, load, pollMs, current]);
  if (state === null) {
    return message === null ? <p>{t("loading")}</p> : <Message message={message} />;
  }
  const { onboarding, info } = state;
  if (onboarding.hosted) {
    return (
      <>
        <h1>{t("start.title")}</h1>
        <p className="intro" data-testid="start-hosted">
          {t("start.hosted")}
        </p>
      </>
    );
  }
  const total = onboarding.steps.length;
  const at = onboarding.steps.findIndex((s) => s.step === current);
  return (
    <>
      <h1>{t("start.title")}</h1>
      <p className="intro">{t("start.intro")}</p>
      <Message message={message} />
      {current === null ? (
        <p className="done" data-testid="start-finished">
          {t("start.finished")}
        </p>
      ) : (
        <p className="muted" data-testid="start-progress">
          {t("start.progress", { n: at + 1, total })}
        </p>
      )}
      <ol className="onboarding" data-testid="start-steps">
        {onboarding.steps.map((step) => {
          const here = step.step === current;
          const intro = INTROS[step.step];
          return (
            <li
              key={step.step}
              className="draft"
              data-testid="start-step"
              data-step={step.step}
              data-state={step.state}
              aria-current={here ? "step" : undefined}
            >
              <header>
                <h2>{t(TITLES[step.step])}</h2>
                <Badge tone={TONES[step.state]}>{t(`start.state.${step.state}`)}</Badge>
                {here && <span className="tag">{t("start.here")}</span>}
              </header>
              {here && intro !== undefined && step.state === "todo" && <p className="muted">{t(intro)}</p>}
              {(here || step.state === "done") && (
                <StepBody step={step} api={api} info={info} locale={locale} t={t} go={go} />
              )}
            </li>
          );
        })}
      </ol>
    </>
  );
}
