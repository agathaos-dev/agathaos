// The app's pages and their paths. The node serves index.html at each of them
// (WEB_PAGES in node/src/agatha_node/api.py): the inbox at `/`, the passkey
// pages at `/sign` and `/register`, Settings at `/settings/<section>` (P15.17), an
// invitation to create a passkey at `/invite`, an invitation or sign-in link
// by email at `/join` (`#i=` or `#e=`), the Board at `/board`, Progress at
// `/progress`, the Decisions map at `/decisions`, the
// History of a file or symbol at `/history?team=<team>&kind=file&repo=<repo>&path=<path>`
// (or `kind=symbol&symbol=<symbol>`), a decision at `/t/<team>/decisions/<id>`,
// a task at `/t/<team>/tasks/<id>`, an initiative at `/t/<team>/initiatives/<id>`,
// the organizations of a local node, with their projects, at
// `/settings/organizations`, and the first run, from an empty node to a first
// signed decision, at `/start`, and the Create page for a task or an
// initiative, at `/create` (P15.25).

export type Route =
  | { page: "inbox" }
  | { page: "start" }
  | { page: "sign" }
  | { page: "register" }
  | { page: "settings" }
  | { page: "invite" }
  | { page: "join" }
  | { page: "board" }
  | { page: "progress" }
  | { page: "decisions" }
  | { page: "create" }
  | { page: "history" }
  | { page: "decision"; team: string; id: string }
  | { page: "task"; team: string; id: string }
  | { page: "initiative"; team: string; id: string };

export const START_PATH = "/start";
// One Settings area (P15.17, decision abb19ccf), regrouped in P15.21: My
// account, Members, Invitations, Gates, Organizations, Setup and Appearance, each
// at `/settings/<section>`, each with one kind of action. Every section but My
// account, Integrations and Appearance is shown to admins only (Integrations,
// where a dev imports ClickUp tasks, decision 0188, says who may import). The paths of earlier versions
// redirect here (`redirectPath`).
export const SETTINGS_SECTIONS = [
  "account",
  "members",
  "invitations",
  "gates",
  "organizations",
  "setup",
  "integrations",
  "appearance",
] as const;
export type SettingsSection = (typeof SETTINGS_SECTIONS)[number];
export const ADMIN_SECTIONS: readonly SettingsSection[] = ["members", "invitations", "gates", "organizations", "setup"];

export function settingsPath(section: SettingsSection): string {
  return `/settings/${section}`;
}

export const SETTINGS_PATH = settingsPath("account");
export const MEMBERS_PATH = settingsPath("members");
export const INVITATIONS_PATH = settingsPath("invitations");
export const GATES_PATH = settingsPath("gates");
export const ORGANIZATIONS_PATH = settingsPath("organizations");
export const SETUP_PATH = settingsPath("setup");
export const INTEGRATIONS_PATH = settingsPath("integrations");
export const BOARD_PATH = "/board";
export const PROGRESS_PATH = "/progress";
export const DECISIONS_PATH = "/decisions";

/** The Decisions map of a project, opened on one of its decisions. */
export function decisionOnMapPath(team: string, id: string): string {
  return `${DECISIONS_PATH}?${new URLSearchParams({ project: team, decision: id }).toString()}`;
}
export const CREATE_PATH = "/create";
export const HISTORY_PATH = "/history";

// The sections of earlier versions and where they are now (P15.21): Team split
// into Members, Invitations and Gates; Connections and Repos merged into Setup;
// the Organizations page became a section.
const MOVED: Record<string, SettingsSection> = {
  team: "members",
  connections: "setup",
  repos: "setup",
};
const MOVED_PATHS: Record<string, SettingsSection> = {
  ...Object.fromEntries(Object.entries(MOVED).map(([old, section]) => [`/settings/${old}`, section])),
  "/organizations": "organizations",
};

const PAGES = {
  [START_PATH]: "start",
  "/sign": "sign",
  "/register": "register",
  "/settings": "settings",
  ...Object.fromEntries(SETTINGS_SECTIONS.map((section) => [settingsPath(section), "settings"])),
  ...Object.fromEntries(Object.keys(MOVED_PATHS).map((path) => [path, "settings"])),
  "/invite": "invite",
  "/join": "join",
  [BOARD_PATH]: "board",
  [PROGRESS_PATH]: "progress",
  [DECISIONS_PATH]: "decisions",
  [CREATE_PATH]: "create",
  [HISTORY_PATH]: "history",
} as Record<string, Exclude<Route, { team: string }>["page"]>;

// The paths of the pages above; the node serves index.html at each of them
// (WEB_PAGES), so a reload or a link opens the page (web.test.ts checks both lists).
export const APP_PATHS: readonly string[] = Object.keys(PAGES);

function isSection(value: string | null): value is SettingsSection {
  return (SETTINGS_SECTIONS as readonly (string | null)[]).includes(value);
}

// A section by its name, today's or an earlier version's (`team` is Members).
function sectionNamed(value: string | null): SettingsSection | null {
  if (isSection(value)) {
    return value;
  }
  return value !== null && Object.hasOwn(MOVED, value) ? (MOVED[value] ?? null) : null;
}

// The section of a Settings path, an earlier version's path included; `/settings`
// with the query of P15.16 also names one (`?section=team`), else My account.
export function settingsSection(pathname: string, search = ""): SettingsSection {
  if (Object.hasOwn(MOVED_PATHS, pathname)) {
    return MOVED_PATHS[pathname] ?? "account";
  }
  const part = pathname.startsWith("/settings/") ? pathname.slice("/settings/".length) : null;
  if (isSection(part)) {
    return part;
  }
  return sectionNamed(new URLSearchParams(search).get("section")) ?? "account";
}

// The path a URL of an earlier version moved to, or null where it did not move:
// `/settings` and `/settings?section=<section>` (P15.16) are now
// `/settings/<section>` (P15.17); `/settings/team`, `/settings/connections`,
// `/settings/repos` and `/organizations` are now Members, Setup and
// Organizations (P15.21). The fragment is kept by the caller: it may hold the
// entry code of a link `agatha settings` printed.
export function redirectPath(pathname: string, search: string): string | null {
  if (pathname === "/settings" || pathname === "/settings/" || Object.hasOwn(MOVED_PATHS, pathname)) {
    return settingsPath(settingsSection(pathname, search));
  }
  return null;
}

// The views of the Work area (P15.17), each a subsection of the sidebar: the
// next task and the whole queue (`/board?view=queue`), the Board's columns
// (`/board`) and the list of initiatives (`/board?view=initiatives`). History
// and Drafts are their own pages.
export type WorkView = "board" | "queue" | "initiatives";

export function workView(search: string): WorkView {
  const view = new URLSearchParams(search).get("view");
  return view === "queue" || view === "initiatives" ? view : "board";
}

export function workPath(view: WorkView): string {
  return view === "board" ? BOARD_PATH : `${BOARD_PATH}?view=${view}`;
}

// A task opened from a Work view carries that view, the Board's filters
// included, in `from` (P15.19), and its project (P15.25): the Task view links
// back to it and the sidebar marks it. Only the Work view's own parameters are
// kept, so a crafted `from` cannot point anywhere else.
const FROM_PARAMS = ["view", "project", "initiative", "owner", "q", "group"];

export function taskFrom(team: string, id: string, from: string): string {
  return `${taskPath(team, id)}?${new URLSearchParams({ from }).toString()}`;
}

export function workFrom(search: string): { view: WorkView; path: string } | null {
  const from = new URLSearchParams(search).get("from");
  const [pathname, query] = from === null ? [null, ""] : [from.split("?")[0], from.split("?")[1] ?? ""];
  if (pathname !== BOARD_PATH) {
    return null;
  }
  const given = new URLSearchParams(query);
  const kept = new URLSearchParams();
  for (const name of FROM_PARAMS) {
    const value = given.get(name);
    if (value !== null && value !== "") {
      kept.set(name, value);
    }
  }
  const rest = kept.toString();
  return { view: workView(query), path: rest === "" ? BOARD_PATH : `${BOARD_PATH}?${rest}` };
}

const ENTITY = /^\/t\/([^/]+)\/(decisions|tasks|initiatives)\/([^/]+)$/;
const ENTITIES = { decisions: "decision", tasks: "task", initiatives: "initiative" } as const;
export const ENTITY_KINDS = Object.keys(ENTITIES);

function decoded(part: string): string | null {
  try {
    return decodeURIComponent(part);
  } catch {
    return null;
  }
}

export function route(pathname: string): Route {
  const page = Object.hasOwn(PAGES, pathname) ? PAGES[pathname] : undefined;
  if (page !== undefined) {
    return { page };
  }
  const found = ENTITY.exec(pathname);
  const team = found?.[1] === undefined ? null : decoded(found[1]);
  const id = found?.[3] === undefined ? null : decoded(found[3]);
  if (team === null || id === null) {
    return { page: "inbox" };
  }
  return { page: ENTITIES[(found?.[2] ?? "decisions") as keyof typeof ENTITIES], team, id };
}

// Whether `pathname` is a page of the app (the node serves index.html there),
// not one of the node's API routes or files.
export function isAppPath(pathname: string): boolean {
  return pathname === "/" || Object.hasOwn(PAGES, pathname) || ENTITY.test(pathname);
}

export function decisionPath(team: string, id: string): string {
  return `/t/${encodeURIComponent(team)}/decisions/${encodeURIComponent(id)}`;
}

export function taskPath(team: string, id: string): string {
  return `/t/${encodeURIComponent(team)}/tasks/${encodeURIComponent(id)}`;
}

export function initiativePath(team: string, id: string): string {
  return `/t/${encodeURIComponent(team)}/initiatives/${encodeURIComponent(id)}`;
}

// The anchor a History shows: a file or a symbol of a repository, at any commit
// and line (the node lists the events whose anchors hold these fields).
export type HistoryAnchor = { kind: "file"; repo: string; path: string } | { kind: "symbol"; repo: string; symbol: string };

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

// The History anchor of an anchor of the log: a file or a symbol, without its
// commit and line; null for any other anchor.
export function historyAnchor(anchor: unknown): HistoryAnchor | null {
  if (typeof anchor !== "object" || anchor === null || Array.isArray(anchor)) {
    return null;
  }
  const a = anchor as Record<string, unknown>;
  const repo = text(a.repo);
  const path = text(a.path);
  const symbol = text(a.symbol);
  if (repo === null) {
    return null;
  }
  if (a.kind === "file" && path !== null) {
    return { kind: "file", repo, path };
  }
  if (a.kind === "symbol" && symbol !== null) {
    return { kind: "symbol", repo, symbol };
  }
  return null;
}

export function historyPath(team: string, anchor: HistoryAnchor): string {
  const params = new URLSearchParams({ team, kind: anchor.kind, repo: anchor.repo });
  if (anchor.kind === "file") {
    params.set("path", anchor.path);
  } else {
    params.set("symbol", anchor.symbol);
  }
  return `${HISTORY_PATH}?${params.toString()}`;
}

// The team and anchor of a History page's query; either may be missing.
export function historyQuery(search: string): { team: string | null; anchor: HistoryAnchor | null } {
  const params = new URLSearchParams(search);
  const anchor = historyAnchor({
    kind: params.get("kind"),
    repo: params.get("repo"),
    path: params.get("path"),
    symbol: params.get("symbol"),
  });
  return { team: text(params.get("team")), anchor };
}

// The Sign page for a draft made on another page, which it links back to.
export function signPath(short: string, back?: string): string {
  const params = new URLSearchParams({ draft: short });
  if (back !== undefined) {
    params.set("back", back);
  }
  return `/sign?${params.toString()}`;
}

export interface Back {
  page: "decision" | "task" | "initiative" | "settings" | "team" | "connections" | "integrations" | "board" | "start";
  path: string;
}

// The page a Sign page link goes back to: only a decision, a task or an
// initiative of this app, rebuilt from its parts, Settings, the Board or Get started, so a
// crafted `back` cannot point anywhere else.
export function backFrom(search: string): Back | null {
  const back = new URLSearchParams(search).get("back");
  const [pathname, query] = back === null ? [null, ""] : [back.split("?")[0] ?? "", back.split("?")[1] ?? ""];
  const target = pathname === null ? null : route(pathname);
  if (target?.page === "decision") {
    return { page: "decision", path: decisionPath(target.team, target.id) };
  }
  if (target?.page === "task") {
    return { page: "task", path: taskPath(target.team, target.id) };
  }
  if (target?.page === "initiative") {
    return { page: "initiative", path: initiativePath(target.team, target.id) };
  }
  if (target?.page === "settings") {
    // The Sign page names where a draft was made: My account, Setup (its
    // Connections part) or a section of what was Team.
    const section = settingsSection(pathname ?? "", query);
    const page =
      section === "account"
        ? "settings"
        : section === "setup"
          ? "connections"
          : section === "integrations"
            ? "integrations"
            : "team";
    return { page, path: settingsPath(section) };
  }
  if (target?.page === "board") {
    // The Work view it came from (Next and queue confirms a queue, P15.18).
    return { page: "board", path: workPath(workView(query)) };
  }
  if (target?.page === "start") {
    return { page: "start", path: START_PATH };
  }
  return null;
}

// The command that opens the page at `where` and signs the browser in to the
// local node once (cmd_open and its PAGES in node/src/agatha_node/cli.py).
export function linkCommand(where: Route): string {
  switch (where.page) {
    case "sign":
    case "settings":
      return `agatha ${where.page}`;
    case "board":
    case "history":
    case "start":
      return `agatha open ${where.page}`;
    case "decision":
    case "task":
    case "initiative":
      return `agatha open ${where.id} --project ${where.team}`;
    default:
      return "agatha inbox";
  }
}
