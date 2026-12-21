// The Decision view (docs/specs/06-web-queues-connectors-report.md): one
// decision with its alternatives, the choice in force, the chain of decisions
// that replaced one another, its history, anchors (a file or symbol linked to its
// History), its rule (version, in force or not) and the gates that list it
// (trusted evaluators, results, latest
// evaluations with the rule's violations linked to file and line, disputes), and
// the tasks of its initiative linked to their Task views, as the node serves it
// from core's projection (node/src/agatha_node/decisions.py). With them
// (decision 0121): its rationale with who wrote it (rendered safely, decrypted
// by the node only for this person), and its implementation as core computes it
// (pending, in progress, done) with the tasks that implement it and their states. The page computes
// no state: what the person may sign on it (`actions`), the chain and the
// decisions that may replace it come from core. Acting makes person drafts that
// the person signs on the Sign page with the passkey (CLAUDE.md, invariant 4).
// A decision in force is superseded by a new decision (decision 0064): one
// already proposed, or one the person proposes here, which keeps its rules. A
// decision carries one rule whatever the choice, or rules on its alternatives,
// each shown under its alternative (spec section 8, "Rules"). A signed decision
// offers "Return to this decision" to a person who may sign a return
// (ReturnToDecision.tsx; record 0196).

import { type FormEvent, useCallback, useEffect, useState } from "react";

import { AnchorList } from "./anchors";
import type { Api, ChainDecision, DecisionStep, DecisionView, RuleVersion } from "./api";
import { Authored } from "./brief";
import { shortTitle } from "./decisionMap";
import { type Feedback, Message, describe } from "./feedback";
import { AlternativeRule, Dispute, Evaluation, TargetLink, resultText, ruleText } from "./gates";
import { type Locale, type Translate, fieldLabel, stateTitle, stepTitle, taskStateTitle } from "./i18n";
import { type Alternative, alternatives, rulesOnAlternatives } from "./items";
import { type Names, actorCode, actorName, keyName, useNames } from "./names";
import { navigate as goTo } from "./nav";
import { alternativeTitle, choiceIndex, formatTime, scopeName, shortId } from "./present";
import { useRefetchOnFocus } from "./refresh";
import { ReturnSection } from "./ReturnToDecision";
import { decisionOnMapPath, decisionPath, signPath, taskPath } from "./routes";
import { implementationTitle } from "./tasks";
import { Button, TechnicalDetails } from "./ui";
import type { Credentials } from "./webauthn";

// Draft an action; the Sign page links back to `back` (this decision by default).
type Act = (type: string, data: Record<string, unknown>, back?: string) => void;
// Draft a new proposal, then the supersession of this decision by it.
type Propose = (proposal: Record<string, unknown>) => void;

function stepAnchor(id: string): string {
  return `step-${shortId(id)}`;
}

// A new decision to replace this one: its subject, alternatives and rules start as
// this one's. Its own rule is carried as is; a rule on an alternative is carried by
// the line that keeps that alternative's title, and the others are plain titles.
function NewDecision(props: { view: DecisionView; options: Alternative[]; t: Translate; busy: boolean; propose: Propose }) {
  const { view, options, t, busy, propose } = props;
  const [subject, setSubject] = useState(view.decision.subject);
  const [lines, setLines] = useState(options.map((a) => a.title).join("\n"));
  const [recommended, setRecommended] = useState(Math.max(0, options.findIndex((a) => a.recommended)));
  const titles = lines
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line !== "");
  const chosen = Math.min(recommended, Math.max(0, titles.length - 1));
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const proposal: Record<string, unknown> = {
      subject: subject.trim(),
      alternatives: titles.map((title) => {
        const rule = options.find((a) => a.title.trim() === title)?.rule;
        return rule === undefined ? title : { title, rule };
      }),
      recommended: chosen,
      scope: view.decision.scope,
      anchors: view.anchors,
    };
    if (view.rule !== null) {
      proposal.rule = view.rule;
    }
    propose(proposal);
  };
  return (
    <form className="supersede" data-testid="supersede-new" onSubmit={submit}>
      <h3>{t("decision.supersedeNew")}</h3>
      <p className="muted">{t("decision.supersedeNewNote")}</p>
      {view.rule !== null && (
        <p className="muted" data-testid="carried-rules">
          {t("decision.newRule", { rule: ruleText(view.rule) })}
        </p>
      )}
      {rulesOnAlternatives(options) && (
        <p className="muted" data-testid="carried-rules">
          {t("decision.newAlternativeRules")}
        </p>
      )}
      <label>
        {t("decision.newSubject")}
        <input type="text" value={subject} onChange={(e) => setSubject(e.target.value)} />
      </label>
      <label>
        {t("decision.newAlternatives")}
        <textarea rows={Math.max(2, titles.length)} value={lines} onChange={(e) => setLines(e.target.value)} />
      </label>
      <label>
        {t("decision.newRecommended")}
        <select value={chosen} onChange={(e) => setRecommended(Number(e.target.value))}>
          {titles.map((title, index) => (
            <option key={index} value={index}>
              {title}
            </option>
          ))}
        </select>
      </label>
      <Button type="submit" variant="primary" disabled={busy || subject.trim() === "" || titles.length === 0}>
        {t("decision.proposeAndSupersede")}
      </Button>
    </form>
  );
}

function Supersede(props: {
  view: DecisionView;
  team: string;
  options: Alternative[];
  t: Translate;
  busy: boolean;
  act: Act;
  propose: Propose;
}) {
  const { view, team, t, busy, act } = props;
  return (
    <>
      <NewDecision view={view} options={props.options} t={t} busy={busy} propose={props.propose} />
      {view.replacements.length > 0 && (
        <div className="supersede" data-testid="supersede-existing">
          <p className="muted">{t("decision.supersedeExisting")}</p>
          {view.replacements.map((r) => (
            <Button
              key={r.id}
             
              disabled={busy}
              onClick={() => act("decision.superseded", { original: view.id, by: r.id }, decisionPath(team, r.id))}
            >
              {t("decision.supersede", { title: r.subject })}
            </Button>
          ))}
        </div>
      )}
    </>
  );
}

function Actions(props: {
  view: DecisionView;
  team: string;
  options: Alternative[];
  back: string;
  t: Translate;
  busy: boolean;
  act: Act;
  propose: Propose;
}) {
  const { view, options, back, t, busy, act } = props;
  const { decision } = view;
  const [waiting] = view.drafts;
  if (waiting !== undefined) {
    return (
      <p className="note">
        {t("inbox.waiting", { short: waiting.short })} <a href={signPath(waiting.short, back)}>{t("inbox.signWaiting")}</a>
      </p>
    );
  }
  if (view.actions.includes("decision.signed")) {
    const reject = () => {
      if (window.confirm(t("inbox.confirmReject", { subject: decision.subject }))) {
        act("decision.rejected", { proposal: view.id });
      }
    };
    return (
      <>
        {options.map((a) => (
          <button
            key={String(a.choice)}
            type="button"
            className={a.recommended ? "primary" : undefined}
            disabled={busy}
            onClick={() => act("decision.signed", { proposal: view.id, choice: a.choice })}
          >
            {t(a.recommended ? "inbox.signRecommended" : "inbox.sign", { title: a.title })}
          </button>
        ))}
        {view.actions.includes("decision.rejected") && (
          <Button disabled={busy} onClick={reject}>
            {t("inbox.reject")}
          </Button>
        )}
      </>
    );
  }
  if (view.actions.includes("decision.superseded")) {
    return (
      <>
        {decision.state === "conflicted" && (
          <p className="note" data-testid="conflicted">
            {t("decision.conflicted")}
          </p>
        )}
        <Supersede {...props} />
      </>
    );
  }
  if (decision.state === "conflicted" && !view.resolution) {
    return (
      <p className="note" data-testid="conflicted">
        {t("decision.conflictedRejection")}
      </p>
    );
  }
  if (decision.state === "conflicted") {
    return (
      <>
        <p className="note" data-testid="conflicted">
          {t("decision.conflicted")}
        </p>
        <p className="note">{t("decision.notDecider")}</p>
      </>
    );
  }
  return decision.state === "rejected" || decision.state === "superseded" ? null : (
    <p className="note">{t("decision.notDecider")}</p>
  );
}

// A link to another decision: its short title, the full subject on hover.
function DecisionLink(props: { team: string; decision: ChainDecision | undefined; id: string; t: Translate }) {
  const subject = props.decision?.subject;
  return (
    <a href={decisionPath(props.team, props.id)} title={subject}>
      {subject === undefined ? props.t("names.aDecision") : shortTitle(subject)}
    </a>
  );
}

// The decisions supersessions link to this one, oldest first, with the one in force marked.
function Chain(props: { view: DecisionView; team: string; locale: Locale; t: Translate }) {
  const { view, team, locale, t } = props;
  if (view.chain.length < 2) {
    return null;
  }
  return (
    <section className="draft">
      <h2>{t("decision.chain")}</h2>
      <ol className="chain">
        {view.chain.map((d) => {
          const current = d.id === view.id;
          const choice = d.choice === undefined ? null : alternativeTitle(d.choice, d.alternatives);
          return (
            <li
              key={d.id}
              data-testid="chain-decision"
              data-state={d.state}
              data-current={current ? "true" : undefined}
              className={d.state === "signed" ? "in-force" : undefined}
            >
              {current ? (
                <strong title={d.subject}>{shortTitle(d.subject)}</strong>
              ) : (
                <a href={decisionPath(team, d.id)} title={d.subject}>
                  {shortTitle(d.subject)}
                </a>
              )}{" "}
              <span className="state" data-state={d.state}>
                {stateTitle(locale, d.state)}
              </span>
              {choice !== null && <span className="choice">{choice}</span>}
              {d.state === "signed" && <span className="tag in-force">{t("decision.inForce")}</span>}
              {current && <span className="muted"> · {t("decision.thisOne")}</span>}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

// Where this decision stands in its chain: replaced, about to be, or replacing others once signed.
function ChainNote(props: { view: DecisionView; team: string; t: Translate }) {
  const { view, team, t } = props;
  const { decision } = view;
  const find = (id: string) => view.chain.find((d) => d.id === id);
  if (decision.state === "superseded" && decision.superseded_by !== undefined) {
    return (
      <p className="note" data-testid="superseded">
        {t("decision.supersededNote")}{" "}
        <DecisionLink team={team} id={decision.superseded_by} decision={find(decision.superseded_by)} t={t} />
      </p>
    );
  }
  if (decision.pending_by !== undefined) {
    return (
      <p className="note" data-testid="pending">
        {t("decision.pendingBy")}{" "}
        <DecisionLink team={team} id={decision.pending_by} decision={find(decision.pending_by)} t={t} />
      </p>
    );
  }
  if (decision.state === "proposed" && decision.replaces.length > 0) {
    return (
      <p className="note" data-testid="replaces">
        {t("decision.replacesNote")}{" "}
        {decision.replaces.map((id, i) => (
          <span key={id}>
            {i > 0 && ", "}
            <DecisionLink team={team} id={id} decision={find(id)} t={t} />
          </span>
        ))}
      </p>
    );
  }
  return null;
}

// Steps a supersession follows or that follow it, by their titles, linked on this page.
function Links(props: { ids: string[]; label: string; testId: string; view: DecisionView; locale: Locale; t: Translate }) {
  const { view, locale, t } = props;
  if (props.ids.length === 0) {
    return null;
  }
  return (
    <p className="links" data-testid={props.testId}>
      <span className="muted">{props.label}</span>{" "}
      {props.ids.map((id, i) => {
        const step = view.steps.find((s) => s.id === id);
        return (
          <span key={id}>
            {i > 0 && ", "}
            <a href={`#${stepAnchor(id)}`}>{step === undefined ? t("names.earlierStep") : stepTitle(locale, step.type)}</a>
          </span>
        );
      })}
    </p>
  );
}

function Step(props: {
  step: DecisionStep;
  options: Alternative[];
  view: DecisionView;
  team: string;
  names: Names;
  locale: Locale;
  t: Translate;
}) {
  const { step, options, view, team, names, locale, t } = props;
  const index = step.choice === undefined ? null : choiceIndex(step.choice, view.decision.alternatives);
  const title = index === null ? null : (options[index]?.title ?? null);
  return (
    <li id={stepAnchor(step.id)} data-testid="step" data-type={step.type}>
      <p className="step-head">
        <strong>{t("names.did", { what: stepTitle(locale, step.type), who: actorName(step.actor, names, t) })}</strong>
        {title !== null && <span className="choice">{title}</span>}
      </p>
      <p className="muted">
        <time>{formatTime(step.ms, locale)}</time>
      </p>
      {step.by !== undefined && (
        <p className="links" data-testid="by">
          <span className="muted">{t("decision.replacedBy")}</span>{" "}
          <a href={decisionPath(team, step.by)} title={step.by_subject}>
            {step.by_subject === undefined ? t("names.aDecision") : shortTitle(step.by_subject)}
          </a>
        </p>
      )}
      <Links ids={step.supersedes} label={t("decision.supersedes")} testId="supersedes" view={view} locale={locale} t={t} />
      <Links ids={step.superseded_by} label={t("decision.supersededBy")} testId="superseded-by" view={view} locale={locale} t={t} />
      <TechnicalDetails
        rows={[
          { label: t("technical.event"), value: step.id },
          { label: t("technical.actor"), value: actorCode(step.actor) },
          step.by === undefined ? null : { label: t("technical.decision"), value: step.by },
        ]}
        t={t}
      />
    </li>
  );
}

// Whether the rule version is in force, retired, or why not.
function RuleState(props: { view: DecisionView; version: RuleVersion; onAlternatives: boolean; locale: Locale; t: Translate }) {
  const { view, version, locale, t } = props;
  if (version.retired_by !== undefined) {
    return (
      <span className="tag" data-testid="rule-retired" title={version.retired_by}>
        {t("decision.retired")}
      </span>
    );
  }
  if (version.in_force) {
    return (
      <span className="tag in-force" data-testid="rule-in-force">
        {t("decision.inForce")}
      </span>
    );
  }
  const chosenWithout = props.onAlternatives && version.rule === undefined && view.decision.choice !== undefined;
  return (
    <span data-testid="rule-not-in-force">
      {chosenWithout
        ? t("decision.chosenNoRule")
        : t("decision.ruleNotInForce", { state: stateTitle(locale, view.decision.state).toLowerCase() })}
    </span>
  );
}

// The rule the proposal carries, or, with rules on its alternatives, the signed
// alternative's; its version (the proposal's id) and whether it is in force.
function Rule(props: { view: DecisionView; options: Alternative[]; locale: Locale; t: Translate }) {
  const { view, locale, t } = props;
  const onAlternatives = view.rule === null && rulesOnAlternatives(props.options);
  if (view.rule === null && !onAlternatives) {
    return <p className="muted">{t("decision.noRule")}</p>;
  }
  const version = view.rule_version;
  const rule = view.rule ?? version?.rule;
  return (
    <div className="rule" data-testid="rule">
      {onAlternatives && (
        <p className="muted" data-testid="rules-on-alternatives">
          {t("decision.rulesOnAlternatives")}
        </p>
      )}
      {rule !== undefined && <p>{t("decision.carriesRule")}</p>}
      {version !== null && (
        <p className="muted">
          <RuleState view={view} version={version} onAlternatives={onAlternatives} locale={locale} t={t} />
        </p>
      )}
      <TechnicalDetails
        rows={[
          rule === undefined ? null : { label: t("technical.rule"), value: ruleText(rule) },
          version === null ? null : { label: t("technical.ruleVersion"), value: version.version },
        ]}
        t={t}
      />
    </div>
  );
}

// The gates that list this decision's rule: their trusted evaluators, latest result
// per target, the latest evaluations that enforced this rule (the node keeps those
// whose rule_versions include it) with its violations, and disputes.
function Gates(props: { view: DecisionView; team: string; names: Names; locale: Locale; t: Translate }) {
  const { view, team, names, locale, t } = props;
  const gates = Object.entries(view.gates);
  if (gates.length === 0) {
    return <p className="muted">{t("decision.noGates")}</p>;
  }
  return (
    <ul className="gates">
      {gates.map(([gateId, gate]) => {
        const results = Object.entries(gate.results);
        const name = t("names.gate", { point: gate.point });
        const evaluators = gate.evaluators ?? [];
        return (
          <li key={gateId} data-testid="gate" data-gate={shortId(gateId)}>
            <span>{gate.strict ? `${name} · ${t("decision.strict")}` : name}</span>
            <p className="muted" data-testid="evaluators">
              {evaluators.length === 0
                ? t("gate.noEvaluators")
                : t("gate.evaluators", { keys: evaluators.map((k) => keyName(k, view.keys, names, t)).join(", ") })}
            </p>
            <TechnicalDetails
              rows={[
                { label: t("technical.gate"), value: gateId },
                { label: t("technical.evaluators"), value: evaluators.join(", ") },
              ]}
              t={t}
            />
            {results.length === 0 ? (
              <p className="muted">{t("decision.notEvaluated")}</p>
            ) : (
              <ul>
                {results.map(([target, r]) => (
                  <li key={target} data-testid="gate-result">
                    <TargetLink target={target} team={team} titles={view.targets} t={t} />
                    {`: ${resultText(r.result, t)}`}
                  </li>
                ))}
              </ul>
            )}
            {gate.evaluations.length > 0 && (
              <>
                <h4>{t("gate.evaluations")}</h4>
                <ol className="steps">
                  {gate.evaluations.map((e) => (
                    <Evaluation
                      key={e.id}
                      evaluation={e}
                      team={team}
                      keys={view.keys}
                      names={names}
                      titles={view.targets}
                      locale={locale}
                      t={t}
                    />
                  ))}
                </ol>
              </>
            )}
            {gate.disputes.length > 0 && (
              <>
                <h4>{t("gate.disputes")}</h4>
                {gate.disputes.map((d) => (
                  <Dispute
                    key={d.events.map((e) => e.id).join(",")}
                    dispute={d}
                    evaluators={evaluators}
                    team={team}
                    keys={view.keys}
                    names={names}
                    titles={view.targets}
                    locale={locale}
                    t={t}
                  />
                ))}
              </>
            )}
          </li>
        );
      })}
    </ul>
  );
}

// Core's `implementation` of the decision and the tasks whose `implements` names it.
function Implementation(props: { view: DecisionView; team: string; locale: Locale; t: Translate }) {
  const { view, team, locale, t } = props;
  const state = view.decision.implementation;
  return (
    <section className="draft" data-testid="implementation-section">
      <header className="decision-head">
        <h2>{t("decision.implementation")}</h2>
        {state !== undefined && (
          <span className="state" data-testid="implementation" data-state={state}>
            {implementationTitle(state, t)}
          </span>
        )}
      </header>
      {view.implemented_by.length === 0 ? (
        <p className="muted">{t("decision.noImplementers")}</p>
      ) : (
        <>
          <h3 className="sub">{t("decision.implementedBy")}</h3>
          <ul data-testid="implemented-by">
            {view.implemented_by.map((task) => (
              <li key={task.id} data-state={task.state}>
                <a href={taskPath(team, task.id)}>{task.title}</a>{" "}
                <span className="state" data-state={task.state}>
                  {taskStateTitle(locale, task.state)}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

function Decision(props: {
  api: Api;
  view: DecisionView;
  team: string;
  locale: Locale;
  t: Translate;
  names: Names;
  busy: boolean;
  act: Act;
  propose: Propose;
  onSigned: () => void;
  credentials?: Credentials;
}) {
  const { view, team, names, locale, t } = props;
  const { decision } = view;
  const options = alternatives(decision);
  const onAlternatives = rulesOnAlternatives(options);
  const chosen = choiceIndex(decision.choice, decision.alternatives);
  // A superseded decision keeps its choice, no longer in force.
  const chosenTag = decision.state === "signed" ? "decision.inForce" : "decision.chosen";
  const proposed: DecisionStep = {
    id: view.id,
    type: "decision.proposed",
    actor: view.proposed.actor,
    ms: view.proposed.ms,
    supersedes: [],
    superseded_by: [],
  };
  return (
    <article className="decision" data-state={decision.state}>
      {/* Subjects run to paragraphs: the short title heads the page, the full
          subject follows it (docs/decisions/0200). */}
      <header className="decision-head">
        <h1>{shortTitle(decision.subject)}</h1>
        <span className="state" data-testid="state" data-state={decision.state}>
          {stateTitle(locale, decision.state)}
        </span>
      </header>
      {shortTitle(decision.subject) !== decision.subject && (
        <p className="decision-subject" data-testid="decision-subject">
          {decision.subject}
        </p>
      )}
      <p className="decision-map-link">
        <a href={decisionOnMapPath(team, view.id)}>{t("decision.onMap")}</a>
      </p>
      <dl>
        <div className="row">
          <dt>{fieldLabel(locale, "scope")}</dt>
          <dd>{scopeName(decision.scope, view.scope_title, t("scope.team"), t("names.anInitiative"))}</dd>
        </div>
        <div className="row">
          <dt>{fieldLabel(locale, "proposed_by")}</dt>
          <dd>{actorName(decision.proposed_by, names, t)}</dd>
        </div>
      </dl>
      <TechnicalDetails
        rows={[
          { label: t("technical.decision"), value: view.id },
          { label: t("technical.actor"), value: actorCode(decision.proposed_by) },
          decision.scope === "team" ? null : { label: t("technical.initiative"), value: decision.scope },
        ]}
        t={t}
      />
      <ChainNote view={view} team={team} t={t} />
      <Chain view={view} team={team} locale={locale} t={t} />
      <section className="draft">
        <h2>{t("decision.alternatives")}</h2>
        <ul className="alternatives">
          {options.map((a, index) => (
            <li key={String(a.choice)} data-testid="alternative" className={index === chosen ? "chosen" : undefined}>
              <span>{a.title}</span>
              {a.recommended && <span className="tag">{t("decision.recommended")}</span>}
              {index === chosen && <span className="tag in-force">{t(chosenTag)}</span>}
              <AlternativeRule alternative={a} onAlternatives={onAlternatives} t={t} />
            </li>
          ))}
        </ul>
        <footer>
          <Actions
            view={view}
            team={team}
            options={options}
            back={decisionPath(team, view.id)}
            t={t}
            busy={props.busy}
            act={props.act}
            propose={props.propose}
          />
        </footer>
      </section>
      <section className="draft" data-testid="rationale-section">
        <h2>{t("rationale.title")}</h2>
        <Authored text={view.rationale} none={t("rationale.none")} testId="rationale" locale={locale} t={t} names={names} />
      </section>
      <Implementation view={view} team={team} locale={locale} t={t} />
      {(decision.state === "signed" || decision.state === "superseded") && (
        <ReturnSection
          api={props.api}
          team={team}
          decision={view.id}
          level={2}
          className="draft return-section"
          onSigned={props.onSigned}
          credentials={props.credentials}
          locale={locale}
          t={t}
        />
      )}
      <section className="draft">
        <h2>{t("decision.history")}</h2>
        <ol className="steps">
          <Step step={proposed} options={options} view={view} team={team} names={names} locale={locale} t={t} />
          {view.steps.map((step) => (
            <Step key={step.id} step={step} options={options} view={view} team={team} names={names} locale={locale} t={t} />
          ))}
        </ol>
      </section>
      <section className="draft refs">
        <h3>{t("inbox.anchors")}</h3>
        <AnchorList team={team} anchors={view.anchors} t={t} />
        <h3>{t("decision.rule")}</h3>
        <Rule view={view} options={options} locale={locale} t={t} />
        <h3>{t("decision.gates")}</h3>
        <Gates view={view} team={team} names={names} locale={locale} t={t} />
        {view.tasks.length > 0 && (
          <>
            <h3>{t("decision.tasks")}</h3>
            <ul data-testid="tasks">
              {view.tasks.map((task) => (
                <li key={task.id}>
                  <a href={taskPath(team, task.id)}>{task.title}</a>{" "}
                  <span className="muted">{taskStateTitle(locale, task.state)}</span>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
    </article>
  );
}

export function DecisionPage(props: {
  api: Api;
  team: string;
  id: string;
  locale: Locale;
  t: Translate;
  navigate?: (url: string) => void;
  credentials?: Credentials;
}) {
  const { api, team, id, locale, t } = props;
  const navigate = props.navigate ?? goTo;
  const [view, setView] = useState<DecisionView | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const names = useNames(api, team);
  const reload = useCallback(async () => {
    try {
      setView(await api.decision(team, id));
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    }
  }, [api, team, id, t]);
  useEffect(() => {
    void reload();
  }, [reload]);
  // Another person or the CLI may sign it while the page is open.
  useRefetchOnFocus(api, reload);
  const failed = (error: unknown) => {
    setMessage({ text: describe(error, t), kind: "error" });
    setBusy(false);
    void reload();
  };
  const act: Act = (type, data, back = decisionPath(team, id)) => {
    setBusy(true);
    setMessage(null);
    api.draft(team, type, data).then((draft) => navigate(signPath(draft.short ?? "", back)), failed);
  };
  // Two drafts, signed in order on the Sign page, which then leads to the new decision.
  const propose: Propose = (proposal) => {
    setBusy(true);
    setMessage(null);
    api
      .draft(team, "decision.proposed", proposal)
      .then(async (made) => {
        await api.draft(team, "decision.superseded", { original: id, by: made.id });
        return made;
      })
      .then((made) => navigate(signPath(made.short ?? "", decisionPath(team, made.id ?? id))), failed);
  };
  return (
    <>
      <Message message={message} />
      {view === null && message === null && <p>{t("loading")}</p>}
      {view !== null && (
        <Decision
          api={api}
          view={view}
          team={team}
          names={names}
          locale={locale}
          t={t}
          busy={busy}
          act={act}
          propose={propose}
          onSigned={() => void reload()}
          credentials={props.credentials}
        />
      )}
    </>
  );
}
