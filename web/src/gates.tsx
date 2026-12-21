// How rules, gate evaluations, violations and disputes are shown in the
// Decision, Task, Inbox and Settings views (decision 0088). Display only: rule
// versions in force, results, which evaluation resolves a dispute and who
// holds a key come from core through the node (spec 06: no state is computed
// in the browser beyond display formatting). A file anchor links to its line on
// the code host when the host is GitHub, whose permanent links are
// `https://github.com/<owner>/<repo>/blob/<commit>/<path>#L<line>`.

import type { GateDispute, GateEvaluation, Keys, RuleVersion } from "./api";
import type { Locale, MessageKey, Translate } from "./i18n";
import { type Alternative, anchorText } from "./items";
import { type Names, actorCode, actorName, keyName } from "./names";
import { SHORT_SHA, formatTime, ruleText } from "./present";
import { decisionPath, taskPath } from "./routes";
import { TechnicalDetails } from "./ui";

export { ruleText };

function field(anchor: Record<string, unknown>, name: string): string | null {
  const value = anchor[name];
  return typeof value === "string" && value !== "" ? value : null;
}

function lineOf(anchor: Record<string, unknown>): number | null {
  const line = anchor.line;
  return typeof line === "number" && Number.isInteger(line) && line > 0 ? line : null;
}

// The permanent link of a file anchor on GitHub, at its commit and line; null elsewhere.
export function anchorHref(anchor: unknown): string | null {
  if (typeof anchor !== "object" || anchor === null || Array.isArray(anchor)) {
    return null;
  }
  const a = anchor as Record<string, unknown>;
  const repo = field(a, "repo");
  const path = field(a, "path");
  const commit = field(a, "commit");
  if (a.kind !== "file" || repo === null || path === null || commit === null) {
    return null;
  }
  const parts = repo.split("/");
  if (parts.length !== 3 || parts[0] !== "github.com" || parts.some((p) => p === "" || p === "." || p === "..")) {
    return null;
  }
  const encoded = path.split("/").map(encodeURIComponent).join("/");
  const line = lineOf(a);
  const base = `https://github.com/${parts[1]}/${parts[2]}/blob/${encodeURIComponent(commit)}/${encoded}`;
  return line === null ? base : `${base}#L${line}`;
}

// `src/pay.py:12 @c0ffee12` for a file anchor, else as the inbox shows anchors.
export function anchorLabel(anchor: unknown): string {
  if (typeof anchor === "object" && anchor !== null && !Array.isArray(anchor)) {
    const a = anchor as Record<string, unknown>;
    const path = field(a, "path");
    if (a.kind === "file" && path !== null) {
      const line = lineOf(a);
      const commit = field(a, "commit");
      const at = commit === null ? "" : ` @${commit.slice(0, SHORT_SHA)}`;
      return `${line === null ? path : `${path}:${line}`}${at}`;
    }
  }
  return anchorText(anchor);
}

export function Anchors(props: { anchors: unknown[] }) {
  if (props.anchors.length === 0) {
    return null;
  }
  return (
    <ul className="anchors">
      {props.anchors.map((anchor, i) => {
        const href = anchorHref(anchor);
        const label = anchorLabel(anchor);
        return (
          <li key={i} data-testid="violation-anchor">
            {href === null ? (
              <code>{label}</code>
            ) : (
              <a href={href} target="_blank" rel="noopener noreferrer">
                <code>{label}</code>
              </a>
            )}
          </li>
        );
      })}
    </ul>
  );
}

function record(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function shown(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value);
}

const REASONS: Record<string, MessageKey> = {
  reference: "violation.reference",
  missing: "violation.missing",
  result: "violation.result",
  threshold: "violation.threshold",
  invalid_rule: "violation.invalid_rule",
};

// What a violation says: a dependency found by agatha-scan, or why an evidence rule failed.
export function violationText(violation: unknown, t: Translate): string {
  const v = record(violation);
  const reason = typeof v.reason === "string" ? v.reason : "";
  const key = REASONS[reason];
  if (key === undefined) {
    return t("violation.other", { reason: reason === "" ? JSON.stringify(violation) : reason });
  }
  return t(key, {
    from: shown(v.from),
    to: shown(v.to),
    count: typeof v.references === "number" ? v.references : 1,
    found: shown(v.found),
  });
}

// The rule an alternative carries, which comes into force once it is signed (the
// Decision view and the inbox); in a decision whose rules are on its alternatives,
// one without a rule says so.
export function AlternativeRule(props: { alternative: Alternative; onAlternatives: boolean; t: Translate }) {
  const { alternative, t } = props;
  if (alternative.rule !== undefined) {
    return (
      <span className="alt-rule" data-testid="alternative-rule">
        <span className="muted">{t("decision.alternativeRule")}</span>
        <TechnicalDetails rows={[{ label: t("technical.rule"), value: ruleText(alternative.rule) }]} t={t} />
      </span>
    );
  }
  if (!props.onAlternatives) {
    return null;
  }
  return (
    <span className="alt-rule muted" data-testid="alternative-no-rule">
      {t("decision.alternativeNoRule")}
    </span>
  );
}

// The rule a violation names: its decision's subject, linked, or "a rule".
function RuleRef(props: { version: string; rules: Record<string, RuleVersion>; team: string; t: Translate }) {
  const { version, rules, team, t } = props;
  const rule = rules[version];
  if (rule?.subject !== undefined) {
    return <a href={decisionPath(team, version)}>{rule.subject}</a>;
  }
  return <span title={rule?.rule === undefined ? version : ruleText(rule.rule)}>{t("violation.rule")}</span>;
}

export function Violations(props: {
  violations: unknown[];
  team: string;
  t: Translate;
  rules?: Record<string, RuleVersion>; // name each violation's rule, when given
}) {
  const { violations, team, t, rules } = props;
  if (violations.length === 0) {
    return null;
  }
  return (
    <ul className="violations" data-testid="violations">
      {violations.map((violation, i) => {
        const v = record(violation);
        const kind = typeof v.kind === "string" ? v.kind : null;
        return (
          <li key={i} data-testid="violation">
            <p>
              {kind !== null && <span className="tag">{kind}</span>} {violationText(violation, t)}
              {rules !== undefined && typeof v.rule === "string" && (
                <>
                  {" · "}
                  <RuleRef version={v.rule} rules={rules} team={team} t={t} />
                </>
              )}
            </p>
            <Anchors anchors={Array.isArray(v.anchors) ? v.anchors : []} />
          </li>
        );
      })}
    </ul>
  );
}

// `k_ci (n_ci · p_example)`; with `t`, a revoked key says so: `k_ci (n_ci · p_example · revoked)`.
export function keyText(key: string, keys: Keys, t?: Translate): string {
  const holder = keys[key];
  if (holder === undefined || holder === null) {
    return key;
  }
  const revoked = t !== undefined && !holder.active ? t("settings.revoked") : null;
  return `${key} (${[holder.node, holder.person, revoked].filter((p) => p !== null).join(" · ")})`;
}

const RESULTS: Record<string, MessageKey> = {
  passed: "gate.result.passed",
  failed: "gate.result.failed",
  disputed: "gate.result.disputed",
};

export function resultText(result: string, t: Translate): string {
  const key = RESULTS[result];
  return key === undefined ? result : t(key);
}

// A task target links to its Task view, by title when the node gave one; a PR is shown as such.
export function TargetLink(props: { target: string; team: string; titles: Record<string, string>; t: Translate }) {
  const { target, team, titles, t } = props;
  if (target.startsWith("pr:")) {
    return <span>{target.slice(3)}</span>;
  }
  return <a href={taskPath(team, target)}>{titles[target] ?? t("names.aTask")}</a>;
}

export function Evaluation(props: {
  evaluation: GateEvaluation;
  team: string;
  keys: Keys;
  names: Names;
  titles: Record<string, string>;
  locale: Locale;
  t: Translate;
  rules?: Record<string, RuleVersion>;
}) {
  const { evaluation: e, team, keys, names, titles, locale, t } = props;
  return (
    <li
      className={e.invalid === undefined ? "evaluation" : "evaluation invalid"}
      data-testid="evaluation"
      data-result={e.result}
    >
      <p className="step-head">
        <span className="state" data-state={e.result}>
          {resultText(e.result, t)}
        </span>{" "}
        <TargetLink target={e.target_key} team={team} titles={titles} t={t} />
      </p>
      <p className="muted">
        <span>{t("gate.signedBy", { key: keyName(e.key, keys, names, t) })}</span>{" "}
        <span className={e.trusted ? "tag in-force" : "tag"}>{t(e.trusted ? "gate.trusted" : "gate.untrusted")}</span> ·{" "}
        <span>{actorName(e.actor, names, t)}</span> · <time>{formatTime(e.ms, locale)}</time>
      </p>
      {e.invalid !== undefined && <p className="note">{t("gate.invalid", { reason: e.invalid })}</p>}
      <Violations violations={e.violations} team={team} t={t} rules={props.rules} />
      {e.other_violations !== undefined && e.other_violations > 0 && (
        <p className="muted">{t("gate.otherViolations", { count: e.other_violations })}</p>
      )}
      <TechnicalDetails
        rows={[
          { label: t("technical.evaluation"), value: e.id },
          { label: t("technical.commit"), value: e.commit },
          e.base === undefined ? null : { label: t("technical.base"), value: e.base },
          { label: t("technical.key"), value: e.key },
          { label: t("technical.actor"), value: actorCode(e.actor) },
        ]}
        t={t}
      />
    </li>
  );
}

// What closes a dispute (spec section 8): the first later evaluation of the same
// gate and target by one of its trusted evaluators that saw the disputed ones.
export function DisputeClosing(props: {
  evaluators: string[];
  keys: Keys;
  names: Names;
  resolvedBy?: { id: string; key?: string };
  t: Translate;
}) {
  const { evaluators, keys, names, resolvedBy, t } = props;
  let text;
  if (resolvedBy !== undefined) {
    text = t("dispute.closedBy", {
      key: resolvedBy.key === undefined ? t("names.unnamedKey") : keyName(resolvedBy.key, keys, names, t),
    });
  } else if (evaluators.length === 0) {
    text = t("dispute.neverCloses");
  } else {
    text = t("dispute.closes", { keys: evaluators.map((k) => keyName(k, keys, names, t)).join(", ") });
  }
  return (
    <p className="note" data-testid="dispute-closing">
      {text}
    </p>
  );
}

export function Dispute(props: {
  dispute: GateDispute;
  evaluators: string[];
  team: string;
  keys: Keys;
  names: Names;
  titles: Record<string, string>;
  locale: Locale;
  t: Translate;
}) {
  const { dispute, team, keys, names, titles, locale, t } = props;
  return (
    <div className="dispute" data-testid="dispute" data-resolved={dispute.resolved_by === undefined ? "false" : "true"}>
      <p>
        <strong>{t("dispute.title")}</strong> <TargetLink target={dispute.target} team={team} titles={titles} t={t} />
      </p>
      <ol className="steps">
        {dispute.events.map((e) => (
          <Evaluation key={e.id} evaluation={e} team={team} keys={keys} names={names} titles={titles} locale={locale} t={t} />
        ))}
      </ol>
      <DisputeClosing evaluators={props.evaluators} keys={keys} names={names} resolvedBy={dispute.resolved_by} t={t} />
      {dispute.signals.map((s) => (
        <p key={s.id} className="muted" data-testid="dispute-signal">
          {t(s.state === "handled" ? "dispute.signalHandled" : "dispute.signalRaised")}
        </p>
      ))}
      <TechnicalDetails
        rows={[
          { label: t("technical.gate"), value: dispute.gate },
          dispute.resolved_by === undefined ? null : { label: t("technical.evaluation"), value: dispute.resolved_by.id },
          ...dispute.signals.map((s) => ({ label: t("technical.signal"), value: s.id })),
        ]}
        t={t}
      />
    </div>
  );
}
