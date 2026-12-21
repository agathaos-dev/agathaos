// The read a page shows first, started by the app as soon as it has a session,
// before the page's code arrives (pages load as chunks of their own, App.tsx).
// The page asks for the same path and gets the same request (api.ts), and what
// the sidebar reads for every project waits until it has answered (`Api.idle`):
// the Decisions map once waited ~5 s behind ~30 of those reads on a node with
// eleven logs, for a read that takes 50 ms alone.

import type { Api } from "./api";
import { likelyProject } from "./project";
import type { Route } from "./routes";

/** Minutes east of UTC where this browser's days start. */
export function browserOffset(): number {
  return -new Date().getTimezoneOffset();
}

export function prefetch(page: Route["page"], search: string, api: Pick<Api, "decisionGraph" | "progress">): void {
  const project = likelyProject(search);
  if (project === null) {
    return;
  }
  // A failed read is shown by the page, which asks again.
  if (page === "decisions") {
    api.decisionGraph(project).catch(() => undefined);
  } else if (page === "progress") {
    api.progress(project, browserOffset()).catch(() => undefined);
  }
}
