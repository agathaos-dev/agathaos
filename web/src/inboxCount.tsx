// The Inbox link of the navigation with how many items wait on the person, in
// every view (phase 15, task 4): a mostaza badge, since an open item needs a
// person's attention (docs/brand/README.md). The count is the number of items
// the node returned for the person in each of its teams.

import { useCallback, useEffect, useState } from "react";

import type { Api } from "./api";
import type { Translate } from "./i18n";
import { useRefetchOnFocus } from "./refresh";
import { Badge } from "./ui";

// Every open item of the node's persons, across the teams (projects) of this node.
export async function inboxCount(api: Api): Promise<number> {
  const info = await api.info();
  const counts = await Promise.all(
    info.teams.map(async (team) => {
      const person = info.persons[team];
      return person === undefined ? 0 : (await api.inbox(team, person)).items.length;
    }),
  );
  return counts.reduce((sum, n) => sum + n, 0);
}

export function InboxLink(props: { api: Api; current: boolean; t: Translate }) {
  const { api, current, t } = props;
  const [count, setCount] = useState<number | null>(null);
  const reload = useCallback(() => {
    // A count that cannot be read leaves the link without a badge; the views say why.
    inboxCount(api).then(setCount, () => setCount(null));
  }, [api]);
  // A read per log: the first count waits for the page's own read (prefetch.ts).
  useEffect(() => {
    let current = true;
    void api.idle().then(() => current && reload());
    return () => {
      current = false;
    };
  }, [api, reload]);
  // The link stays mounted across pages: a decision signed changes the count. The
  // Inbox page's reads are the same requests (api.ts keeps them).
  useRefetchOnFocus(api, reload, ["refresh", "changed"]);
  const label = count === null || count === 0 ? undefined : `${t("nav.inbox")}, ${t("nav.inboxCount", { count })}`;
  return (
    <a href="/" aria-current={current ? "page" : undefined} aria-label={label} data-testid="nav-inbox">
      {t("nav.inbox")}
      {count !== null && count > 0 && (
        <>
          {" "}
          <Badge tone="signal">{count}</Badge>
        </>
      )}
    </a>
  );
}
