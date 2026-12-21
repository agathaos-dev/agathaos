// Reading again what the pages show (performance task d96698db): the Api keeps
// its reads (api.ts), so a page reads the node again only when the person comes
// back to the tab, and when this page wrote something. One listener per Api, on
// `visibilitychange` and the window's `focus`: at most once every 30 seconds,
// never while a request is waiting, and not right after a passkey sheet closed,
// which hands the focus back without anything new to read.

import { useEffect, useRef } from "react";

import type { Api, ApiChange } from "./api";
import { lastCeremony } from "./webauthn";

// What the refresh needs of an Api; tests may pass less than a whole one.
export type Refreshable = Pick<Api, "subscribe" | "now" | "busy" | "refresh">;

export const REFRESH_MS = 30_000;
export const AFTER_CEREMONY_MS = 2_000;

interface Watch {
  pages: number;
  last: number;
  stop: () => void;
}

const watches = new WeakMap<Refreshable, Watch>();

// Whether showing the tab again reads everything again; `api.refresh()` if so.
export function refreshOnShow(api: Refreshable, watch: Pick<Watch, "last">): boolean {
  const now = api.now();
  if (document.visibilityState === "hidden" || api.busy) {
    return false;
  }
  if (now - watch.last < REFRESH_MS || Date.now() - lastCeremony() < AFTER_CEREMONY_MS) {
    return false;
  }
  watch.last = now;
  api.refresh();
  return true;
}

function watch(api: Refreshable): () => void {
  let known = watches.get(api);
  if (known === undefined) {
    const created: Watch = { pages: 0, last: api.now(), stop: () => undefined };
    const onShow = () => void refreshOnShow(api, created);
    // The window's focus too: a person back from a terminal beside the browser
    // never hid the tab.
    document.addEventListener("visibilitychange", onShow);
    window.addEventListener("focus", onShow);
    created.stop = () => {
      document.removeEventListener("visibilitychange", onShow);
      window.removeEventListener("focus", onShow);
    };
    watches.set(api, created);
    known = created;
  }
  const current = known;
  current.pages += 1;
  return () => {
    current.pages -= 1;
    if (current.pages === 0) {
      current.stop();
      watches.delete(api);
    }
  };
}

/** Calls `reload` when the person comes back to the tab (throttled, above); with
 * `changes`, also after this page wrote something, at most once per 200 ms (the
 * sidebar and the inbox badge, which no page reloads for them). */
export function useRefetchOnFocus(
  api: Refreshable | null,
  reload: () => unknown,
  changes: readonly ApiChange[] = ["refresh"],
): void {
  const latest = useRef(reload);
  latest.current = reload;
  const kinds = changes.join(",");
  useEffect(() => {
    if (api === null) {
      return;
    }
    let timer: number | undefined;
    const unsubscribe = api.subscribe((change) => {
      if (!kinds.split(",").includes(change)) {
        return;
      }
      if (change === "refresh") {
        void latest.current();
        return;
      }
      window.clearTimeout(timer);
      timer = window.setTimeout(() => void latest.current(), 200);
    });
    const unwatch = watch(api);
    return () => {
      window.clearTimeout(timer);
      unsubscribe();
      unwatch();
    };
  }, [api, kinds]);
}
