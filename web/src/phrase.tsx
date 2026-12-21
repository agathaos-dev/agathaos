// The words people compare instead of hex (P15.23, docs/decisions/0169). The node
// computes them (node/src/agatha_node/phrase.py) and the page shows them as they
// came; the hex they stand for stays one click away, in Technical details.

import type { ReactNode } from "react";

import type { Translate } from "./i18n";

export function Phrase(props: { words: string; testId?: string }) {
  return (
    <code className="phrase" data-testid={props.testId ?? "phrase"}>
      {props.words}
    </code>
  );
}

// Labelled values behind a disclosure: ids and hex nobody needs to read to decide.
export function Technical(props: { t: Translate; rows: [string, ReactNode][] }) {
  return (
    <details className="technical" data-testid="technical">
      <summary>{props.t("phrase.technical")}</summary>
      <dl>
        {props.rows.map(([label, value]) => (
          <div key={label} className="row">
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}
