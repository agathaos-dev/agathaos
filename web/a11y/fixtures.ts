// Fixture states of the node for the accessibility checks: what each view reads,
// typed against src/api.ts so a change of shape fails typecheck here first. The
// full inbox is the one recorded from tm_example (src/fixtures); the rest is
// made up, with an item of every kind the views draw.

import type {
  AccountSession,
  BoardView,
  DecisionView,
  DraftSummary,
  GatesView,
  HistoryView,
  InboxItem,
  InitiativeView,
  InvitationInfo,
  InvitationState,
  MembersView,
  NodeInfo,
  Onboarding,
  OnboardingStep,
  TaskView,
} from "../src/api";
import recorded from "../src/fixtures/inbox-tm_example-2026-10-29.json";

export const TEAM = "tm_acme";
export const ORG = "org_acme";
// A second project of the organization: with two, the Work views show a selector.
export const TEAM_2 = "tm_acme_web";
export const PERSON = "p_luis";
const id = (c: string) => `sha256:${c.repeat(64)}`;
export const DECISION = id("d");
export const TASK = id("2");
export const INITIATIVE = id("1");
const OTHER_TASK = id("3");
const SESSION = id("5");
const GATE = id("9");
const EVALUATION = id("e");
const MS = 1792569600000;
const AGENT = { kind: "agent", person: PERSON, tool: "claude-code" };
const LUIS = { kind: "person", person: PERSON };
export const FILE = { kind: "file", repo: "github.com/acme/api", path: "src/pay.py", commit: "c0ffee1234" };

export const INFO: NodeInfo = {
  node: "n_luis_mac",
  version: "0.0.0",
  teams: [ORG, TEAM],
  kinds: { [ORG]: "organization", [TEAM]: "project" },
  persons: { [ORG]: PERSON, [TEAM]: PERSON },
  web: true,
  hosted: null,
  organizations: { [ORG]: [ORG, TEAM] },
  signed_in: true,
};

// The same node with two projects in the organization (P15.25 fix).
export const TWO_PROJECTS_INFO: NodeInfo = {
  ...INFO,
  teams: [ORG, TEAM, TEAM_2],
  kinds: { [ORG]: "organization", [TEAM]: "project", [TEAM_2]: "project" },
  persons: { [ORG]: PERSON, [TEAM]: PERSON, [TEAM_2]: PERSON },
  organizations: { [ORG]: [ORG, TEAM, TEAM_2] },
};

// A hosted node before anyone signs in: the sign-in page.
export const HOSTED_INFO: NodeInfo = {
  node: "n_server",
  version: "0.0.0",
  teams: [TEAM],
  persons: {},
  web: true,
  hosted: "https://app.example.test",
};

// The signed-in devices of the person on a hosted node (Settings).
export const ACCOUNT_SESSIONS: AccountSession[] = [
  {
    id: "as_laptop",
    device: "Laptop browser",
    logins: [{ team: TEAM, person: PERSON, key: "k_luis_1" }],
    created_ms: 1792569600000,
    used_ms: 1792656000000,
    expires_ms: 1793260800000,
    current: true,
  },
  {
    id: "as_phone",
    device: "Phone browser",
    logins: [{ team: TEAM, person: PERSON, key: "k_luis_1" }],
    created_ms: 1792569600000,
    used_ms: 1792600000000,
    expires_ms: 1793204800000,
    current: false,
  },
];

export const FULL_INBOX: InboxItem[] = recorded.items as InboxItem[];

const ALTERNATIVES = [
  { id: "a", title: "Files", rule: { kind: "must_not_depend", from: "src/drafts/**", to: "src/db/**" } },
  { id: "b", title: "SQLite" },
];

export const DECISION_VIEW: DecisionView = {
  id: DECISION,
  decision: {
    subject: "Where drafts live",
    scope: INITIATIVE,
    alternatives: ALTERNATIVES,
    recommended: "a",
    proposed_by: AGENT,
    history: [],
    supersedes: {},
    replaces: [],
    state: "proposed",
  },
  scope_title: "Phase 4",
  proposed: { actor: AGENT, ms: MS },
  anchors: [FILE],
  rule: null,
  rationale: {
    state: "available",
    text: "Drafts are short-lived.\n\n- **Files** need no migration.\n- SQLite needs a schema.",
    by: AGENT,
    ms: MS,
  },
  implemented_by: [{ id: TASK, title: "Task view", state: "in_progress" }],
  rule_version: null,
  steps: [],
  chain: [{ id: DECISION, subject: "Where drafts live", state: "proposed", scope: INITIATIVE, alternatives: ALTERNATIVES, replaces: [] }],
  gates: {},
  keys: {},
  targets: {},
  tasks: [{ id: TASK, title: "Task view", state: "in_progress" }],
  person: PERSON,
  actions: ["decision.signed", "decision.rejected"],
  replacements: [],
  drafts: [],
};

export const TASK_VIEW: TaskView = {
  id: TASK,
  task: {
    initiative: INITIATIVE,
    title: "Task view",
    state: "blocked",
    sessions: [SESSION],
    evidence: [id("4")],
    prs: [{ repo: "github.com/acme/api", number: 7, state: "open" }],
    implements: [DECISION],
    blocked_by: [OTHER_TASK],
  },
  initiative_title: "Phase 4",
  brief: {
    state: "available",
    text: "## Scope\n\nShow one task.\n\n## Acceptance\n\n- [ ] Its timeline, in log order.\n- [x] Its state, computed.",
    by: LUIS,
    ms: MS,
  },
  implements: [
    {
      id: DECISION,
      subject: "Where drafts live",
      scope: INITIATIVE,
      state: "signed",
      alternatives: ALTERNATIVES,
      recommended: "a",
      choice: "a",
      chosen: ALTERNATIVES[0],
      in_force: true,
      implementation: "in_progress",
      rationale: { state: "unavailable", reason: "no_access" },
    },
  ],
  open_questions: [{ id: id("6"), subject: "Who may cancel a task", scope: INITIATIVE, state: "proposed", why: ["initiative"] }],
  depends_on: [
    { dependency: id("7"), state: "confirmed", origin: "proposed", task: OTHER_TASK, title: "Board", task_state: "in_progress" },
  ],
  blocks: [],
  basis: [{ code: "blocked_by", task: OTHER_TASK, state: "in_progress" }],
  timeline: [
    { id: TASK, type: "task.created", actor: LUIS, ms: MS, data: { initiative: INITIATIVE, title: "Task view" } },
    { id: SESSION, type: "session.started", actor: AGENT, ms: MS + 1000, data: { task: TASK, trace_level: 2 } },
    {
      id: id("8"),
      type: "attempt.recorded",
      actor: AGENT,
      ms: MS + 2000,
      data: { session: SESSION, result: "discarded", anchors: [], note: "too slow" },
    },
    { id: id("4"), type: "evidence.recorded", actor: AGENT, ms: MS + 3000, data: { session: SESSION, kind: "tests", result: "passed" } },
    {
      id: EVALUATION,
      type: "gate.evaluated",
      actor: { kind: "system", node: "n_ci", source: "agatha-scan" },
      ms: MS + 4000,
      data: { gate: GATE, target: TASK, result: "failed", violations: [] },
    },
    { id: id("f"), type: "session.ended", actor: AGENT, ms: MS + 5000, data: { session: SESSION } },
  ],
  sessions: {
    [SESSION]: {
      task: TASK,
      actor: AGENT,
      trace_level: 2,
      state: "ended",
      attempts: 1,
      steps: 3,
      ended_by: id("f"),
      summary: { state: "available", text: "Built the timeline; the board is left." },
    },
  },
  evidence: { [id("4")]: { kind: "tests", result: "passed", task: TASK, actor: AGENT, ms: MS + 3000, refs: [] } },
  gate_results: { [GATE]: { [TASK]: { result: "failed", evaluation: EVALUATION } } },
  gates: { [GATE]: { point: "close", strict: false, rules: [DECISION], evaluators: ["k_ci"] } },
  evaluations: {
    [EVALUATION]: {
      id: EVALUATION,
      gate: GATE,
      target: TASK,
      target_key: TASK,
      commit: "c0ffee1234",
      scanner_version: "0.1.0",
      index_hash: id("4"),
      rule_versions: [DECISION],
      result: "failed",
      violations: [],
      actor: { kind: "system", node: "n_ci", source: "agatha-scan" },
      key: "k_ci",
      trusted: true,
      ms: MS + 4000,
    },
  },
  disputes: [],
  keys: { k_ci: { person: PERSON, node: "n_ci", active: true, this_node: false } },
  decisions: [
    {
      id: DECISION,
      subject: "Where drafts live",
      scope: INITIATIVE,
      state: "signed",
      alternatives: ALTERNATIVES,
      recommended: "a",
      choice: "a",
      proposed_by: AGENT,
      history: [id("a")],
      supersedes: {},
      replaces: [],
    },
  ],
  tasks: { [OTHER_TASK]: { title: "Board", state: "in_progress" } },
  anchors: [FILE],
  person: PERSON,
  actions: ["task.cancelled", "task.updated"],
  drafts: [],
};

export const INITIATIVE_VIEW: InitiativeView = {
  id: INITIATIVE,
  initiative: { title: "Phase 4", state: "in_progress", priority: 1, repos: ["github.com/acme/api"] },
  brief: { state: "available", text: "Decisions and tasks in the browser.", by: LUIS, ms: MS },
  tasks: [
    { id: TASK, title: "Task view", state: "blocked" },
    { id: OTHER_TASK, title: "Board", state: "in_progress" },
  ],
  person: PERSON,
  actions: ["initiative.updated", "task.created"],
  decisions: [{ id: DECISION, subject: "Where drafts live", state: "signed" }],
  drafts: [],
};

export const BOARD_VIEW: BoardView = {
  at: null,
  actions: ["initiative.created"],
  initiatives: [
    {
      id: INITIATIVE,
      title: "Phase 4",
      state: "in_progress",
      priority: 1,
      repos: ["github.com/acme/api"],
      actions: ["task.created"],
      decisions: [{ id: DECISION, subject: "Where drafts live", state: "signed" }],
      tasks: [
        { id: TASK, title: "Task view", state: "blocked", prs: [], blocked_by: [OTHER_TASK] },
        { id: OTHER_TASK, title: "Board", state: "in_progress", prs: [{ repo: "github.com/acme/api", number: 7, state: "open" }], blocked_by: [] },
        { id: id("c"), title: "Inbox", state: "done", prs: [{ repo: "github.com/acme/api", number: 5, state: "merged" }], blocked_by: [] },
        { id: id("b"), title: "Runbook", state: "open", prs: [], blocked_by: [] },
      ],
    },
  ],
  queue: {
    person: PERSON,
    proposal: id("0"),
    tasks: [
      { id: OTHER_TASK, title: "Board", state: "in_progress" },
      { id: TASK, title: "Task view", state: "blocked" },
    ],
    confirmed: [{ id: OTHER_TASK, title: "Board", state: "in_progress" }],
  },
};

// A Board of 36 tasks in two initiatives (P15.18): columns longer than the
// window, owners, open decisions, evidence, pull requests and blocked tasks.
const BIG_STATES = ["open", "open", "open", "in_progress", "in_progress", "blocked", "in_review", "done", "deployed", "open", "in_progress", "cancelled"];
const BIG_TITLES = [
  "Retention policy", "Export to CSV", "Audit report", "Webhooks", "Rate limits", "Search", "Billing page", "SAML login",
  "Usage meter", "Error budget", "Backups", "Key rotation", "Invite flow", "Team roles", "Session list", "Dark theme",
  "Locale picker", "Inbox triage", "Batch signing", "Gate rules", "CI evidence", "SARIF upload", "Scanner index", "Repo baseline",
  "Queue order", "Task brief", "Decision chain", "Signal handling", "Relay sync", "Org projects", "Passkey domain", "Draft sync",
];
const OWNERS = [{ person: PERSON, name: "Luis Fuentes" }, { person: "p_ana", name: "Ana Pérez" }, { person: "p_joao", name: "João Silva" }];

// The Board grouped by initiative with a finished initiative listed first by the
// node: 30 done tasks that must not push the open work down (P15.25 fix).
export const FINISHED_FIRST_BOARD_VIEW = (): BoardView => ({
  ...BIG_BOARD_VIEW,
  initiatives: [
    {
      id: `sha256:${"9f".repeat(32)}`,
      title: "Phase 3",
      state: "done",
      priority: 3,
      repos: [],
      decisions: [],
      tasks: Array.from({ length: 30 }, (_, n) => ({
        id: `sha256:${n.toString(16).padStart(64, "d")}`,
        title: `Finished task ${n + 1}`,
        state: "done",
        prs: [],
        blocked_by: [],
        assignee: OWNERS[n % 3]!,
        open_decisions: 0,
        evidence: 1,
      })),
    },
    ...BIG_BOARD_VIEW.initiatives,
  ],
});

export const BIG_BOARD_VIEW: BoardView = {
  ...BOARD_VIEW,
  initiatives: [
    {
      ...BOARD_VIEW.initiatives[0]!,
      tasks: [
        ...BOARD_VIEW.initiatives[0]!.tasks,
        ...BIG_TITLES.slice(0, 20).map((title, n) => ({
          id: id(String.fromCharCode(103 + n)),
          title,
          state: BIG_STATES[n % BIG_STATES.length]!,
          prs: n % 5 === 1 ? [{ repo: "github.com/acme/api", number: 10 + n, state: "open" }] : [],
          blocked_by: BIG_STATES[n % BIG_STATES.length] === "blocked" ? [TASK] : [],
          assignee: n % 4 === 3 ? null : OWNERS[n % 3]!,
          open_decisions: n % 6 === 0 ? 1 : 0,
          evidence: n % 3 === 2 ? 2 : 0,
        })),
      ],
    },
    {
      id: id("e"),
      title: "Phase 5",
      state: "open",
      priority: 2,
      repos: ["github.com/acme/api"],
      actions: ["task.created"],
      decisions: [],
      tasks: BIG_TITLES.slice(20).map((title, n) => ({
        id: id(String.fromCharCode(65 + n)),
        title,
        state: BIG_STATES[(n + 3) % BIG_STATES.length]!,
        prs: [],
        blocked_by: [],
        assignee: OWNERS[(n + 1) % 3]!,
        open_decisions: n % 4 === 0 ? 2 : 0,
        evidence: 0,
      })),
    },
  ],
};

export const HISTORY_VIEW: HistoryView = {
  anchor: { kind: "file", repo: FILE.repo, path: FILE.path },
  events: [
    {
      id: DECISION,
      type: "decision.proposed",
      actor: AGENT,
      clock: { ms: MS },
      data: { subject: "Where drafts live" },
      anchors: [FILE],
      tasks: [],
      decisions: [DECISION],
    },
    {
      id: id("8"),
      type: "attempt.recorded",
      actor: AGENT,
      clock: { ms: MS + 2000 },
      data: { result: "discarded", note: "too slow" },
      anchors: [FILE],
      tasks: [TASK],
      decisions: [],
    },
  ],
  tasks: { [TASK]: { title: "Task view", state: "blocked" } },
  decisions: { [DECISION]: { subject: "Where drafts live", state: "proposed" } },
};

const PASSKEY = {
  key: "k_luis_4237b0bf",
  key_class: "presence" as const,
  person: PERSON,
  registered_by: id("a"),
  active: true,
  actions: ["key.revoked"],
  warnings: ["last_presence_key"],
  this_node: false,
  on_this_node: true,
  name: "MacBook",
  rp_id: "localhost",
  added_ms: MS,
};

function members(team: string, kind: MembersView["kind"], name: string): MembersView {
  return {
    team,
    kind,
    name,
    person: PERSON,
    node: "n_luis_mac",
    actions: ["person.added"],
    roles: ["admin", "decider", "dev", "observer", "client"],
    role_scopes: [
      { scope: kind, title: null },
      { scope: INITIATIVE, title: "Phase 4" },
    ],
    members: [
      {
        person: "p_ana",
        name: "Ana",
        added_by: id("b"),
        roles: [{ scope: INITIATIVE, title: "Phase 4", role: "dev", warnings: [] }],
        keys: [],
        actions: ["key.registered"],
      },
      {
        person: PERSON,
        name: "Luis",
        added_by: id("a"),
        roles: [{ scope: kind, title: null, role: "admin", warnings: ["no_admin_left"] }],
        keys: [
          PASSKEY,
          {
            key: "k_luis_mac",
            key_class: "node",
            person: PERSON,
            node: "n_luis_mac",
            registered_by: id("c"),
            active: true,
            actions: ["key.revoked"],
            warnings: [],
            this_node: true,
            on_this_node: false,
          },
        ],
        actions: ["key.registered"],
      },
    ],
    drafts: [],
  };
}

export const MEMBERS: Record<string, MembersView> = {
  [ORG]: members(ORG, "organization", "Acme"),
  [TEAM]: members(TEAM, "team", "Acme API"),
  [TEAM_2]: members(TEAM_2, "team", "Acme Web"),
};

const RULE_DOC = {
  version: DECISION,
  rule: { kind: "must_not_depend", from: "src/drafts/**", to: "src/db/**" },
  origin: "decision.proposed",
  scope: "team",
  in_force: true,
  subject: "Where drafts live",
  state: "signed",
};

export const GATES: GatesView = {
  at: null,
  team: TEAM,
  person: PERSON,
  actions: ["gate.configured"],
  points: ["merge", "close", "deploy"],
  gates: {
    [GATE]: {
      point: "merge",
      strict: true,
      rules: [{ version: DECISION, in_force: true }],
      enforces: [DECISION],
      evaluators: ["k_ci"],
      results: { "pr:github.com/acme/api#7": { result: "failed", evaluation: EVALUATION } },
      disputes: [],
      configured_by: LUIS,
      ms: MS,
    },
  },
  rules: [RULE_DOC],
  rule_docs: { [DECISION]: RULE_DOC },
  evaluators: ["k_ci"],
  keys: { k_ci: { person: PERSON, node: "n_ci", active: true, this_node: false } },
  targets: {},
  drafts: [],
};

function draft(short: string, type: string, data: Record<string, unknown>, fields: Partial<DraftSummary> = {}): DraftSummary {
  return {
    id: id(short[0] ?? "f"),
    short,
    team: TEAM,
    type,
    person: PERSON,
    data,
    context: {},
    blocked_by: [],
    ready: true,
    created_ms: MS,
    ...fields,
  };
}

// Drafts of every way they are signed: two in one batch, an access event signed
// alone, and one blocked by another.
export const DRAFTS: DraftSummary[] = [
  draft("aaaaaaaa", "decision.signed", { decision: DECISION, choice: "a" }, {
    context: { subject: "Where drafts live", alternatives: ALTERNATIVES },
  }),
  draft("bbbbbbbb", "signal.handled", { signal: id("7"), action: "ack" }, { context: { reason: "Secret in a log" } }),
  draft("cccccccc", "role.granted", { person: "p_ana", role: "dev", scope: INITIATIVE }),
  draft("dddddddd", "task.created", { initiative: INITIATIVE, title: "Runbook" }, {
    blocked_by: [id("c")],
    ready: false,
    content: { kind: "brief", text: "Write the runbook." },
  }),
];

export const INVITATION: InvitationInfo = {
  token: "invitation-token",
  team: TEAM,
  name: "Ana",
  person: "p_ana",
  invited_by: PERSON,
  origin: "http://localhost:7340",
  rp_id: "localhost",
};

// Invitations sent from Settings (P15.5): one waiting, one used, one expired.
export const INVITATIONS: InvitationState[] = [
  { person: "p_ana", invited_by: PERSON, state: "sent", issued_ms: MS, expires_ms: MS + 86400000 },
  { person: "p_bea", invited_by: PERSON, state: "used", issued_ms: MS, expires_ms: MS + 86400000, used_ms: MS + 1000 },
  { person: "p_carl", invited_by: PERSON, state: "expired", issued_ms: MS - 172800000, expires_ms: MS - 86400000 },
];

// Add a server half done: its origin added and its person an observer, so the
// next step asks for the server's request token.
export const MEMBERS_WITH_SERVER: MembersView = {
  ...members(TEAM, "team", "Acme API"),
  origins: ["http://localhost:7340", "https://app.example.test"],
};
MEMBERS_WITH_SERVER.members = [
  ...MEMBERS_WITH_SERVER.members,
  {
    person: "p_agatha_server",
    name: "Agatha server",
    added_by: id("8"),
    roles: [{ scope: "team", title: null, role: "observer", warnings: [] }],
    keys: [],
    actions: ["key.registered"],
  },
];

// Get started (P15.5): the first run at each of its steps, from an empty node.
const STEPS: OnboardingStep["step"][] = ["organization", "project", "repository", "passkey", "session", "decision"];

export function onboarding(current: OnboardingStep["step"] | null, at: Partial<OnboardingStep> = {}): Onboarding {
  const reached = current === null ? STEPS.length : STEPS.indexOf(current);
  const steps = STEPS.map((step, n): OnboardingStep => {
    const done = n < reached;
    const base: OnboardingStep = { step, state: done ? "done" : "todo", organization: ORG, project: TEAM };
    const facts: Partial<OnboardingStep> = {
      repository: { repos: ["github.com/acme/api"], linked: done ? ["github.com/acme/api"] : [] },
      passkey: { person: PERSON, keys: done ? ["k_luis_4237b0bf"] : [] },
      session: { task: null, initiatives: [], sessions: [] },
      decision: { proposed: [] },
    }[step as string] ?? {};
    return { ...base, ...facts, ...(step === current ? at : {}) };
  });
  return { hosted: false, steps, current };
}

// A node that holds no log yet.
export const EMPTY_INFO: NodeInfo = { ...INFO, teams: [], persons: {}, organizations: {} };
