// The anchors listed by the Task and Decision views. A file or a symbol links
// to its History (the events recorded on it at any commit); other anchors are
// text. Display only: which events touch an anchor is the node's answer.

import type { Translate } from "./i18n";
import { anchorText } from "./items";
import { historyAnchor, historyPath } from "./routes";

export function AnchorList(props: { team: string; anchors: unknown[]; t: Translate }) {
  const { team, anchors, t } = props;
  if (anchors.length === 0) {
    return <p className="muted">{t("inbox.noAnchors")}</p>;
  }
  return (
    <ul data-testid="anchors">
      {anchors.map((anchor, i) => {
        const found = historyAnchor(anchor);
        return (
          <li key={i}>
            {found === null ? (
              <code>{anchorText(anchor)}</code>
            ) : (
              <a href={historyPath(team, found)} title={t("history.open")}>
                <code>{anchorText(anchor)}</code>
              </a>
            )}
          </li>
        );
      })}
    </ul>
  );
}
