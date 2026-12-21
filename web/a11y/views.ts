// Every view of the app, in a fixture state, for the accessibility checks
// (views.a11y.tsx runs axe on each in both themes). To check a new view, add an
// entry: the path the app opens, the node routes it reads, and a text that shows
// it finished loading. A route the view calls that is not listed fails the check,
// so the fixture stays complete.

import type { NodeInfo, Onboarding } from "../src/api";
import PROGRESS from "../src/fixtures/progress.json";
import DECISION_GRAPH from "../src/fixtures/decision-graph.json";
import DECISION_AFTER from "../src/fixtures/decision-after.json";
import DECISION_LINEAGE from "../src/fixtures/decision-graph-lineage.json";
import DECISION_LED_TO from "../src/fixtures/decision-led-to.json";
import RETURN_PLANS from "../src/fixtures/decision-return-plan.json";
import type { DecisionAfterView, DecisionGraphView, MembersView, ProgressView, ReturnPlanView } from "../src/api";
import { translator } from "../src/i18n";
import {
  ACCOUNT_SESSIONS,
  BOARD_VIEW,
  BIG_BOARD_VIEW,
  FINISHED_FIRST_BOARD_VIEW,
  DECISION,
  DECISION_VIEW,
  DRAFTS,
  FILE,
  FULL_INBOX,
  GATES,
  HISTORY_VIEW,
  HOSTED_INFO,
  INFO,
  INITIATIVE,
  INITIATIVE_VIEW,
  EMPTY_INFO,
  INVITATION,
  INVITATIONS,
  MEMBERS,
  MEMBERS_WITH_SERVER,
  ORG,
  PERSON,
  TASK,
  TASK_VIEW,
  TEAM,
  TEAM_2,
  TWO_PROJECTS_INFO,
  onboarding,
} from "./fixtures";

const PROGRESS_VIEW = PROGRESS as ProgressView;
const GRAPH = DECISION_GRAPH as DecisionGraphView;
const AFTER = DECISION_AFTER as Record<string, DecisionAfterView>;
// The decision of the map's fixture with the longest "What came after" (Pick).
const LONGEST_AFTER = GRAPH.decisions.find((d) => d.subject === "Pick")?.id ?? "";
// The map by area (core's graph of the Lineage log, record 0198), and Tune the
// store, which three decisions led to.
const AREAS = DECISION_LINEAGE as DecisionGraphView;
const TUNE = AREAS.decisions.find((d) => d.subject === "Tune the store")?.id ?? "";
// As many columns as tm_example's areas (task 5/6 on the real log: docs, node,
// spec, core, web, other, (root), server, scanner, .github), one per decision.
const AREA_IDS = ["docs", "node", "spec", "core", "web", "other", "(root)", "server", "scanner", ".github"];
const TEN_AREAS: DecisionGraphView = {
  ...AREAS,
  decisions: AREAS.decisions.map((d, n) => ({ ...d, area: AREA_IDS[n % AREA_IDS.length] })),
  areas: AREA_IDS.map((id, n) => ({ id, decisions: AREAS.decisions.filter((_, m) => m % AREA_IDS.length === n).length })),
};
// The list as a real log fills it (record 0201): subjects and alternatives that run
// to paragraphs, and initiative titles as long as tm_example's and
// lab-data's, one of them in Spanish.
const LONG_TITLES: DecisionGraphView = {
  ...GRAPH,
  initiatives: Object.fromEntries(
    Object.entries(GRAPH.initiatives).map(([id, initiative], n) => [
      id,
      {
        ...initiative,
        title:
          n === 0
            ? "Phase 15 — UI/UX of the open web app: design system, sign-in, signing, inbox, onboarding"
            : "Ingesta de datos de laboratorio: conectores, normalización y validación de resultados",
      },
    ]),
  ),
  decisions: GRAPH.decisions.map((d) => ({
    ...d,
    subject: `${d.subject}: where the log of a project with several repositories keeps its decisions, and who reads them before the next merge`,
    chosen: d.chosen === null ? null : `${d.chosen}, kept in the repository the customer owns, with one log per project and the server as one more node`,
  })),
};
// The node's plan of a return to it (node/tests/test_web_return_fixture.py).
export const RETURN_PLAN = (RETURN_PLANS as Record<string, ReturnPlanView>)[LONGEST_AFTER] as ReturnPlanView;
// Luis as a decider and dev of the project: he may return to a decision.
const DECIDER: MembersView = {
  ...(MEMBERS[TEAM] as MembersView),
  members: (MEMBERS[TEAM] as MembersView).members.map((m) =>
    m.person === PERSON
      ? { ...m, roles: [...m.roles, ...["decider", "dev"].map((role) => ({ scope: "team", title: null, role, warnings: [] }))] }
      : m,
  ),
};

// What the node answers: a JSON body (status 200), or a status and body.
export type Answer = unknown | { status: number; body: unknown };
// Keyed by `METHOD /path`, the query left out.
export type Routes = Record<string, Answer | ((body: unknown) => Answer)>;

export interface View {
  name: string;
  path: string;
  // false: this browser holds no session (sign-in, invitation, a link that expired).
  signedIn?: boolean;
  routes: Routes;
  // Shown once the view has loaded.
  ready: string;
}

export function reply(status: number, body: unknown): Answer {
  return { status, body };
}

const inbox = (team: string, items: unknown[]) => ({
  [`GET /api/t/${team}/inbox/${PERSON}`]: { person: PERSON, at: null, items },
});

const PASSWORD_PROVIDERS: Routes = {
  "GET /api/login/providers": { providers: [{ name: "passkey" }, { name: "password", login: "/api/login/password" }] },
};

// What every signed-in page reads: the node and the inbox count in the navigation.
function signedIn(items: unknown[] = [], info: NodeInfo = INFO): Routes {
  return {
    "GET /api": info,
    "GET /api/account/sessions": { sessions: ACCOUNT_SESSIONS },
    // A hosted server offers passwords too (record 0203): My account shows the Password section.
    ...(info.hosted
      ? { ...PASSWORD_PROVIDERS, "GET /api/account/password": { username: "luis", can_set: true } }
      : { "GET /api/login/providers": reply(404, { detail: "not hosted" }) }),
    "GET /api/onboarding": { hosted: false, steps: [], current: null },
    // The navigation reads what the person may sign, to show Team to admins (P15.16).
    ...Object.fromEntries(info.teams.filter((team) => MEMBERS[team] !== undefined).map((team) => [`GET /api/t/${team}/members`, MEMBERS[team]])),
    // And each project's board, to show Create to a person who may create (P15.25).
    ...Object.fromEntries(info.teams.map((team) => [`GET /api/t/${team}/board`, team === TEAM ? BOARD_VIEW : { at: null, initiatives: [] }])),
    ...inbox(ORG, []),
    ...inbox(TEAM, items),
  };
}

const encoded = encodeURIComponent;

// Invitations by email and a first passkey (P15.13, node/src/agatha_node/invites.py).
const HOSTED_SIGNED_IN: NodeInfo = { ...HOSTED_INFO, persons: { [TEAM]: PERSON } };
const EMAIL_INVITATIONS = [
  { id: "ei_1", team: TEAM, person: "p_ana", email: "ana@example.com", invited_by: PERSON, issued_ms: 1792569600000, expires_ms: 1793174400000, used_ms: null, state: "sent" },
  { id: "ei_2", team: TEAM, person: "p_bea", email: "bea@example.com", invited_by: PERSON, issued_ms: 1792569600000, expires_ms: 1793174400000, used_ms: 1792569700000, state: "used" },
];
// Invitations whose link the admin copied: no address (decision a1be013a).
const COPIED_INVITATIONS = EMAIL_INVITATIONS.map((i) => ({ ...i, email: "" }));
const REGISTRATION = {
  draft: "sha256:" + "d".repeat(64),
  short: "dddddddd",
  person: "p_dora",
  key: "k_dora_1",
  device: "Chrome on macOS",
  fingerprint: "1a2b 3c4d 5e6f 7a8b 9c0d",
  created_ms: 1792569600000,
};
// Settings > Integrations > ClickUp (docs/decisions/0188): one workspace, space and
// list, so the picker opens on the list's tasks.
const CLICKUP_TASK = { status: "to do", closed: false, url: "https://app.clickup.com/t/86a1", tags: [], assignees: [], imported: false, proposed: false, worked: false };
const CLICKUP = {
  [`GET /api/t/${TEAM}/clickup`]: {
    configured: true,
    can_import: true,
    initiatives: [{ id: INITIATIVE, title: "Phase 4" }],
    defaults: {},
    import_max: 32,
    workspaces: [{ id: "9001", name: "Acme" }],
  },
  [`GET /api/t/${TEAM}/clickup/workspaces/9001`]: { spaces: [{ id: "7001", name: "Product" }] },
  [`GET /api/t/${TEAM}/clickup/spaces/7001`]: { folders: [{ id: "6001", name: "Roadmap", lists: [{ id: "5001", name: "Sprint 1" }] }], lists: [], tags: ["backend"] },
  [`GET /api/t/${TEAM}/clickup/lists/5001`]: { statuses: [{ status: "to do", type: "open" }], members: [{ id: "101", name: "Ana" }], default_initiative: null, working_status: null },
  [`GET /api/t/${TEAM}/clickup/lists/5001/tasks`]: {
    page: 0,
    last_page: false,
    tasks: [
      { ...CLICKUP_TASK, id: "86a1", name: "Sign in with passkeys", tags: ["backend"], assignees: ["Ana"] },
      { ...CLICKUP_TASK, id: "86a2", name: "Board columns", imported: true, proposed: true },
      { ...CLICKUP_TASK, id: "86a4", name: "Tests for sign-in", parent: { id: "86a1", name: "Sign in with passkeys" } },
    ],
  },
};
// Settings > Integrations > Shortcut (docs/decisions/0192): the token's workspace,
// shown beside ClickUp; the picker waits for a team, epic, iteration or search.
const SHORTCUT = {
  [`GET /api/t/${TEAM}/shortcut`]: {
    configured: true,
    can_import: true,
    initiatives: [{ id: INITIATIVE, title: "Phase 4" }],
    defaults: {},
    import_max: 32,
    workspace: "Acme",
  },
  [`GET /api/t/${TEAM}/shortcut/workspace`]: {
    teams: [{ id: "5f0a1b2c-0000-4000-8000-000000000001", name: "Payments" }],
    epics: [{ id: 500, name: "Card retries", done: false }],
    iterations: [{ id: 7, name: "Sprint 7", status: "started" }],
    states: [{ id: 500001, name: "Backlog", type: "unstarted", workflow: "Engineering" }],
    labels: ["backend"],
    members: [{ id: "6a0b1c2d-0000-4000-8000-0000000000a1", name: "Ana" }],
  },
};
const en = translator("en");
const FINISHED = en("start.finished").slice(0, 20);
const HOSTED = en("start.hosted").slice(0, 20);

// Get started at each step of the first run (P15.5), and on a hosted node.
// The last item is a text that shows the step loaded ("Get started" alone is
// also the navigation link).
const START: [string, Onboarding, NodeInfo, string][] = [
  ["empty node", onboarding("organization"), EMPTY_INFO, "Step 1 of 6"],
  ["project", onboarding("project"), INFO, "Step 2 of 6"],
  ["repository", onboarding("repository"), INFO, "agatha repo link"],
  ["passkey", onboarding("passkey"), INFO, "Step 4 of 6"],
  ["first initiative", onboarding("session"), INFO, "Step 5 of 6"],
  ["first task", onboarding("session", { initiatives: [{ id: INITIATIVE, title: "Phase 4" }] }), INFO, "Step 5 of 6"],
  ["agent session", onboarding("session", { task: TASK }), INFO, "agatha session start"],
  ["first decision", onboarding("decision", { proposed: [DECISION] }), INFO, "Step 6 of 6"],
  ["finished", onboarding(null), INFO, FINISHED],
  ["hosted node", { hosted: true, steps: [], current: null }, INFO, HOSTED],
];

export const VIEWS: View[] = [
  { name: "inbox, empty", path: "/", routes: signedIn(), ready: "Nothing in your inbox." },
  { name: "inbox, full", path: "/", routes: signedIn(FULL_INBOX), ready: "CI on GitHub Actions is blocked by billing" },
  {
    name: "decision",
    path: `/t/${TEAM}/decisions/${encoded(DECISION)}`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/decisions/${DECISION}`]: DECISION_VIEW },
    ready: "Drafts are short-lived",
  },
  {
    name: "task",
    // Opened from a Board card, with a filter: the back link and Board marked (P15.19).
    path: `/t/${TEAM}/tasks/${encoded(TASK)}?from=${encodeURIComponent("/board?q=task")}`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/tasks/${TASK}`]: TASK_VIEW },
    ready: "Built the timeline",
  },
  {
    name: "initiative",
    path: `/t/${TEAM}/initiatives/${encoded(INITIATIVE)}`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/initiatives/${INITIATIVE}`]: INITIATIVE_VIEW },
    ready: "Decisions and tasks in the browser",
  },
  {
    name: "board",
    path: `/board?project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${ORG}/board`]: { at: null, initiatives: [] }, [`GET /api/t/${TEAM}/board`]: BOARD_VIEW },
    ready: "Runbook",
  },
  {
    name: "progress",
    path: `/progress?project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/progress`]: PROGRESS_VIEW },
    ready: "Whole project",
  },
  {
    name: "progress, one initiative open",
    path: `/progress?project=${TEAM}&initiative=${encodeURIComponent(PROGRESS_VIEW.initiatives[1]?.id ?? "")}`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/progress`]: PROGRESS_VIEW },
    ready: "Pull request merged on",
  },
  {
    name: "decisions, map",
    path: `/decisions?project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/decision-graph`]: GRAPH },
    ready: "9 of 9 decisions shown",
  },
  {
    name: "decisions, one open",
    path: `/decisions?project=${TEAM}&decision=${encodeURIComponent(LONGEST_AFTER)}`,
    routes: {
      ...signedIn(),
      [`GET /api/t/${TEAM}/decision-graph`]: GRAPH,
      [`GET /api/t/${TEAM}/decisions/${LONGEST_AFTER}/after`]: AFTER[LONGEST_AFTER],
      [`GET /api/t/${TEAM}/decisions/${LONGEST_AFTER}/led-to`]: { decision: LONGEST_AFTER, led_to: [] },
    },
    ready: "so there is no commit to revert",
  },
  {
    // "Return to this decision" (task "Decision graph (4/4)"), offered to a decider and dev.
    name: "decisions, return",
    path: `/decisions?project=${TEAM}&decision=${encodeURIComponent(LONGEST_AFTER)}`,
    routes: {
      ...signedIn(),
      [`GET /api/t/${TEAM}/members`]: DECIDER,
      [`GET /api/t/${TEAM}/decision-graph`]: GRAPH,
      [`GET /api/t/${TEAM}/decisions/${LONGEST_AFTER}/after`]: AFTER[LONGEST_AFTER],
      [`GET /api/t/${TEAM}/decisions/${LONGEST_AFTER}/return-plan`]: RETURN_PLAN,
      [`GET /api/t/${TEAM}/decisions/${LONGEST_AFTER}/led-to`]: { decision: LONGEST_AFTER, led_to: [] },
    },
    ready: "A return would revert 5 merges after its point.",
  },
  {
    name: "decisions, by area",
    path: `/decisions?project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/decision-graph`]: AREAS },
    ready: "Path to the present",
  },
  {
    name: "decisions, ten areas",
    path: `/decisions?project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/decision-graph`]: TEN_AREAS },
    ready: "Repository root · 1",
  },
  {
    name: "decisions, by area, one open",
    path: `/decisions?project=${TEAM}&decision=${encodeURIComponent(TUNE)}`,
    routes: {
      ...signedIn(),
      [`GET /api/t/${TEAM}/decision-graph`]: AREAS,
      [`GET /api/t/${TEAM}/decisions/${TUNE}/led-to`]: (DECISION_LED_TO as Record<string, unknown>)[TUNE],
    },
    ready: "builds on: core/store.py",
  },
  {
    name: "decisions, list",
    path: `/decisions?project=${TEAM}&view=list`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/decision-graph`]: GRAPH },
    ready: "Decisions, newest first",
  },
  {
    name: "decisions, list, long titles",
    path: `/decisions?project=${TEAM}&view=list`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/decision-graph`]: LONG_TITLES },
    ready: "Decisions, newest first",
  },
  {
    name: "decisions, list, long titles, one open",
    path: `/decisions?project=${TEAM}&view=list&decision=${encodeURIComponent(LONGEST_AFTER)}`,
    routes: {
      ...signedIn(),
      [`GET /api/t/${TEAM}/decision-graph`]: LONG_TITLES,
      [`GET /api/t/${TEAM}/decisions/${LONGEST_AFTER}/after`]: AFTER[LONGEST_AFTER],
      [`GET /api/t/${TEAM}/decisions/${LONGEST_AFTER}/led-to`]: { decision: LONGEST_AFTER, led_to: [] },
    },
    ready: "so there is no commit to revert",
  },
  {
    name: "board, 36 tasks",
    path: `/board?project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${ORG}/board`]: { at: null, initiatives: [] }, [`GET /api/t/${TEAM}/board`]: BIG_BOARD_VIEW },
    ready: "Retention policy",
  },
  {
    name: "board, grouped by initiative",
    path: `/board?group=initiative&project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${ORG}/board`]: { at: null, initiatives: [] }, [`GET /api/t/${TEAM}/board`]: BIG_BOARD_VIEW },
    ready: "Retention policy",
  },
  {
    name: "board, grouped, finished initiative first",
    path: `/board?group=initiative&project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${TEAM}/board`]: FINISHED_FIRST_BOARD_VIEW() },
    ready: "Retention policy",
  },
  {
    name: "create",
    path: `/create?project=${TEAM}`,
    routes: signedIn(),
    ready: "The why: a goal",
  },
  // With two projects the Work views show a selector, a label holding a select
  // (P15.25 fix): it stays one row, `[project ▾] / Title`.
  {
    name: "board, two projects",
    path: `/board?project=${TEAM}`,
    routes: { ...signedIn([], TWO_PROJECTS_INFO), ...inbox(TEAM_2, []) },
    ready: "Runbook",
  },
  {
    name: "create, two projects",
    path: `/create?project=${TEAM}`,
    routes: { ...signedIn([], TWO_PROJECTS_INFO), ...inbox(TEAM_2, []) },
    ready: "The why: a goal",
  },
  {
    name: "history",
    path: `/history?team=${TEAM}&kind=file&repo=${encoded(FILE.repo)}&path=${encoded(FILE.path)}`,
    routes: {
      ...signedIn(),
      [`GET /api/t/${TEAM}/history`]: HISTORY_VIEW,
    },
    ready: "too slow",
  },
  { name: "drafts to sign", path: "/sign", routes: { ...signedIn(), "GET /api/drafts": { drafts: DRAFTS } }, ready: "Runbook" },
  {
    name: "settings",
    path: "/settings/account",
    routes: {
      ...signedIn(),
      [`GET /api/t/${ORG}/members`]: MEMBERS[ORG],
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      [`GET /api/t/${ORG}/gates`]: { ...GATES, team: ORG, gates: {} },
      [`GET /api/t/${TEAM}/gates`]: GATES,
      [`GET /api/t/${ORG}/invitations`]: { invitations: [] },
      [`GET /api/t/${TEAM}/invitations`]: { invitations: INVITATIONS },
    },
    ready: "MacBook",
  },
  {
    name: "settings, members",
    path: "/settings/members",
    routes: {
      ...signedIn(),
      [`GET /api/t/${ORG}/members`]: MEMBERS[ORG],
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      [`GET /api/t/${ORG}/gates`]: { ...GATES, team: ORG, gates: {} },
      [`GET /api/t/${TEAM}/gates`]: GATES,
      [`GET /api/t/${ORG}/invitations`]: { invitations: [] },
      [`GET /api/t/${TEAM}/invitations`]: { invitations: INVITATIONS },
    },
    ready: "Ana",
  },
  {
    name: "settings, invitations",
    path: "/settings/invitations",
    routes: {
      ...signedIn(),
      [`GET /api/t/${ORG}/members`]: MEMBERS[ORG],
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      [`GET /api/t/${ORG}/gates`]: { ...GATES, team: ORG, gates: {} },
      [`GET /api/t/${TEAM}/gates`]: GATES,
      [`GET /api/t/${ORG}/invitations`]: { invitations: [] },
      [`GET /api/t/${TEAM}/invitations`]: { invitations: INVITATIONS },
    },
    ready: "Add a person from the terminal",
  },
  {
    name: "settings, gates",
    path: "/settings/gates",
    routes: {
      ...signedIn(),
      [`GET /api/t/${ORG}/members`]: MEMBERS[ORG],
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      [`GET /api/t/${ORG}/gates`]: { ...GATES, team: ORG, gates: {} },
      [`GET /api/t/${TEAM}/gates`]: GATES,
      [`GET /api/t/${ORG}/invitations`]: { invitations: [] },
      [`GET /api/t/${TEAM}/invitations`]: { invitations: INVITATIONS },
    },
    ready: "Configure a gate",
  },
  {
    name: "settings, organizations",
    path: "/settings/organizations",
    routes: {
      ...signedIn(),
      [`GET /api/t/${ORG}/members`]: MEMBERS[ORG],
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      [`GET /api/t/${ORG}/gates`]: { ...GATES, team: ORG, gates: {} },
      [`GET /api/t/${TEAM}/gates`]: GATES,
      [`GET /api/t/${ORG}/invitations`]: { invitations: [] },
      [`GET /api/t/${TEAM}/invitations`]: { invitations: INVITATIONS },
    },
    ready: ORG,
  },
  {
    name: "settings, integrations",
    path: "/settings/integrations",
    routes: {
      ...signedIn(),
      [`GET /api/t/${ORG}/members`]: MEMBERS[ORG],
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      ...CLICKUP,
      ...SHORTCUT,
    },
    ready: "Subtask of Sign in with passkeys",
  },
  {
    name: "settings, integrations without a token",
    path: "/settings/integrations",
    routes: {
      ...signedIn(),
      [`GET /api/t/${ORG}/members`]: MEMBERS[ORG],
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      [`GET /api/t/${TEAM}/clickup`]: { ...CLICKUP[`GET /api/t/${TEAM}/clickup`], configured: false, workspaces: undefined },
      [`GET /api/t/${TEAM}/shortcut`]: { ...SHORTCUT[`GET /api/t/${TEAM}/shortcut`], configured: false, workspace: undefined },
    },
    ready: "agatha shortcut token",
  },
  {
    name: "settings, signed-in devices",
    path: "/settings/account",
    routes: {
      ...signedIn([], HOSTED_SIGNED_IN),
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      [`GET /api/t/${TEAM}/gates`]: GATES,
      [`GET /api/t/${TEAM}/invitations`]: { invitations: INVITATIONS },
      [`GET /api/t/${TEAM}/email-invitations`]: { invitations: EMAIL_INVITATIONS, email: false },
    },
    ready: "Phone browser",
  },
  {
    name: "settings, invitations by email",
    path: "/settings/invitations",
    routes: {
      ...signedIn([], HOSTED_SIGNED_IN),
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      [`GET /api/t/${TEAM}/gates`]: GATES,
      [`GET /api/t/${TEAM}/invitations`]: { invitations: [] },
      [`GET /api/t/${TEAM}/email-invitations`]: { invitations: EMAIL_INVITATIONS, email: true },
    },
    ready: "bea@example.com",
  },
  {
    name: "settings, invitations, links to copy",
    path: "/settings/invitations",
    routes: {
      ...signedIn([], HOSTED_SIGNED_IN),
      [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM],
      [`GET /api/t/${TEAM}/gates`]: GATES,
      [`GET /api/t/${TEAM}/invitations`]: { invitations: [] },
      [`GET /api/t/${TEAM}/email-invitations`]: { invitations: COPIED_INVITATIONS, email: false },
    },
    ready: "Sign-in link for a new device",
  },
  {
    name: "inbox, a passkey to approve",
    path: "/",
    routes: {
      ...signedIn([], HOSTED_SIGNED_IN),
      [`GET /api/t/${TEAM}/inbox/${PERSON}`]: { person: PERSON, at: null, items: [], registrations: [REGISTRATION] },
    },
    ready: "Chrome on macOS",
  },
  {
    name: "drafts, a first passkey to create",
    path: "/sign",
    routes: {
      ...signedIn([], HOSTED_SIGNED_IN),
      "GET /api/drafts": { drafts: DRAFTS },
      [`GET /api/t/${TEAM}/passkey`]: { person: PERSON, state: "none", approver: "p_ana" },
    },
    ready: "Create your passkey",
  },
  {
    name: "drafts, a first passkey waiting",
    path: "/sign",
    routes: {
      ...signedIn([], HOSTED_SIGNED_IN),
      "GET /api/drafts": { drafts: DRAFTS },
      [`GET /api/t/${TEAM}/passkey`]: { person: PERSON, state: "waiting", approver: "p_ana", draft: "dddddddd" },
    },
    ready: "waits for p_ana",
  },
  {
    name: "settings, adding a server",
    path: "/settings/setup",
    routes: {
      ...signedIn(),
      [`GET /api/t/${ORG}/members`]: MEMBERS[ORG],
      [`GET /api/t/${TEAM}/members`]: MEMBERS_WITH_SERVER,
      [`GET /api/t/${ORG}/gates`]: { ...GATES, team: ORG, gates: {} },
      [`GET /api/t/${TEAM}/gates`]: GATES,
      [`GET /api/t/${ORG}/invitations`]: { invitations: [] },
      [`GET /api/t/${TEAM}/invitations`]: { invitations: [] },
    },
    ready: "Registered servers",
  },
  {
    name: "settings, appearance",
    path: "/settings/appearance",
    routes: { ...signedIn(), [`GET /api/t/${ORG}/members`]: MEMBERS[ORG], [`GET /api/t/${TEAM}/members`]: MEMBERS[TEAM] },
    ready: "The browser's language",
  },
  {
    name: "work, next and queue",
    path: `/board?view=queue&project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${ORG}/board`]: { at: null, initiatives: [] }, [`GET /api/t/${TEAM}/board`]: BOARD_VIEW },
    ready: "Task view",
  },
  {
    name: "work, initiatives",
    path: `/board?view=initiatives&project=${TEAM}`,
    routes: { ...signedIn(), [`GET /api/t/${ORG}/board`]: { at: null, initiatives: [] }, [`GET /api/t/${TEAM}/board`]: BOARD_VIEW },
    ready: "Phase 4",
  },
  ...START.map(([name, state, info, ready]) => ({
    name: `get started, ${name}`,
    path: "/start",
    routes: { ...signedIn([], info), "GET /api/onboarding": state },
    ready,
  })),
  {
    name: "register",
    path: "/register",
    routes: {
      ...signedIn(),
      "GET /api/drafts": {
        drafts: [{ ...DRAFTS[0], type: "team.created", id: null, short: null, data: { team: TEAM, name: "Acme API" }, ready: false }],
      },
    },
    ready: "Acme API",
  },
  {
    name: "invitation",
    path: "/invite#c=invitation",
    signedIn: false,
    routes: { "POST /api/web/invitation": INVITATION },
    ready: "Ana",
  },
  { name: "sign-in", path: "/", signedIn: false, routes: { "GET /api": HOSTED_INFO, ...PASSWORD_PROVIDERS }, ready: "passkey" },
  {
    name: "invitation by email, not signed yet",
    path: "/join#i=waiting",
    signedIn: false,
    routes: { "POST /api/web/join": reply(409, { detail: "p_luis has not signed your invitation yet" }) },
    ready: "Try again",
  },
  {
    name: "sign-in link expired",
    path: "/join#e=used",
    signedIn: false,
    routes: { "POST /api/login/email/redeem": reply(401, { detail: "this sign-in link was used already" }) },
    ready: "Go to sign-in",
  },
  {
    name: "link expired",
    path: "/#s=used",
    signedIn: false,
    routes: {
      "GET /api": { ...INFO, signed_in: false },
      "POST /api/web/session": reply(401, { detail: "this link was used already or has expired" }),
    },
    ready: "agatha inbox",
  },
  {
    name: "not signed in",
    path: `/t/${TEAM}/tasks/${encoded(TASK)}`,
    signedIn: false,
    routes: { "GET /api": { ...INFO, signed_in: false } },
    ready: "agatha open",
  },
];
