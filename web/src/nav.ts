// Navigation inside the app without loading the document again: a link of the
// app, or a page's `navigate`, pushes the new URL on the history and the app
// renders its route (routes.ts); back and forward render theirs. The sidebar
// stays mounted, so a click never shows an empty page. A link the browser should
// open itself keeps doing so: a modifier key or another button, a `target`, a
// download, another origin, a path that is not a page of the app (the node's
// API), and the invitation and email-link pages, which exchange the code in
// their URL before the app has a session (InvitePage.tsx, JoinPage.tsx).

import { useEffect, useState } from "react";

import { isAppPath, redirectPath } from "./routes";

// Fired on `window` after `navigate` pushed a URL (popstate is the browser's).
export const NAVIGATED = "agatha:navigate";

const FULL_LOAD = new Set(["/invite", "/join"]);

// The URL of the app at `url` (same origin, a page of the app), or null where
// the browser should load it.
function inApp(url: URL): string | null {
  if (url.origin !== window.location.origin || !isAppPath(url.pathname) || FULL_LOAD.has(url.pathname)) {
    return null;
  }
  const moved = redirectPath(url.pathname, url.search);
  return (moved ?? url.pathname + url.search) + url.hash;
}

// Where the page was scrolled, kept on its history entry for back and forward.
function keepScroll(): void {
  const state = (window.history.state ?? {}) as Record<string, unknown>;
  window.history.replaceState({ ...state, scroll: window.scrollY }, "");
}

export function navigate(href: string): void {
  const url = new URL(href, window.location.href);
  const target = inApp(url);
  if (target === null) {
    window.location.assign(url.href);
    return;
  }
  if (target !== window.location.pathname + window.location.search + window.location.hash) {
    keepScroll();
    window.history.pushState({ scroll: 0 }, "", target);
  }
  window.dispatchEvent(new Event(NAVIGATED));
}

// The anchor a click on the document opens inside the app, or null.
export function appLink(event: MouseEvent): string | null {
  if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
    return null;
  }
  const anchor = event.target instanceof Element ? event.target.closest("a[href]") : null;
  if (!(anchor instanceof HTMLAnchorElement) || anchor.hasAttribute("download")) {
    return null;
  }
  if (anchor.target !== "" && anchor.target !== "_self") {
    return null;
  }
  const url = new URL(anchor.href, window.location.href);
  const here = window.location;
  if (url.hash !== "" && url.pathname === here.pathname && url.search === here.search) {
    return null; // a fragment of this page
  }
  return inApp(url);
}

function onClick(event: MouseEvent): void {
  const target = appLink(event);
  if (target !== null) {
    event.preventDefault();
    navigate(target);
  }
}

export interface Here {
  pathname: string;
  search: string;
  // Where to scroll once the page is drawn; null on the first load.
  scroll: number | null;
}

function read(scroll: number | null = null): Here {
  return { pathname: window.location.pathname, search: window.location.search, scroll };
}

// Tries for about a second, while the new page loads its content: the heading
// and the scroll position may not exist on the first frame.
function settle(scroll: number): void {
  let frames = 0;
  let focused = false;
  const step = () => {
    frames += 1;
    if (!focused) {
      const heading = document.querySelector<HTMLElement>("main h1");
      if (heading !== null || frames >= 60) {
        const target = heading ?? document.querySelector<HTMLElement>("main");
        if (target !== null) {
          if (!target.hasAttribute("tabindex")) {
            target.setAttribute("tabindex", "-1");
          }
          target.focus({ preventScroll: true });
        }
        focused = true;
      }
    }
    const scrolled = Math.abs(window.scrollY - scroll) < 1;
    if (!scrolled) {
      window.scrollTo(0, scroll);
    }
    if ((!focused || Math.abs(window.scrollY - scroll) >= 1) && frames < 60) {
      window.requestAnimationFrame(step);
    }
  };
  window.requestAnimationFrame(step);
}

// The location the app renders. It follows `navigate`, back and forward, and
// clicks on links of the app; a page that only rewrites its query
// (`history.replaceState`, the Board's filters) does not change it.
export function useHere(): Here {
  const [here, setHere] = useState(read);
  useEffect(() => {
    window.history.scrollRestoration = "manual";
    const onNavigated = () => setHere(read(0));
    const onPop = () => {
      const scroll = (window.history.state as { scroll?: unknown } | null)?.scroll;
      setHere(read(typeof scroll === "number" ? scroll : 0));
    };
    window.addEventListener(NAVIGATED, onNavigated);
    window.addEventListener("popstate", onPop);
    document.addEventListener("click", onClick);
    return () => {
      window.removeEventListener(NAVIGATED, onNavigated);
      window.removeEventListener("popstate", onPop);
      document.removeEventListener("click", onClick);
    };
  }, []);
  // After the new page is committed, so the heading found is its own.
  useEffect(() => {
    if (here.scroll !== null) {
      settle(here.scroll);
    }
  }, [here]);
  return here;
}

// Runs `listener` after every navigation inside the app, for what stays mounted
// across pages and reads the node (the inbox count, the sidebar's sections).
export function useOnNavigate(listener: () => void): void {
  useEffect(() => {
    window.addEventListener(NAVIGATED, listener);
    window.addEventListener("popstate", listener);
    return () => {
      window.removeEventListener(NAVIGATED, listener);
      window.removeEventListener("popstate", listener);
    };
  }, [listener]);
}
