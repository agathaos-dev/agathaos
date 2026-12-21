// Settings → Gates (decision 0089): the team's gates with the rule versions they
// list, the versions they enforce in place of superseded decisions, their
// trusted evaluators and the gates they replace, as the node serves them from
// core's projection (node/src/agatha_node/gates.py), and a form that configures a
// gate from the rules in force and the registered computer keys. Configuring is a
// person draft signed on the Sign page with a passkey (CLAUDE.md, invariant 4),
// offered when core says the person may. Each configuration is a new gate;
// "Replace this gate" starts the form from an existing gate and names it in
// `replaces`, so that once signed the replaced gate counts at no point (spec
// section 8, "Gates"). A replaced gate cannot be replaced again.

import { type FormEvent, useCallback, useEffect, useState } from "react";

import type { Api, ConfiguredGate, GatesView, RuleVersion } from "./api";
import { type Feedback, Message, describe } from "./feedback";
import { TargetLink, keyText, resultText, ruleText } from "./gates";
import { type Locale, type Translate, typeTitle } from "./i18n";
import { actorText } from "./items";
import { formatTime, shortId } from "./present";
import { useRefetchOnFocus } from "./refresh";
import { GATES_PATH, decisionPath, signPath } from "./routes";
import { Button, Field, ShortId } from "./ui";

// A rule version by its decision's subject (linked), or by its rule.
function RuleName(props: { rule: RuleVersion; team: string; link: boolean }) {
  const { rule, team } = props;
  if (rule.subject !== undefined) {
    return props.link ? <a href={decisionPath(team, rule.version)}>{rule.subject}</a> : <span>{rule.subject}</span>;
  }
  return <code>{ruleText(rule.rule) || shortId(rule.version)}</code>;
}

// A rule version a gate names, with whether it is in force or retired for good.
function RuleItem(props: { version: string; view: GatesView; t: Translate }) {
  const { view, t } = props;
  const rule = view.rule_docs[props.version] ?? { version: props.version, in_force: false };
  let state;
  if (rule.retired_by !== undefined) {
    state = <span className="tag">{t("decision.retired")}</span>;
  } else if (rule.in_force) {
    state = <span className="tag in-force">{t("decision.inForce")}</span>;
  } else {
    state = <span className="tag">{t("settings.notInForce")}</span>;
  }
  return (
    <li>
      <RuleName rule={rule} team={view.team} link /> {state}
    </li>
  );
}

function shortIds(ids: string[]): string {
  return ids.map(shortId).join(", ");
}

function GateCard(props: {
  id: string;
  gate: ConfiguredGate;
  view: GatesView;
  locale: Locale;
  t: Translate;
  busy: boolean;
  onReplace?: () => void;
}) {
  const { id, gate, view, locale, t } = props;
  const name = t("decision.gate", { point: gate.point, short: shortId(id) });
  const results = Object.entries(gate.results);
  const replacedBy = gate.replaced_by ?? [];
  const listed = new Set(gate.rules.map((r) => r.version));
  // A listed decision that was superseded: the gate enforces its replacement's rule.
  const followed = gate.enforces.filter((v) => !listed.has(v));
  return (
    <li
      className={replacedBy.length > 0 ? "gate replaced" : "gate"}
      data-testid="configured-gate"
      data-gate={shortId(id)}
      data-replaced={replacedBy.length > 0 ? "true" : undefined}
    >
      <p className="step-head">
        <strong>{gate.strict ? `${name} · ${t("decision.strict")}` : name}</strong>
        {replacedBy.length > 0 && <span className="tag">{t("settings.replaced")}</span>}
        <ShortId id={id} />
      </p>
      <p className="muted">
        {t("settings.gateConfigured", { actor: actorText(gate.configured_by), time: formatTime(gate.ms, locale) })}
      </p>
      {gate.replaces !== undefined && (
        <p className="muted" data-testid="gate-replaces">
          <span title={gate.replaces}>{t("settings.replacesGate", { short: shortId(gate.replaces) })}</span>
        </p>
      )}
      {replacedBy.length > 0 && (
        <p className="note" data-testid="gate-replaced-by">
          {t("settings.replacedBy", { gates: shortIds(replacedBy) })}
        </p>
      )}
      <h4>{t("settings.gateRules")}</h4>
      {gate.rules.length === 0 ? (
        <p className="muted">{t("settings.gateNoRules")}</p>
      ) : (
        <ul data-testid="gate-rules">
          {gate.rules.map((r) => (
            <RuleItem key={r.version} version={r.version} view={view} t={t} />
          ))}
        </ul>
      )}
      {followed.length > 0 && (
        <>
          <p className="muted">{t("settings.gateEnforces")}</p>
          <ul data-testid="gate-enforces">
            {followed.map((version) => (
              <RuleItem key={version} version={version} view={view} t={t} />
            ))}
          </ul>
        </>
      )}
      <p className="muted" data-testid="evaluators">
        {gate.evaluators.length === 0
          ? t("gate.noEvaluators")
          : t("gate.evaluators", { keys: gate.evaluators.map((k) => keyText(k, view.keys, t)).join(", ") })}
      </p>
      {results.length > 0 && (
        <ul>
          {results.map(([target, r]) => (
            <li key={target} data-testid="gate-result">
              <TargetLink target={target} team={view.team} titles={view.targets} t={t} />
              {`: ${resultText(r.result, t)} (${shortId(r.evaluation)})`}
            </li>
          ))}
        </ul>
      )}
      {props.onReplace !== undefined && replacedBy.length === 0 && (
        <Button disabled={props.busy} onClick={props.onReplace}>
          {t("settings.replace")}
        </Button>
      )}
    </li>
  );
}

// The form starts from the gate it replaces when one is given, with the rules in
// force that gate enforces (a superseded decision's replacement among them); rules
// no longer in force and keys that no longer evaluate cannot be listed again, and
// the form says which rules it left out.
function ConfigureGate(props: {
  view: GatesView;
  replacing: { id: string; gate: ConfiguredGate } | null;
  t: Translate;
  busy: boolean;
  configure: (data: Record<string, unknown>) => void;
  cancel: () => void;
}) {
  const { view, replacing, t, busy } = props;
  const from = replacing?.gate ?? null;
  const prefix = `gate-${view.team}`;
  const inForce = new Set(view.rules.map((r) => r.version));
  const [point, setPoint] = useState(from?.point ?? view.points[0] ?? "merge");
  const [rules, setRules] = useState<string[]>(from?.enforces.filter((v) => inForce.has(v)) ?? []);
  const [strict, setStrict] = useState(from?.strict ?? false);
  const [evaluators, setEvaluators] = useState<string[]>(from?.evaluators.filter((k) => view.evaluators.includes(k)) ?? []);
  const dropped = from?.rules.filter((r) => !inForce.has(r.version)).map((r) => view.rule_docs[r.version] ?? r) ?? [];
  // The node refuses a strict gate without evaluators: it would accept no evaluation.
  const blocked = strict && evaluators.length === 0;
  const toggle = (list: string[], value: string, on: boolean) =>
    on ? [...list.filter((v) => v !== value), value] : list.filter((v) => v !== value);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const data: Record<string, unknown> = {
      point,
      rules: view.rules.map((r) => r.version).filter((v) => rules.includes(v)),
      strict,
    };
    if (evaluators.length > 0) {
      data.evaluators = [...evaluators].sort();
    }
    if (replacing !== null) {
      data.replaces = replacing.id;
    }
    props.configure(data);
  };
  return (
    <form className="configure-gate" data-testid="configure-gate" onSubmit={submit}>
      {replacing === null ? (
        <>
          <h3>{t("settings.configure")}</h3>
          <p className="muted">{t("settings.configureIntro")}</p>
        </>
      ) : (
        <>
          <h3>{t("settings.replacing", { short: shortId(replacing.id) })}</h3>
          <p className="note" data-testid="replace-note">
            {t("settings.replaceNote", { short: shortId(replacing.id) })}
          </p>
        </>
      )}
      <Field id={`${prefix}-point`} label={t("settings.point")}>
        <select id={`${prefix}-point`} value={point} onChange={(e) => setPoint(e.target.value)}>
          {view.points.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
      </Field>
      <fieldset>
        <legend>{t("settings.pickRules")}</legend>
        {view.rules.length === 0 && <p className="muted">{t("settings.noRulesInForce")}</p>}
        {view.rules.map((rule) => (
          <label key={rule.version} className="check">
            <input
              type="checkbox"
              checked={rules.includes(rule.version)}
              onChange={(e) => setRules(toggle(rules, rule.version, e.target.checked))}
            />{" "}
            <RuleName rule={rule} team={view.team} link={false} />
          </label>
        ))}
        {dropped.length > 0 && (
          <p className="note" data-testid="dropped-rules">
            {t("settings.droppedRules", {
              rules: dropped.map((r) => ("subject" in r && r.subject) || shortId(r.version)).join(", "),
            })}
          </p>
        )}
      </fieldset>
      <label className="check">
        <input type="checkbox" checked={strict} onChange={(e) => setStrict(e.target.checked)} /> {t("settings.strict")}
      </label>
      <fieldset>
        <legend>{t("settings.pickEvaluators")}</legend>
        {view.evaluators.length === 0 && <p className="muted">{t("settings.noNodeKeys")}</p>}
        {view.evaluators.map((key) => (
          <label key={key} className="check">
            <input
              type="checkbox"
              checked={evaluators.includes(key)}
              onChange={(e) => setEvaluators(toggle(evaluators, key, e.target.checked))}
            />{" "}
            {keyText(key, view.keys)}
          </label>
        ))}
      </fieldset>
      {blocked && <p className="note">{t("settings.strictWithoutEvaluators")}</p>}
      <footer>
        <Button type="submit" variant="primary" disabled={busy || blocked}>
          {t("settings.configureGate")}
        </Button>
        {replacing !== null && (
          <Button disabled={busy} onClick={props.cancel}>
            {t("settings.cancelReplace")}
          </Button>
        )}
      </footer>
    </form>
  );
}

export function GatesSettings(props: {
  api: Api;
  team: string;
  locale: Locale;
  t: Translate;
  navigate: (url: string) => void;
  // False inside a fold that already names the section (SettingsPage.tsx).
  heading?: boolean;
}) {
  const { api, team, locale, t, navigate } = props;
  const [view, setView] = useState<GatesView | null>(null);
  const [message, setMessage] = useState<Feedback | null>(null);
  const [busy, setBusy] = useState(false);
  const [replacing, setReplacing] = useState<{ id: string; gate: ConfiguredGate } | null>(null);
  const reload = useCallback(async () => {
    try {
      setView(await api.gates(team));
    } catch (error) {
      setMessage({ text: describe(error, t), kind: "error" });
    }
  }, [api, team, t]);
  useEffect(() => {
    void reload();
  }, [reload]);
  // The person comes back from the Sign page: show the gate it configured.
  useRefetchOnFocus(api, reload);
  const configure = (data: Record<string, unknown>) => {
    setBusy(true);
    setMessage(null);
    api.draft(team, "gate.configured", data).then(
      (draft) => navigate(signPath(draft.short ?? "", GATES_PATH)),
      (error: unknown) => {
        setMessage({ text: describe(error, t), kind: "error" });
        setBusy(false);
        void reload();
      },
    );
  };
  const admin = view?.actions.includes("gate.configured") ?? false;
  return (
    <section className="draft" data-testid="gates">
      {props.heading !== false && <h2>{t("settings.gates")}</h2>}
      <p className="muted">{t("settings.gatesIntro")}</p>
      <Message message={message} />
      {view === null && message === null && <p>{t("loading")}</p>}
      {view !== null && (
        <>
          {Object.keys(view.gates).length === 0 ? (
            <p className="muted">{t("settings.noGates")}</p>
          ) : (
            <ul className="gates">
              {Object.entries(view.gates).map(([id, gate]) => (
                <GateCard
                  key={id}
                  id={id}
                  gate={gate}
                  view={view}
                  locale={locale}
                  t={t}
                  busy={busy}
                  onReplace={admin ? () => setReplacing({ id, gate }) : undefined}
                />
              ))}
            </ul>
          )}
          {view.drafts.length > 0 && (
            <ul className="waiting">
              {view.drafts.map((d) => (
                <li key={d.id} data-testid="waiting">
                  {t("settings.waiting", { type: typeTitle(locale, d.type), short: d.short })}{" "}
                  <a href={signPath(d.short, GATES_PATH)}>{t("inbox.signWaiting")}</a>
                </li>
              ))}
            </ul>
          )}
          {admin ? (
            <ConfigureGate
              key={replacing?.id ?? "new"}
              view={view}
              replacing={replacing}
              t={t}
              busy={busy}
              configure={configure}
              cancel={() => setReplacing(null)}
            />
          ) : (
            <p className="note">{t("settings.notAdmin")}</p>
          )}
        </>
      )}
    </section>
  );
}
