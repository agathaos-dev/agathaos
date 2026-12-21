// A merged pull request as the Decisions map and the return dialog show it: its
// link on the forge, when it merged and its merge commit; and why a merge cannot
// be reverted (core's code, `agatha_core.decision_graph.after`).

import type { GraphMerge } from "./api";
import { prHref } from "./decisionMap";
import type { Locale, Translate } from "./i18n";

export function formatDate(ms: number, locale: Locale): string {
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(ms));
}

export function prName(merge: GraphMerge): string {
  return `${merge.repo}#${merge.number}`;
}

// `short`: the repository's last name and the number, the whole name on hover.
export function PrLink(props: { merge: GraphMerge; short?: boolean }) {
  const { merge } = props;
  const href = prHref(merge.repo, merge.number);
  const text = props.short === true ? `${merge.repo.split("/").pop() ?? merge.repo}#${merge.number}` : prName(merge);
  const title = props.short === true ? prName(merge) : undefined;
  return href === null ? (
    <span title={title}>{text}</span>
  ) : (
    <a href={href} title={title}>
      {text}
    </a>
  );
}

// "github.com/org/api#6 · merged on Oct 4, 2026 · commit m6", the commit whole on hover.
export function Merged(props: { merge: GraphMerge; locale: Locale; t: Translate }) {
  const { merge, locale, t } = props;
  return (
    <>
      <PrLink merge={merge} />
      {` · ${t("decisions.mergedOn", { date: formatDate(merge.merged_at, locale) })}`}
      {merge.merge_commit !== null && (
        <>
          {" · "}
          <code title={merge.merge_commit}>{t("decisions.commit", { commit: merge.merge_commit.slice(0, 8) })}</code>
        </>
      )}
    </>
  );
}

// Why a merge cannot be reverted, from core's code; an unknown code as it is.
export function reasonText(reason: string, t: Translate): string {
  return reason === "no_merge_commit" ? t("decisions.reason.no_merge_commit") : reason;
}
