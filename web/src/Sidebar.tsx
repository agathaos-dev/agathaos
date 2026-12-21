// The sidebar (P15.17, decision abb19ccf), as in Shortcut: fixed on the left,
// global and per area. Inbox, Work and Progress at the top, Settings at the
// bottom; Work and Settings, the areas with the most in them, list their
// subsections under their link while a person is in them. Work: the next task
// and the queue, the Board, initiatives, History and drafts to sign. Progress is
// its own area (2026-11-06): it is where the team reports from, so it is one
// click from any page; the Decisions map sits next to it (decisions as nodes
// on a timeline, read-only). Settings: My account and
// Appearance for everyone; Team, Connections and Repos only for a person who
// runs a team (`isAdmin`, teamAdmin.ts), as core says. Get started shows only
// until the first run of a local node is finished. On a phone the sidebar folds
// into a bar with the logo and a Menu button (styles.css). Create, at the top
// (P15.25), opens the Create page for a person who may create a task or an
// initiative in one of their projects, as core says (`useNavState`).

import { type ReactNode, useCallback, useState } from "react";

import type { Api } from "./api";
import type { MessageKey, Translate } from "./i18n";
import { InboxLink } from "./inboxCount";
import { useOnNavigate } from "./nav";
import {
  ADMIN_SECTIONS,
  BOARD_PATH,
  CREATE_PATH,
  DECISIONS_PATH,
  HISTORY_PATH,
  PROGRESS_PATH,
  type Route,
  SETTINGS_PATH,
  SETTINGS_SECTIONS,
  START_PATH,
  type SettingsSection,
  type WorkView,
  settingsPath,
  settingsSection,
  workFrom,
  workPath,
  workView,
} from "./routes";
import { useNavState } from "./teamAdmin";
import { Logo } from "./ui";

export type WorkSection = WorkView | "history" | "drafts";

// Where a page sits in the sidebar: its area and, in Work and Settings, its
// subsection. A decision's page sits in Decisions, under the map (`inside`).
export type Place =
  | { area: "inbox" | "progress" | "start" | "create" | null }
  | { area: "decisions"; inside: boolean }
  | { area: "work"; section: WorkSection | null }
  | { area: "settings"; section: SettingsSection };

export function placeOf(page: Route["page"], pathname: string, search: string): Place {
  switch (page) {
    case "inbox":
    case "progress":
    case "start":
    case "create":
      return { area: page };
    case "decisions":
      return { area: "decisions", inside: false };
    case "decision":
      return { area: "decisions", inside: true };
    case "board":
      return { area: "work", section: workView(search) };
    case "history":
      return { area: "work", section: "history" };
    case "sign":
      return { area: "work", section: "drafts" };
    case "initiative":
      return { area: "work", section: "initiatives" };
    case "task":
      // Opened from a Work view, that view stays marked (P15.19).
      return { area: "work", section: workFrom(search)?.view ?? null };
    case "settings":
      return { area: "settings", section: settingsSection(pathname, search) };
    default:
      return { area: null };
  }
}

const WORK: { section: WorkSection; href: string; label: MessageKey }[] = [
  { section: "queue", href: workPath("queue"), label: "work.next" },
  { section: "board", href: workPath("board"), label: "work.board" },
  { section: "initiatives", href: workPath("initiatives"), label: "work.initiatives" },
  { section: "history", href: HISTORY_PATH, label: "work.history" },
  { section: "drafts", href: "/sign", label: "work.drafts" },
];

// The Settings sections a person sees: all of them for an admin, else My account
// and Appearance; Organizations only on a local node.
export function visibleSections(admin: boolean, hosted = false): SettingsSection[] {
  return SETTINGS_SECTIONS.filter(
    (section) => (admin || !ADMIN_SECTIONS.includes(section)) && !(hosted && section === "organizations"),
  );
}

function SubList<T extends string>(props: {
  label: string;
  items: { section: T; href: string; label: MessageKey }[];
  current: T | null;
  t: Translate;
}) {
  return (
    <ul className="side-sub" aria-label={props.label} data-testid="side-sub">
      {props.items.map((item) => (
        <li key={item.section}>
          <a href={item.href} aria-current={item.section === props.current ? "page" : undefined} data-section={item.section}>
            {props.t(item.label)}
          </a>
        </li>
      ))}
    </ul>
  );
}

const MENU_ICON = <path d="M4 6h16M4 12h16M4 18h16" />;
const CLOSE_ICON = <path d="M6 6l12 12M18 6 6 18" />;

export function Sidebar(props: {
  api: Api;
  page: Route["page"];
  hosted: boolean;
  t: Translate;
  // The signed-in person and Sign out, on a hosted node.
  account?: ReactNode;
  pathname?: string;
  search?: string;
}) {
  const { api, page, hosted, t } = props;
  const nav = useNavState(api);
  const [open, setOpen] = useState(false);
  // The sidebar stays mounted across pages (nav.ts): a link opened from the
  // phone's menu closes it.
  useOnNavigate(useCallback(() => setOpen(false), []));
  const place = placeOf(page, props.pathname ?? window.location.pathname, props.search ?? window.location.search);
  const admin = nav?.admin === true;
  const sections = visibleSections(admin, hosted).map((section) => ({
    section,
    href: settingsPath(section),
    label: `section.${section}` as MessageKey,
  }));
  return (
    <aside className="sidebar" data-open={open ? "" : undefined} data-testid="sidebar">
      <div className="sidebar-head">
        <Logo />
        <button
          type="button"
          className="sidebar-toggle"
          aria-expanded={open}
          aria-controls="sidebar-nav"
          onClick={() => setOpen(!open)}
        >
          <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">
            {open ? CLOSE_ICON : MENU_ICON}
          </svg>
          <span>{t("side.menu")}</span>
        </button>
      </div>
      <nav id="sidebar-nav" className="sidebar-nav" aria-label={t("nav.label")}>
        <div className="side-top">
        {nav?.create === true && (
          <a href={CREATE_PATH} className="side-create" data-testid="side-create" aria-current={place.area === "create" ? "page" : undefined}>
            {t("side.create")}
          </a>
        )}
        <ul className="side-main">
          <li>
            <InboxLink api={api} current={place.area === "inbox"} t={t} />
          </li>
          <li>
            <a href={BOARD_PATH} className="side-area" aria-current={place.area === "work" ? "true" : undefined}>
              {t("nav.work")}
            </a>
            {place.area === "work" && <SubList label={t("side.work")} items={WORK} current={place.section} t={t} />}
          </li>
          <li>
            <a href={PROGRESS_PATH} className="side-area" aria-current={place.area === "progress" ? "page" : undefined}>
              {t("work.progress")}
            </a>
          </li>
          <li>
            <a href={DECISIONS_PATH} className="side-area" aria-current={place.area === "decisions" ? (place.inside ? "true" : "page") : undefined}>
              {t("decisions.title")}
            </a>
          </li>
          {!hosted && (nav?.starting === true || page === "start") && (
            <li>
              <a href={START_PATH} aria-current={place.area === "start" ? "page" : undefined}>
                {t("nav.start")}
              </a>
            </li>
          )}
        </ul>
        </div>
        <div className="side-foot">
          <a href={SETTINGS_PATH} className="side-area" aria-current={place.area === "settings" ? "true" : undefined}>
            {t("nav.settings")}
          </a>
          {place.area === "settings" && (
            <SubList label={t("side.settings")} items={sections} current={place.section} t={t} />
          )}
          {props.account}
        </div>
      </nav>
    </aside>
  );
}
