// The node's draft, passkey and invitation routes (node/src/agatha_node/passkeys.py),
// and the inbox, decisions, tasks, initiatives, members, board and history read
// from the core projection (node/src/agatha_node/inbox.py, decisions.py, tasks.py,
// initiatives.py, members.py, gates.py, board.py and history.py).
// The browser carries an account session's cookie (30 days from its last use,
// decision 5f7c3535), which scripts never read; the node's API token never
// reaches the browser. A local node opens it once for the one-use entry code in
// the fragment of a link `agatha open` prints (`#s=`, decision ec1fecee); a
// hosted node (node/src/agatha_node/login.py) at a passkey sign-in. Only an
// invitation carries a token: the one its one-use code (`#c=`) is exchanged for.

import type { Assertion, CreationOptionsJSON, Registration, RequestOptionsJSON } from "./webauthn";

export interface DraftSummary {
  id: string | null;
  short: string | null;
  // The words people compare with what the CLI printed (P15.23), computed by the node.
  phrase?: string | null;
  team: string;
  type: string;
  person: string;
  data: Record<string, unknown>;
  context: Record<string, unknown>;
  blocked_by: string[];
  ready: boolean;
  created_ms: number;
  log_remote?: string;
  // The origins a page may sign it at: the hosted origin, or the team's origins.
  origins?: string[];
  // The origin of the hosted account that keeps this draft (decision bc23c925):
  // it is signed there, on any device signed in to the account.
  kept_by?: string;
  // Decrypted content the event carries (a task's brief, a decision's rationale),
  // when the node attaches it to the draft; never decrypted in the browser.
  content?: DraftContent;
}

// The ClickUp connector as Settings > Integrations shows it (docs/decisions/0188):
// whether the node has a token (never the token), the workspaces it sees, and the
// initiatives the person may import into.
export interface ClickUpStatus {
  configured: boolean;
  can_import: boolean;
  initiatives: { id: string; title: string }[];
  defaults: Record<string, string>;
  import_max: number;
  workspaces?: ClickUpNamed[];
  error?: string;
}

export interface ClickUpNamed {
  id: string;
  name: string;
}

export interface ClickUpSpace {
  folders: (ClickUpNamed & { lists: ClickUpNamed[] })[];
  lists: ClickUpNamed[];
  tags: string[];
}

export interface ClickUpList {
  statuses: { status: string; type: string }[];
  members: ClickUpNamed[];
  default_initiative: string | null;
  // The status a task of the list is set to in ClickUp once worked in Agatha.
  working_status: string | null;
}

export interface ClickUpTask {
  id: string;
  name: string;
  status: string;
  closed: boolean;
  url: string | null;
  tags: string[];
  assignees: string[];
  // Accepted or dismissed in Agatha already: never imported again.
  imported: boolean;
  // A proposal names it (an import whose drafts wait or were discarded).
  proposed: boolean;
  // Worked in Agatha (a person's edit, a session, a PR, a state past open): its
  // ClickUp edits are no longer followed.
  worked: boolean;
  parent?: { id: string; name: string | null };
}

export interface ClickUpTasks {
  tasks: ClickUpTask[];
  page: number;
  last_page: boolean;
}

// The Shortcut picker as Settings > Integrations shows it (docs/decisions/0192):
// whether the node has a token (never the token), the name of its workspace, and
// the initiatives the person may import into.
export interface ShortcutStatus {
  configured: boolean;
  can_import: boolean;
  initiatives: { id: string; title: string }[];
  // Where stories were picked (`epic:500`, `group:<id>`, ...) -> the initiative chosen.
  defaults: Record<string, string>;
  import_max: number;
  workspace?: string;
  error?: string;
}

export interface ShortcutWorkspace {
  teams: { id: string; name: string }[];
  epics: { id: number; name: string; done: boolean }[];
  iterations: { id: number; name: string; status: string }[];
  states: { id: number; name: string; type: string; workflow: string }[];
  labels: string[];
  members: { id: string; name: string }[];
}

export interface ShortcutStory {
  id: number;
  name: string;
  url: string | null;
  state: number | null;
  done: boolean;
  labels: string[];
  owners: string[];
  epic: number | null;
  // Accepted or dismissed in Agatha already: never imported again.
  imported: boolean;
  // A proposal names it (an import whose drafts wait, or a mapped epic's proposal).
  proposed: boolean;
  // Its task is worked in Agatha (record 0191): no longer updated from Shortcut.
  worked: boolean;
}

export interface ShortcutStories {
  stories: ShortcutStory[];
  next: string | null;
}

export interface DraftContent {
  kind: string;
  text?: string;
}

export interface SignResult {
  id: string;
  team: string;
  status: "valid" | "pending" | "invalid";
  reason: string;
  detail: string;
  duplicate: boolean;
  sync_error?: string | null;
  drafts?: DraftSummary[];
}

// The node's plan of a batch (node/src/agatha_node/batch.py): its drafts in
// signing order, the sorted ids the assertion signs, and the request options.
export interface BatchOptions {
  drafts: DraftSummary[];
  batch: string[];
  publicKey: RequestOptionsJSON;
}

// What became of each draft of a batch, in signing order: the node stops at the
// first invalid event and submits none of the drafts after it.
export interface BatchResult {
  id: string;
  short: string;
  type: string;
  status: "valid" | "pending" | "invalid" | "not_submitted";
  reason: string;
  detail: string;
  duplicate: boolean;
}

export interface BatchSigned {
  team: string;
  batch: string[];
  results: BatchResult[];
}

export interface NodeInfo {
  node: string;
  version: string;
  teams: string[];
  // Each log's kind: a project, or an organization's own log (listed in Settings →
  // Organizations, never offered as a project). Older nodes leave it out.
  kinds?: Record<string, "project" | "organization">;
  persons: Record<string, string>;
  web: boolean;
  // The origin of a hosted node, where `persons` lists the person signed in to
  // each team (none before a login); null on a local node.
  hosted?: string | null;
  // A local node's organizations and the logs of each on this node (its own
  // organization log among them).
  organizations?: Record<string, string[]>;
  // A local node: whether this browser holds a session of the node's person.
  signed_in?: boolean;
}

// A new organization (POST /api/organizations): its founder's pending creation,
// signed on the Register page, or on the Sign page with a passkey of this node.
export interface NewOrganization {
  organization: string;
  name: string;
  person: string;
  log_remote: string;
  origins?: string[];
}

// A new project of an organization (POST /api/o/{org}/projects): a new log at
// `log_remote`, or an existing team log on this node (`team`).
export interface NewProject {
  name: string;
  repos: string[];
  project?: string;
  log_remote?: string;
  team?: string;
}

export interface Evidence {
  id: string;
  kind: string;
  result: string;
}

// An event of a conflict as recorded in the log; `titles` names the tasks it lists.
export interface ConflictEvent {
  id: string;
  type: string;
  actor: Record<string, unknown>;
  ms: number;
  data: Record<string, unknown>;
  titles?: Record<string, string>;
  key?: string; // a gate evaluation: the key that signed it,
  trusted?: boolean; // and whether the disputed gate lists it among its evaluators
}

// Who holds a key named by a gate or an evaluation (node/src/agatha_node/gates.py);
// null for a key a gate lists that was never registered in the log.
export interface KeyHolder {
  person: string;
  node: string | null;
  active: boolean;
  this_node: boolean;
}

export type Keys = Record<string, KeyHolder | null>;

// A rule version as core lists it (`rules`): the id of the `rule.defined` or of
// the `decision.proposed` that carries it, with that decision's subject and state.
// `rule` is absent for a decision with rules on its alternatives while none is
// chosen, or when the chosen one carries none. `retired_by` is the `rule.retired`
// that took a defined rule out of force for good; `superseded_by` the decision
// that superseded the one carrying it.
export interface RuleVersion {
  version: string;
  rule?: Record<string, unknown>;
  origin?: string;
  scope?: string;
  scope_title?: string | null;
  in_force: boolean;
  subject?: string;
  state?: string;
  retired_by?: string;
  superseded_by?: string;
}

// One `gate.evaluated` as recorded: its inputs, result and violations, the key
// that signed it and whether the gate trusts that key; `invalid` when core found
// it invalid by authority (an untrusted evaluator of a strict gate). In the
// Decision view, `violations` are those naming the decision's rule and
// `other_violations` counts the rest.
export interface GateEvaluation {
  id: string;
  gate: string;
  target: unknown;
  target_key: string;
  commit: string;
  scanner_version: string;
  index_hash: string;
  rule_versions: string[];
  base?: string; // the merge base a merge gate compared the head with
  evidence?: string[]; // the evidence its evidence rules read
  result: string;
  violations: unknown[];
  other_violations?: number;
  actor: Record<string, unknown>;
  key: string;
  trusted: boolean;
  ms: number;
  invalid?: string;
}

// A `gate_disputed` conflict: evaluations of the same inputs with different
// results, the signals that name them, and the evaluation that resolved it.
export interface GateDispute {
  gate: string;
  target: string;
  events: GateEvaluation[];
  signals: { id: string; state: string }[];
  resolved_by?: GateEvaluation;
}

// A gate as core's projection has it: `evaluators` are its trusted keys.
export interface GateDoc {
  point: string;
  strict: boolean;
  rules: unknown[];
  evaluators?: string[];
}

// An open inbox item as core's projection computed it (docs/specs/01-core.md,
// "Inbox"), with the State documents and the waiting drafts the node attaches.
// A conflict adds the event type that resolves it (`resolution`, absent when
// none can), what the node's person may sign to resolve it (`actions`) and its
// events (`conflict_events`).
export interface InboxItem {
  kind: string;
  subject: string;
  scope: string;
  scope_title?: string | null;
  severity: number;
  opened_by: string;
  ms: number;
  to: string[];
  anchors: unknown[];
  evidence: Evidence[];
  entity?: Record<string, unknown>;
  drafts: WaitingDraft[];
  conflict?: string;
  events?: string[];
  resolution?: string;
  actions?: string[];
  conflict_events?: ConflictEvent[];
  gate?: string;
  target?: unknown;
  result?: string;
  violations?: unknown;
  rules?: string[];
  // Gate items (decision 0088): a dispute's gate and who holds its keys; the rule
  // versions a violation names; the title of a task target.
  gate_doc?: GateDoc;
  keys?: Keys;
  rule_docs?: Record<string, RuleVersion>;
  target_title?: string;
  // Proposals (decision 0116): a queue proposal's person; the titles of the tasks a
  // queue or dependency proposal names. `actions` is then what the node's person
  // may sign on it, from core's `proposal_actions`.
  person?: string;
  task_titles?: Record<string, string>;
  // A folded group of dependency proposals (`dependency_proposals`, decision e0e7a851):
  // the open proposals of one initiative and one proposer, in the projection's order,
  // each dependency as the State shows it, and who proposed them. `actions` is then
  // what the person may sign on all of them at once, as lists.
  proposals?: string[];
  entities?: Record<string, Record<string, unknown>>;
  proposed_by?: Record<string, unknown>;
}

export interface Inbox {
  person: string;
  at: string | null;
  items: InboxItem[];
  // First passkeys of other persons whose registration waits for this person's
  // signature (decision 9fbbca7d): one item each, signed with one assertion.
  registrations?: PasskeyRegistration[];
}

export interface PasskeyRegistration {
  draft: string;
  short: string;
  person: string;
  key: string;
  device: string | null;
  fingerprint: string;
  fingerprint_phrase: string;
  created_ms: number;
}

// An invitation, kept on the hosted server (node/src/agatha_node/invites.py); its
// link is shown only when it is issued.
export interface EmailInvitation {
  id: string;
  team: string;
  person: string;
  // "" when the admin copied the link instead of mailing it.
  email: string;
  invited_by: string;
  issued_ms: number;
  expires_ms: number;
  used_ms: number | null;
  state: "sent" | "used" | "expired";
}

export interface NewEmailInvitation {
  person: string;
  name?: string;
  // None: send again, the person's roles stay as they are.
  role?: string;
  // None: the admin copies the link and sends it.
  email?: string;
}

// A team's invitations, and whether an email provider is configured.
export interface EmailInvitations {
  invitations: EmailInvitation[];
  email: boolean;
}

// A one-use link just issued: an invitation's, or a member's sign-in link.
export interface IssuedLink {
  url: string;
  person: string;
  expires_ms: number;
}

// Can the acting person sign in this team: a registered passkey, a first passkey
// waiting for an admin, or none yet (the Sign page offers to create it).
export type PasskeyStatus =
  | { person: string; state: "active" }
  | { person: string; state: "waiting"; approver: string; draft: string }
  | { person: string; state: "none"; approver: string | null };

export interface WaitingDraft {
  id: string;
  short: string;
  type: string;
}

// A transition of a decision (signed, rejected, superseded) and, from core, the
// transitions each supersession follows and the ones that follow it. A
// supersession names the decision that replaces this one (`by`).
export interface DecisionStep {
  id: string;
  type: string;
  actor: Record<string, unknown>;
  ms: number;
  choice?: string | number;
  by?: string;
  by_subject?: string;
  supersedes: string[];
  superseded_by: string[];
}

// A decision of the chain that supersessions link, oldest first (core's
// `decision_chain`): what it decided, and the decisions it replaces or that
// replace it (`superseded_by` once signed, `pending_by` until then).
export interface ChainDecision {
  id: string;
  subject: string;
  state: string;
  scope: string;
  alternatives: unknown[];
  choice?: string | number;
  superseded_by?: string;
  pending_by?: string;
  replaces: string[];
}

// A decision of the same scope that may replace this one (core's `replacement_candidates`).
export interface Replacement {
  id: string;
  subject: string;
  state: string;
  proposed_by: Record<string, unknown>;
  ms: number;
}

// A gate whose rules list the decision: its latest result per target, its latest
// evaluations (latest first) and its disputes.
export interface GateView extends GateDoc {
  results: Record<string, GateResult>;
  evaluations: GateEvaluation[];
  disputes: GateDispute[];
}

// Who wrote a brief or a rationale: a person, or an agent or a system, whose text
// is data, not instructions.
export interface Author {
  kind: string;
  person?: string;
  tool?: string;
  node?: string;
  source?: string;
}

// A brief (of a task or an initiative) or a rationale as the node read it
// (node/src/agatha_node/task_context.py): decrypted by the node, never in the
// browser, and only for a caller with a web session or the API token (otherwise
// `unavailable` with reason `no_access`). `event`, `by` and `ms` say which event
// carried it, who wrote it and when.
export type SeparableText =
  | { state: "none" }
  | { state: "available"; text: string; event?: string; by?: Author; ms?: number }
  | { state: "suppressed"; event?: string; by?: Author; ms?: number }
  | { state: "unavailable"; reason: string; event?: string; by?: Author; ms?: number };

// A task that implements a decision, with its computed state.
export interface TaskRef {
  id: string;
  title: string;
  state: string;
}

// Core's decision document and what the node attaches for the Decision view;
// `actions` are the person event types the node's person may sign on it.
// `rationale` is the proposal's, `implemented_by` the tasks whose `implements`
// names it, next to core's `implementation` (pending, in_progress, done).
export interface DecisionView {
  id: string;
  decision: {
    subject: string;
    scope: string;
    state: string;
    alternatives: unknown[];
    recommended: string | number;
    proposed_by: Record<string, unknown>;
    history: string[];
    supersedes: Record<string, string[]>;
    replaces: string[];
    choice?: string | number;
    superseded_by?: string;
    pending_by?: string;
    implemented_by?: string[];
    implementation?: string;
  };
  scope_title: string | null;
  proposed: { actor: Record<string, unknown>; ms: number };
  anchors: unknown[];
  // The proposal's own rule, null without one; rules on its alternatives are in `alternatives`.
  rule: Record<string, unknown> | null;
  rationale: SeparableText;
  implemented_by: TaskRef[];
  rule_version: RuleVersion | null;
  steps: DecisionStep[];
  chain: ChainDecision[];
  gates: Record<string, GateView>;
  keys: Keys;
  targets: Record<string, string>;
  tasks: TaskRef[];
  person: string;
  actions: string[];
  replacements: Replacement[];
  drafts: WaitingDraft[];
  // For a conflicted decision: the event type that resolves its conflict, null when none can.
  resolution?: string | null;
}

// Why a task is in its state, from core (`agatha_core.task_view.task_basis`).
export type BasisEntry =
  | { code: "no_session" | "no_close_gate" | "deployed" }
  | { code: "no_pr"; sessions: number }
  | { code: "pr_open" | "pr_merged"; repo: string; number: number }
  | { code: "close_gate"; gate: string; result: string | null }
  | { code: "blocked_by"; task: string; state: string }
  | { code: "cancelled"; event: string };

// An event of a task's timeline, in canonical order; `invalid` when core found
// it invalid by authority (it changed nothing); `carries_content` when it carries
// separable content (a brief, a summary), never shown here.
export interface TimelineEntry {
  id: string;
  type: string;
  actor: Record<string, unknown>;
  ms: number;
  data: Record<string, unknown>;
  invalid?: string;
  carries_content?: boolean;
}

export type Summary =
  | { state: "available"; text: string }
  | { state: "suppressed" }
  | { state: "unavailable"; reason: string };

// A session as core's projection shows it; `summary` only when the node
// decrypted it for this person (never decrypted in the browser).
export interface TaskSession {
  task: string;
  actor: Record<string, unknown>;
  trace_level: number;
  state: string;
  attempts: number;
  steps: number;
  ended_by?: string;
  content?: { hash: string; key_scope: string; suppressed: boolean };
  summary?: Summary;
}

export interface PullRequest {
  repo: string;
  number: number;
  state: string;
  merge_commit?: string;
}

// A task on the Board (node/src/agatha_node/board.py): its computed state, the
// pull requests that count and the tasks it waits for (`blocked_by`, when blocked).
// `assignee`, `open_decisions` and `evidence` are the markers of a compact card
// (P15.18): who the task is with (the person whose confirmed queue holds it, else
// the person of its latest session), how many decisions it implements are still
// open, and how much evidence it has.
export interface BoardTask {
  id: string;
  title: string;
  state: string;
  prs: PullRequest[];
  blocked_by: string[];
  assignee?: { person: string; name: string } | null;
  open_decisions?: number;
  evidence?: number;
}

// An initiative with its computed state and its tasks, in core's order.
// A decision a new task may implement (`agatha_core.task_view.initiative_decisions`).
export interface DecisionRef {
  id: string;
  subject: string;
  state: string;
}

// With the viewer, `actions` holds `task.created` when they may create a task in
// the initiative, and `decisions` what such a task may implement (W1).
export interface BoardInitiative {
  id: string;
  title: string;
  state: string;
  priority: number | string;
  repos: string[];
  tasks: BoardTask[];
  actions?: string[];
  decisions?: DecisionRef[];
}

// A task of a queue, as the Board lists it.
export interface QueuedTask {
  id: string;
  title: string;
  state: string;
}

// The node's person's queue (decision 0116): the proposal open in their inbox,
// which the Board reorders into a `queue.confirmed` draft, and their confirmed queue.
export interface BoardQueue {
  person: string;
  proposal: string | null;
  tasks: QueuedTask[];
  confirmed: QueuedTask[];
}

// Initiatives in the order of their creation in the log, the viewer's queue, and
// `actions`: `initiative.created` when the viewer may create an initiative (W1).
export interface BoardView {
  at: string | null;
  initiatives: BoardInitiative[];
  queue?: BoardQueue;
  actions?: string[];
}

// The Progress view (`agatha_core.progress`, decision record 0194): every number
// is core's, computed from the log; clocks are ms since the epoch, days are days
// since 1970-01-01 at the `utc_offset_minutes` the page asked for.
export interface ProgressMoved {
  event: string;
  type: string;
  at: number;
}

export interface ProgressTask {
  id: string;
  title: string;
  state: string;
  // How much of the task its state counts for (decision record 0194): weight in
  // thousandths, percent 0, 12.5, 25 or 100; null when cancelled.
  weight: number | null;
  percent: number | null;
  basis: BasisEntry[];
  moved_by: ProgressMoved | null;
  created: number;
  started: number | null;
  done: number | null;
  cancelled: number | null;
  last_activity: number;
  lead_time_days: number | null;
  cycle_time_days: number | null;
  stale: boolean;
}

export interface ProgressWeek {
  first_day: number;
  last_day: number;
  done: number;
}

export interface ProgressIndicators {
  done: number;
  total: number;
  percent: number | null;
  by_state: Record<string, number>;
  velocity: number;
  wip: number;
  blocked: number;
  stale: number;
  lead_time_days: number | null;
  cycle_time_days: number | null;
  throughput: ProgressWeek[];
}

export interface ProgressInitiative extends ProgressIndicators {
  id: string;
  title: string;
  state: string;
  priority: number | string;
  created: number;
  started: number | null;
  closed: number | null;
  forecast: number | null;
  burn: { day: number; scope: number; done: number }[];
  tasks: ProgressTask[];
}

export interface ProgressView {
  at: string | null;
  now: number;
  today: number;
  utc_offset_minutes: number;
  stale_days: number;
  velocity_weeks: number;
  team: ProgressIndicators;
  initiatives: ProgressInitiative[];
}

// The decision graph (`agatha_core.decision_graph`, task "Decision graph (1/4)"):
// every decision of the State as a node, its links, and the merged pull requests
// in merge order. Clocks are ms since the epoch; `choice` is zero-based.
// `conflicted`: two transitions signed concurrently (the State passes it through).
export type DecisionNodeState = "proposed" | "signed" | "rejected" | "superseded" | "conflicted";

export interface GraphMerge {
  repo: string;
  number: number;
  // null: merged without a merge commit, which cannot be reverted.
  merge_commit: string | null;
  merged_at: number;
}

export interface GraphDecision {
  id: string;
  subject: string;
  state: DecisionNodeState;
  scope: string;
  proposed_by: Record<string, unknown>;
  proposed_at: number;
  decided_at: number | null;
  superseded_at: number | null;
  alternatives: unknown[];
  recommended: number | null;
  choice: number | null;
  chosen: string | null;
  initiatives: string[];
  implemented_by: string[];
  implementation: string | null;
  merges: GraphMerge[];
  // The last of its merges, or the last merge before its signature (which may
  // have no merge commit); null when it is not signed or nothing was merged before.
  point: GraphMerge | null;
  // A return to a decision (record 0196): the decision it returns to, else null.
  returns_to: string | null;
  // The returns whose task is done and whose reverts named one of its merges.
  reverted_by: string[];
  // Areas and lineage (decision 22aa7fc0, record 0198); absent from an older
  // node. Its anchored files, in anchor order; the top-level directory most of
  // them are in ("(root)", "other" without a file); whether it is signed, not
  // superseded and not reverted; whether it is in force or an ancestor of one
  // through `supersedes` and `builds_on` (the path to the present).
  files?: string[];
  area?: string;
  in_force?: boolean;
  on_path?: boolean;
}

// Edge kinds are an open set: `supersedes` (by → original), `shares_task`, for
// returns `returns_to` (return → target) and `reverts` (return → each decision
// whose merges it reverted), and `builds_on` (later → the latest earlier signed
// decision sharing a file with it, `files` the files they share).
export interface GraphEdge {
  from: string;
  to: string;
  kind: string;
  files?: string[];
}

export interface GraphTimelineEntry extends GraphMerge {
  tasks: string[];
  decisions: string[];
}

export interface DecisionGraphView {
  at: string | null;
  decisions: GraphDecision[];
  edges: GraphEdge[];
  timeline: GraphTimelineEntry[];
  initiatives: Record<string, { title: string; state: string }>;
  // Optional: the tasks the graph names, for their titles.
  tasks?: Record<string, { title: string; state?: string; initiative?: string }>;
  // Areas, in the order of their first decision (the map's columns), and the
  // decisions in force in time order; absent from an older node.
  areas?: { id: string; decisions: number }[];
  present?: string[];
}

// What led to a decision (`GET .../decisions/{id}/led-to`): its ancestors through
// `builds_on` and `supersedes`, nearest first, each with the edges that reach it
// (`from`: the decision of the edge, itself or a nearer ancestor).
export interface LedToView {
  decision: string;
  led_to: { id: string; subject: string; via: { from: string; kind: string; files: string[] }[] }[];
}

// What a return to a decision would undo: the merges after its point, newest
// first, and those that cannot be reverted, with why.
export interface DecisionAfterView {
  decision: string;
  point: GraphMerge;
  merges: GraphTimelineEntry[];
  unrevertable: (GraphTimelineEntry & { reason: string })[];
}

// What a return to a decision would undo (node/src/agatha_node/returns.py,
// record 0196): the merges after its point, newest first, with the decisions and
// tasks they carry, those that cannot be reverted, the default initiative of the
// return's task (null: the person picks one) and the plan its task carries.
export interface ReturnPlanView {
  decision: string;
  subject: string;
  point: GraphMerge;
  merges: GraphTimelineEntry[];
  unrevertable: (GraphTimelineEntry & { reason: string })[];
  decisions: Record<string, { subject: string; state: string }>;
  tasks: Record<string, { title: string; state?: string; initiative?: string }>;
  initiative: string | null;
  title: string;
  plan: string;
}

// The drafts of a return, in signing order (proposal, its signature, its task),
// which one passkey prompt signs as a batch.
export interface ReturnDrafts {
  decision: string;
  initiative: string;
  drafts: DraftSummary[];
  batch: string[];
}

// An event touching a file or symbol (node/src/agatha_node/history.py), in
// canonical order: the anchors that matched, the tasks whose timeline lists it
// and the decisions it is or whose history lists it; `invalid` when core found
// it invalid by authority.
export interface HistoryEvent {
  id: string;
  type: string;
  actor: Record<string, unknown>;
  clock: { ms: number };
  data: Record<string, unknown>;
  anchors: unknown[];
  tasks: string[];
  decisions: string[];
  invalid?: string;
}

export interface HistoryView {
  anchor: Record<string, unknown>;
  events: HistoryEvent[];
  tasks: Record<string, { title: string; state: string }>;
  decisions: Record<string, { subject: string; state: string }>;
}

export interface TaskEvidence {
  kind: string;
  result: string;
  task?: string;
  actor: Record<string, unknown>;
  ms: number;
  refs: unknown[];
}

export interface GateResult {
  result: string;
  evaluation: string;
}

// A decision a task implements, as core lists it (`implemented_decisions`):
// the alternative chosen once signed, its rule and whether it is in force, its
// implementation, the decision that replaces it and where its supersession chain
// ends; with its rationale as the node read it.
export interface ImplementedDecision {
  id: string;
  subject: string;
  scope: string;
  state: string;
  alternatives: unknown[];
  recommended: string | number;
  choice?: string | number;
  chosen?: unknown;
  rule?: Record<string, unknown>;
  in_force?: boolean;
  implementation?: string;
  superseded_by?: string;
  pending_by?: string;
  chain_end?: { id: string; state: string; subject: string };
  rationale: SeparableText;
}

// A decision still open about a task (core's `open_questions`), and why it is
// about it: the task implements it, it is anchored on the task, or it is scoped
// to the task's initiative.
export interface OpenQuestion {
  id: string;
  subject: string;
  scope: string;
  state: string;
  why: string[];
}

// A dependency of a task, not withdrawn (core's `task_dependencies`): the other
// task with its title and state.
export interface TaskDependency {
  dependency: string;
  state: string;
  origin: string;
  task: string;
  title: string | null;
  task_state: string;
}

// Core's task document and what the node attaches for the Task view
// (node/src/agatha_node/tasks.py); `actions` are the person event types the
// node's person may sign on it.
export interface TaskView {
  id: string;
  task: {
    initiative: string;
    title: string;
    state: string;
    sessions: string[];
    evidence: string[];
    prs: PullRequest[];
    implements?: string[];
    blocked_by?: string[];
    cancelled_by?: string;
  };
  initiative_title: string | null;
  brief: SeparableText;
  implements: ImplementedDecision[];
  open_questions: OpenQuestion[];
  depends_on: TaskDependency[];
  blocks: TaskDependency[];
  basis: BasisEntry[];
  timeline: TimelineEntry[];
  sessions: Record<string, TaskSession>;
  evidence: Record<string, TaskEvidence>;
  gate_results: Record<string, Record<string, GateResult>>;
  gates: Record<string, GateDoc>;
  evaluations: Record<string, GateEvaluation>;
  disputes: GateDispute[];
  keys: Keys;
  decisions: (DecisionView["decision"] & { id: string })[];
  tasks: Record<string, { title: string; state: string }>;
  anchors: unknown[];
  person: string;
  actions: string[];
  drafts: WaitingDraft[];
}

// An initiative's page (node/src/agatha_node/initiatives.py): core's document,
// its brief, its tasks with their computed states, and what the node's person
// may sign on it, with the decisions a new task of it may implement when that
// includes `task.created` (W1).
export interface InitiativeView {
  id: string;
  initiative: { title: string; state: string; priority: number | string; repos: string[] };
  brief: SeparableText;
  tasks: TaskRef[];
  person: string;
  actions: string[];
  decisions: DecisionRef[];
  drafts: WaitingDraft[];
}

// A key of a member as core lists it (`agatha_core.members`), with what the
// node's person may sign on it, what revoking it would leave behind, and what
// the node knows locally: a node or encryption key of this computer
// (`this_node`), or a passkey this node can ask the browser for (`on_this_node`).
export interface MemberKey {
  key: string;
  key_class: "presence" | "node" | "encryption";
  person: string;
  node?: string;
  registered_by: string;
  revoked_by?: string;
  active: boolean;
  actions: string[];
  warnings: string[];
  this_node: boolean;
  on_this_node: boolean;
  name?: string; // given at registration, known to the node that ran it
  rp_id?: string;
  added_ms?: number;
}

export interface MemberRole {
  scope: string;
  title: string | null;
  role: string;
  warnings: string[];
}

// `actions` holds `key.registered` when the node's person may register a
// passkey of this member (through an invitation, or their own).
export interface Member {
  person: string;
  name: string;
  added_by: string;
  roles: MemberRole[];
  keys: MemberKey[];
  actions: string[];
}

export interface AccessDraft {
  id: string;
  short: string;
  type: string;
  data: Record<string, unknown>;
  person: string | null;
}

// The Settings view of a team (node/src/agatha_node/members.py). `actions` and
// `role_scopes` are what the node's `person` may sign, read from core.
export interface MembersView {
  team: string;
  // A project's log is `team`, an organization's `organization`: its log-wide scope.
  kind: "team" | "organization";
  name: string;
  person: string;
  node: string;
  actions: string[];
  roles: string[];
  role_scopes: { scope: string; title: string | null }[];
  origins?: string[];
  members: Member[];
  drafts: AccessDraft[];
}

// A gate configured in the team (`gates.view_all`): the rule versions it lists
// (the `rule_docs` of the view say more), the versions in force it enforces now
// (`enforces`: a superseded decision's replacement among them), its evaluators,
// results and disputes, and who configured it and when. A gate may replace one
// (`replaces`); a replaced gate (`replaced_by`) counts at no point.
export interface ConfiguredGate {
  point: string;
  strict: boolean;
  rules: { version: string; in_force?: boolean }[];
  enforces: string[];
  replaces?: string;
  replaced_by?: string[];
  evaluators: string[];
  results: Record<string, GateResult>;
  disputes: unknown[];
  configured_by: Record<string, unknown>;
  ms: number;
}

// The gates of a team for Settings (node/src/agatha_node/gates.py), by id in the
// order they were configured: `rules` are the versions in force a gate may list,
// `rule_docs` every version named, `evaluators` the node keys that may sign
// evaluations, `actions` holds `gate.configured` when the node's person may
// configure one, read from core.
export interface GatesView {
  at: string | null;
  team: string;
  person: string;
  actions: string[];
  points: string[];
  gates: Record<string, ConfiguredGate>;
  rules: RuleVersion[];
  rule_docs: Record<string, RuleVersion>;
  evaluators: string[];
  keys: Keys;
  targets: Record<string, string>;
  drafts: { id: string; short: string; type: string; data: Record<string, unknown> }[];
}

export interface InvitationLink {
  person: string;
  url: string;
  state?: InvitationState["state"];
  issued_ms?: number;
  expires_ms?: number;
}

// What became of the latest invitation of a person (node-local): sending one
// again issues a new link, and the person keeps their membership and roles.
export interface InvitationState {
  person: string;
  invited_by: string;
  state: "sent" | "used" | "expired";
  issued_ms: number;
  expires_ms: number;
  used_ms?: number;
}

// A request token checked by the admin's node: whose passkey, its fingerprint,
// and once the admin says it matches, the `key.registered` draft.
export interface KeyRequestCheck {
  person: string;
  key: string;
  fingerprint: string;
  phrase: string;
  registered: boolean;
  draft?: DraftSummary;
}

// The steps of the first run (GET /api/onboarding), read from the log and the
// node's config: `current` is the first step not done, null once all are.
export type OnboardingStepName = "organization" | "project" | "repository" | "passkey" | "session" | "decision";

export interface OnboardingStep {
  step: OnboardingStepName;
  state: "todo" | "waiting" | "done";
  organization?: string;
  project?: string;
  page?: "register" | "sign";
  repos?: string[];
  linked?: string[];
  person?: string;
  keys?: string[];
  task?: string | null;
  initiatives?: { id: string; title: string }[];
  sessions?: string[];
  proposed?: string[];
}

export interface Onboarding {
  hosted: boolean;
  steps: OnboardingStep[];
  current: OnboardingStepName | null;
}

// An invitation session: it registers one passkey of `person`, once. A key
// request (`agatha key request --presence`, decision 0129) is an invitation of
// this node's person to themselves, whose passkey an admin registers elsewhere.
export interface InvitationInfo {
  token: string;
  team: string;
  name: string;
  person: string;
  invited_by: string;
  request?: boolean;
  // Where the passkey signs: its origin and the domain (RP ID) it is bound to.
  origin?: string;
  rp_id?: string;
}

export interface RegisteredPasskey {
  key: string;
  draft: DraftSummary;
}

// The token an admin registers a requested passkey from, and the fingerprint
// both nodes print.
export interface KeyRequest {
  team: string;
  person: string;
  key: string;
  token: string;
  fingerprint: string;
  phrase: string;
}

// A passkey created through an invitation: its registration's draft, or, for a
// key request, the request.
export interface InvitedPasskey {
  key: string;
  draft?: DraftSummary;
  signer?: string;
  request?: KeyRequest;
}

// `reason`: the code some refusals carry beside their `detail` (a return's 409).
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly reason: string | null = null,
  ) {
    super(message);
  }
}

// An account session on a hosted node: a signed-in device. It reads and drafts;
// it never signs (decision 5f7c3535).
export interface AccountSession {
  id: string;
  device: string;
  logins: { team: string; person: string; key: string; password?: boolean }[];
  created_ms: number;
  used_ms: number;
  expires_ms: number;
  current: boolean;
}

// `can_set` is false in a session opened with a password (decision a61640f5).
export interface AccountPassword {
  username: string | null;
  can_set: boolean;
}

export function passkeyPath(team: string): string {
  return `/api/t/${encodeURIComponent(team)}/passkey`;
}

export type Fetch = (input: string, init?: RequestInit) => Promise<Response>;

// How long a read answers from the cache: navigating between pages within it
// asks the node nothing again. The node's info (`/api`) changes only with what
// this page writes, which empties the cache, or with a refresh (refresh.ts).
export const FRESH_MS = 30_000;

// POSTs that read: they start a passkey ceremony and change nothing in the log.
const READS = /\/options$/;

// What an Api tells its listeners: `changed` after a write (the cache is empty),
// `refresh` when the page asked to read everything again (refresh.ts).
export type ApiChange = "changed" | "refresh";

export class Api {
  // One request per read in flight, and its answer while fresh, by path.
  private readonly cache = new Map<string, { at: number; value: Promise<unknown> }>();
  private readonly listeners = new Set<(change: ApiChange) => void>();
  private inFlight = 0;
  // Called each time no request is left waiting on the node (`idle`).
  private readonly idlers = new Set<() => void>();

  constructor(
    private token: string | null,
    private readonly fetcher: Fetch = (input, init) => fetch(input, init),
    readonly now: () => number = () => Date.now(),
  ) {}

  get signedIn(): boolean {
    return this.token !== null;
  }

  // Whether a request is waiting on the node.
  get busy(): boolean {
    return this.inFlight > 0;
  }

  // Resolves once no request waits on the node, looked at from the next task on
  // (so a read started in the same task is waited for), or after `maxMs`. What
  // the navigation reads for every project waits for it: the page's own read is
  // never queued behind those (the browser opens a few connections per host and
  // the node answers them in turn).
  idle(maxMs = 3000): Promise<void> {
    return new Promise((resolve) => {
      let done = false;
      const finish = () => {
        if (!done) {
          done = true;
          this.idlers.delete(check);
          clearTimeout(timer);
          resolve();
        }
      };
      const check = () => {
        if (this.inFlight === 0) {
          finish();
        }
      };
      const timer = setTimeout(finish, maxMs);
      setTimeout(() => {
        if (!done) {
          this.idlers.add(check);
          check();
        }
      }, 0);
    });
  }

  subscribe(listener: (change: ApiChange) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  // Forget every read and tell the pages to read again.
  refresh(): void {
    this.cache.clear();
    this.emit("refresh");
  }

  // Forget these reads only (a page that polls one route).
  forget(...paths: string[]): void {
    for (const path of paths) {
      this.cache.delete(path);
    }
  }

  private emit(change: ApiChange): void {
    for (const listener of [...this.listeners]) {
      listener(change);
    }
  }

  // A read answers from the cache while fresh, and two pages asking at once share
  // one request; each caller gets its own copy, which it may change. Any write
  // empties the cache: what it changed is read again.
  private call<T>(method: string, path: string, body?: unknown, stored422 = false): Promise<T> {
    if (method !== "GET") {
      return this.request<T>(method, path, body, stored422).finally(() => {
        if (!READS.test(path)) {
          this.cache.clear();
          this.emit("changed");
        }
      });
    }
    const now = this.now();
    let entry = this.cache.get(path);
    if (entry === undefined || (path !== "/api" && now - entry.at >= FRESH_MS)) {
      const value: Promise<unknown> = this.request<unknown>(method, path);
      const fresh = { at: now, value };
      entry = fresh;
      this.cache.set(path, fresh);
      value.catch(() => {
        if (this.cache.get(path) === fresh) {
          this.cache.delete(path); // a failed read is asked again
        }
      });
    }
    return entry.value.then((payload) => structuredClone(payload) as T);
  }

  // `stored422`: the node answers 422 for a signed event it stored as invalid
  // (never dropped); that is a result to show, not a failed request.
  private async request<T>(method: string, path: string, body?: unknown, stored422 = false): Promise<T> {
    const headers: Record<string, string> = {};
    if (this.token !== null) {
      headers.Authorization = `Bearer ${this.token}`;
    }
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
    }
    this.inFlight += 1;
    try {
      const response = await this.fetcher(path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const payload: unknown = await response.json().catch(() => ({}));
      if (!response.ok && !(stored422 && response.status === 422)) {
        const { detail, reason } = payload as { detail?: unknown; reason?: unknown };
        throw new ApiError(response.status, typeof detail === "string" ? detail : response.statusText, typeof reason === "string" ? reason : null);
      }
      return payload as T;
    } finally {
      this.inFlight -= 1;
      if (this.inFlight === 0) {
        for (const check of [...this.idlers]) {
          check();
        }
      }
    }
  }

  // The entry code of `agatha open`: the node sets the local session's cookie.
  async enter(code: string): Promise<void> {
    await this.call("POST", "/api/web/session", { code });
  }

  async info(): Promise<NodeInfo> {
    return this.call<NodeInfo>("GET", "/api");
  }

  // The one sign-in button (decision 438e6989): the node finds the teams from the passkey.
  async signInOptions(): Promise<RequestOptionsJSON> {
    return (await this.call<{ publicKey: RequestOptionsJSON }>("POST", "/api/login/options")).publicKey;
  }

  async signIn(assertion: Assertion): Promise<{ logins: { team: string; person: string; key: string }[] }> {
    return this.call("POST", "/api/login", assertion);
  }

  // A node without a providers route offers passkeys only.
  async loginProviders(): Promise<string[]> {
    try {
      const found = await this.call<{ providers: { name: string }[] }>("GET", "/api/login/providers");
      return found.providers.map((p) => p.name);
    } catch {
      return ["passkey"];
    }
  }

  async signInWithPassword(username: string, password: string): Promise<void> {
    await this.call("POST", "/api/login/password", { username, password });
  }

  async accountPassword(): Promise<AccountPassword> {
    return this.call<AccountPassword>("GET", "/api/account/password");
  }

  async setAccountPassword(username: string, password: string): Promise<void> {
    await this.call("PUT", "/api/account/password", { username, password });
  }

  async removeAccountPassword(): Promise<void> {
    await this.call("DELETE", "/api/account/password");
  }

  // The /join page: an invitation link (`#i=`) or a sign-in link for a new device
  // (`#e=`) opens an account session; the node sets its cookie.
  async join(kind: "i" | "e", code: string): Promise<void> {
    await this.call("POST", kind === "i" ? "/api/web/join" : "/api/login/email/redeem", { code });
  }

  async emailInvite(
    team: string,
    body: NewEmailInvitation,
  ): Promise<{ invitation: EmailInvitation; drafts: DraftSummary[]; url: string }> {
    return this.call("POST", `/api/t/${encodeURIComponent(team)}/email-invitations`, body);
  }

  async emailInvitations(team: string): Promise<EmailInvitations> {
    return this.call("GET", `/api/t/${encodeURIComponent(team)}/email-invitations`);
  }

  // "New link": the old code stops working (decision a1be013a).
  async newInvitationLink(team: string, person: string): Promise<{ invitation: EmailInvitation; url: string }> {
    const path = `/api/t/${encodeURIComponent(team)}/email-invitations/${encodeURIComponent(person)}/link`;
    return this.call("POST", path);
  }

  // A member's sign-in link for a new device: one use, 15 minutes.
  async signInLink(team: string, person: string): Promise<IssuedLink> {
    return this.call("POST", `/api/t/${encodeURIComponent(team)}/sign-in-links`, { person });
  }

  async passkeyStatus(team: string): Promise<PasskeyStatus> {
    return this.call<PasskeyStatus>("GET", passkeyPath(team));
  }

  async logout(): Promise<void> {
    await this.call("POST", "/api/logout");
  }

  // The signed-in devices of a hosted node: the account sessions of the persons
  // this one is signed in as (node/src/agatha_node/login.py).
  async accountSessions(): Promise<AccountSession[]> {
    return (await this.call<{ sessions: AccountSession[] }>("GET", "/api/account/sessions")).sessions;
  }

  async revokeAccountSession(id: string): Promise<void> {
    await this.call("DELETE", `/api/account/sessions/${encodeURIComponent(id)}`);
  }

  async inbox(team: string, person: string): Promise<Inbox> {
    return this.call<Inbox>("GET", `/api/t/${encodeURIComponent(team)}/inbox/${encodeURIComponent(person)}`);
  }

  async decision(team: string, id: string): Promise<DecisionView> {
    return this.call<DecisionView>("GET", `/api/t/${encodeURIComponent(team)}/decisions/${encodeURIComponent(id)}`);
  }

  async task(team: string, id: string): Promise<TaskView> {
    return this.call<TaskView>("GET", `/api/t/${encodeURIComponent(team)}/tasks/${encodeURIComponent(id)}`);
  }

  async initiative(team: string, id: string): Promise<InitiativeView> {
    return this.call<InitiativeView>("GET", `/api/t/${encodeURIComponent(team)}/initiatives/${encodeURIComponent(id)}`);
  }

  async board(team: string): Promise<BoardView> {
    return this.call<BoardView>("GET", `/api/t/${encodeURIComponent(team)}/board`);
  }

  // `utcOffset`: minutes east of UTC where the viewer's days start.
  async progress(team: string, utcOffset = 0): Promise<ProgressView> {
    const query = new URLSearchParams({ utc_offset: String(utcOffset) });
    return this.call<ProgressView>("GET", `/api/t/${encodeURIComponent(team)}/progress?${query.toString()}`);
  }

  async decisionGraph(team: string): Promise<DecisionGraphView> {
    return this.call<DecisionGraphView>("GET", `/api/t/${encodeURIComponent(team)}/decision-graph`);
  }

  // 409 when the decision has no point yet, 404 when the node does not know it.
  async decisionAfter(team: string, id: string): Promise<DecisionAfterView> {
    return this.call<DecisionAfterView>("GET", `/api/t/${encodeURIComponent(team)}/decisions/${encodeURIComponent(id)}/after`);
  }

  // 404 for a decision the node does not know.
  async decisionLedTo(team: string, id: string): Promise<LedToView> {
    return this.call<LedToView>("GET", `/api/t/${encodeURIComponent(team)}/decisions/${encodeURIComponent(id)}/led-to`);
  }

  // 409 `{detail, reason}` (not_signed, no_merge_before, nothing_after) when there
  // is nothing to return to.
  async returnPlan(team: string, id: string): Promise<ReturnPlanView> {
    return this.call<ReturnPlanView>("GET", `/api/t/${encodeURIComponent(team)}/decisions/${encodeURIComponent(id)}/return-plan`);
  }

  // The person drafts of a return to the decision, its task in `initiative`.
  async returnTo(team: string, id: string, initiative: string): Promise<ReturnDrafts> {
    const path = `/api/t/${encodeURIComponent(team)}/decisions/${encodeURIComponent(id)}/return`;
    return this.call<ReturnDrafts>("POST", path, { initiative });
  }

  async history(team: string, anchor: Record<string, unknown>): Promise<HistoryView> {
    const query = new URLSearchParams({ anchor: JSON.stringify(anchor) });
    return this.call<HistoryView>("GET", `/api/t/${encodeURIComponent(team)}/history?${query.toString()}`);
  }

  // The node makes the person draft of an inbox, decision, task or initiative action;
  // it is signed like any draft. `brief` (a task's or an initiative's brief) is
  // sealed by the node into the draft's content.
  async draft(team: string, type: string, data: Record<string, unknown>, brief?: string): Promise<DraftSummary> {
    const path = `/api/t/${encodeURIComponent(team)}/drafts`;
    const body = brief === undefined ? { type, data } : { type, data, brief };
    return (await this.call<{ draft: DraftSummary }>("POST", path, body)).draft;
  }

  // Settings > Integrations > ClickUp: browse a workspace, then import the tasks
  // picked as proposals with their `task.created` drafts, signed on the Sign page.
  async clickup(team: string): Promise<ClickUpStatus> {
    return this.call("GET", `/api/t/${encodeURIComponent(team)}/clickup`);
  }

  async clickupSpaces(team: string, workspace: string): Promise<ClickUpNamed[]> {
    const path = `/api/t/${encodeURIComponent(team)}/clickup/workspaces/${encodeURIComponent(workspace)}`;
    return (await this.call<{ spaces: ClickUpNamed[] }>("GET", path)).spaces;
  }

  async clickupSpace(team: string, space: string): Promise<ClickUpSpace> {
    return this.call("GET", `/api/t/${encodeURIComponent(team)}/clickup/spaces/${encodeURIComponent(space)}`);
  }

  async clickupList(team: string, list: string): Promise<ClickUpList> {
    return this.call("GET", `/api/t/${encodeURIComponent(team)}/clickup/lists/${encodeURIComponent(list)}`);
  }

  // `query`: from clickup.ts's `tasksQuery`.
  async clickupTasks(team: string, list: string, query: string): Promise<ClickUpTasks> {
    return this.call("GET", `/api/t/${encodeURIComponent(team)}/clickup/lists/${encodeURIComponent(list)}/tasks${query}`);
  }

  async clickupSetWorking(team: string, list: string, status: string | null): Promise<string | null> {
    const path = `/api/t/${encodeURIComponent(team)}/clickup/lists/${encodeURIComponent(list)}/working`;
    return (await this.call<{ working_status: string | null }>("PUT", path, { status })).working_status;
  }

  async clickupImport(team: string, list: string, initiative: string, tasks: string[]): Promise<DraftSummary[]> {
    const path = `/api/t/${encodeURIComponent(team)}/clickup/import`;
    const body = { list_id: list, initiative, tasks };
    return (await this.call<{ drafts: DraftSummary[] }>("POST", path, body)).drafts;
  }

  // Settings > Integrations > Shortcut: browse the token's workspace, then import
  // the stories picked as proposals with their `task.created` drafts.
  async shortcut(team: string): Promise<ShortcutStatus> {
    return this.call("GET", `/api/t/${encodeURIComponent(team)}/shortcut`);
  }

  async shortcutWorkspace(team: string): Promise<ShortcutWorkspace> {
    return this.call("GET", `/api/t/${encodeURIComponent(team)}/shortcut/workspace`);
  }

  // `query`: from shortcut.ts's `storiesQuery`.
  async shortcutStories(team: string, query: string): Promise<ShortcutStories> {
    return this.call("GET", `/api/t/${encodeURIComponent(team)}/shortcut/stories${query}`);
  }

  async shortcutImport(team: string, initiative: string, stories: number[], source: string): Promise<DraftSummary[]> {
    const path = `/api/t/${encodeURIComponent(team)}/shortcut/import`;
    return (await this.call<{ drafts: DraftSummary[] }>("POST", path, { initiative, stories, source })).drafts;
  }

  async createOrganization(body: NewOrganization): Promise<{ draft: DraftSummary; page: "register" | "sign" }> {
    return this.call("POST", "/api/organizations", body);
  }

  async createProject(org: string, body: NewProject): Promise<DraftSummary[]> {
    const path = `/api/o/${encodeURIComponent(org)}/projects`;
    return (await this.call<{ drafts: DraftSummary[] }>("POST", path, body)).drafts;
  }

  async drafts(): Promise<DraftSummary[]> {
    return (await this.call<{ drafts: DraftSummary[] }>("GET", "/api/drafts")).drafts;
  }

  async discard(id: string): Promise<void> {
    await this.call("DELETE", `/api/drafts/${encodeURIComponent(id)}`);
  }

  async registerOptions(team: string): Promise<CreationOptionsJSON> {
    const body = await this.call<{ publicKey: CreationOptionsJSON }>(
      "POST",
      "/api/webauthn/register/options",
      { team },
    );
    return body.publicKey;
  }

  async registerVerify(team: string, registration: Registration): Promise<DraftSummary> {
    const body = await this.call<{ draft: DraftSummary }>("POST", "/api/webauthn/register/verify", {
      team,
      ...registration,
    });
    return body.draft;
  }

  async members(team: string): Promise<MembersView> {
    return this.call<MembersView>("GET", `/api/t/${encodeURIComponent(team)}/members`);
  }

  async gates(team: string): Promise<GatesView> {
    return this.call<GatesView>("GET", `/api/t/${encodeURIComponent(team)}/gates`);
  }

  // A second passkey of the node's person, created in this browser.
  async addPasskeyOptions(team: string): Promise<CreationOptionsJSON> {
    const path = `/api/t/${encodeURIComponent(team)}/webauthn/register/options`;
    return (await this.call<{ publicKey: CreationOptionsJSON }>("POST", path)).publicKey;
  }

  async addPasskeyVerify(team: string, registration: Registration): Promise<RegisteredPasskey> {
    const path = `/api/t/${encodeURIComponent(team)}/webauthn/register/verify`;
    return this.call<RegisteredPasskey>("POST", path, registration);
  }

  async onboarding(): Promise<Onboarding> {
    return this.call<Onboarding>("GET", "/api/onboarding");
  }

  async invitations(team: string): Promise<InvitationState[]> {
    const path = `/api/t/${encodeURIComponent(team)}/invitations`;
    return (await this.call<{ invitations: InvitationState[] }>("GET", path)).invitations;
  }

  async keyRequest(team: string, token: string, matches = false): Promise<KeyRequestCheck> {
    return this.call<KeyRequestCheck>("POST", `/api/t/${encodeURIComponent(team)}/key-requests`, { token, matches });
  }

  async invite(team: string, person: string): Promise<InvitationLink> {
    return this.call<InvitationLink>("POST", `/api/t/${encodeURIComponent(team)}/invitations`, { person });
  }

  // The /invite page: the code becomes an invitation session, not a web session.
  async exchangeInvitation(code: string): Promise<InvitationInfo> {
    const info = await this.call<InvitationInfo>("POST", "/api/web/invitation", { code });
    this.token = info.token;
    return info;
  }

  async invitationOptions(): Promise<CreationOptionsJSON> {
    const body = await this.call<{ publicKey: CreationOptionsJSON }>("POST", "/api/invitation/register/options");
    return body.publicKey;
  }

  async invitationVerify(registration: Registration): Promise<InvitedPasskey> {
    return this.call<InvitedPasskey>("POST", "/api/invitation/register/verify", registration);
  }

  async signOptions(draft: string): Promise<RequestOptionsJSON> {
    const body = await this.call<{ publicKey: RequestOptionsJSON }>(
      "POST",
      "/api/webauthn/sign/options",
      { draft },
    );
    return body.publicKey;
  }

  async submit(draft: string, assertion: Assertion): Promise<SignResult> {
    return this.call<SignResult>(
      "POST",
      `/api/drafts/${encodeURIComponent(draft)}/signature`,
      assertion,
      true,
    );
  }

  async batchOptions(team: string, drafts: string[]): Promise<BatchOptions> {
    const path = `/api/t/${encodeURIComponent(team)}/webauthn/sign/batch/options`;
    return this.call<BatchOptions>("POST", path, { drafts });
  }

  async submitBatch(team: string, drafts: string[], assertion: Assertion): Promise<BatchSigned> {
    const path = `/api/t/${encodeURIComponent(team)}/drafts/batch/signature`;
    return this.call<BatchSigned>("POST", path, { drafts, ...assertion }, true);
  }
}

// Reads the one-use code from the fragment (`#c=...`), which browsers never
// send to the server, and removes it from the address bar.
export function codeFromLocation(location: Pick<Location, "hash">, key: "c" | "s" | "i" | "e" = "c"): string | null {
  const params = new URLSearchParams(location.hash.replace(/^#/, ""));
  const code = params.get(key);
  return code === null || code === "" ? null : code;
}

// The entry code of a link `agatha open` printed (`#s=`); `#c=` is an invitation's.
export function entryCodeFromLocation(location: Pick<Location, "hash">): string | null {
  return codeFromLocation(location, "s");
}

// A one-use code is redeemed only by the page people see. Chrome prerenders a
// URL typed or pasted into the address bar before Enter (document.prerendering,
// Prerender spec); a prerendered page that exchanged the code would burn it, and
// the page shown afterwards would find it used. Resolves once the page is shown.
export function whenShown(doc: Pick<Document, "addEventListener"> & { prerendering?: boolean }): Promise<void> {
  if (doc.prerendering !== true) {
    return Promise.resolve();
  }
  return new Promise((resolve) => doc.addEventListener("prerenderingchange", () => resolve(), { once: true }));
}

// WebAuthn RP ID is the host; browsers refuse an IP address, so the page must
// be at localhost (docs/spec-questions/0002).
export function localhostUrl(location: Pick<Location, "hostname" | "href">): string | null {
  if (location.hostname !== "127.0.0.1" && location.hostname !== "[::1]" && location.hostname !== "::1") {
    return null;
  }
  const url = new URL(location.href);
  url.hostname = "localhost";
  return url.toString();
}
