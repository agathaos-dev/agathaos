// A brief or a rationale as the node read it (decision 0121): its Markdown,
// rendered safely, with who wrote it and when. Text written by an agent or a
// system is marked as data, not instructions. The node decrypts it, only for a
// page with a web session; the page never sees a key.

import type { SeparableText } from "./api";
import type { Locale, Translate } from "./i18n";
import { actorText } from "./items";
import { Markdown } from "./markdown";
import { type Names, actorName } from "./names";
import { formatTime } from "./present";

export function Authored(props: {
  text: SeparableText;
  none: string; // what to say when there is none
  testId: string;
  locale: Locale;
  t: Translate;
  names?: Names; // who wrote it by name (P15.22); without, as the log records them
}) {
  const { text, locale, t, testId, names } = props;
  if (text.state === "none") {
    return (
      <p className="muted" data-testid={testId} data-state="none">
        {props.none}
      </p>
    );
  }
  const by = text.by;
  const untrusted = by !== undefined && by.kind !== "person";
  const who = by === undefined ? null : names === undefined ? actorText(by) : actorName(by, names, t);
  return (
    <div className={untrusted ? "authored untrusted" : "authored"} data-testid={testId} data-state={text.state}>
      {who !== null && (
        <p className="muted provenance" data-kind={by?.kind}>
          {text.ms === undefined
            ? t("brief.byOnly", { who })
            : t("brief.by", { who, when: formatTime(text.ms, locale) })}
        </p>
      )}
      {untrusted && (
        <p className="note" data-testid="untrusted">
          {t("brief.untrusted")}
        </p>
      )}
      {text.state === "available" && <Markdown text={text.text} />}
      {text.state === "suppressed" && <p className="muted">{t("brief.suppressed")}</p>}
      {text.state === "unavailable" && (
        <p className="muted">
          {text.reason === "no_access" ? t("brief.noAccess") : t("brief.unavailable", { reason: text.reason })}
        </p>
      )}
    </div>
  );
}
