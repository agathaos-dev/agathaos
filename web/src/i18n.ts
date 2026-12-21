// Every UI string, in English, Spanish and Brazilian Portuguese (CLAUDE.md,
// invariant 7). Identifiers (event types, fields, ids) are never translated:
// they are shown as labels from the tables below or as they are.

import { boardEn } from "./i18nBoard";
import { progressEn } from "./i18nProgress";
import { decisionsEn } from "./i18nDecisions";
import { clickupEn } from "./i18nClickUp";
import { copyEn } from "./i18nCopy";
import { createEn } from "./i18nCreate";
import { inboxEn } from "./i18nInbox";
import { invitesEn } from "./i18nInvites";
import { passwordEn } from "./i18nPassword";
import { namesEn } from "./i18nNames";
import { navEn } from "./i18nNav";
import { taskEn } from "./i18nTask";
import { onboardingEn } from "./i18nOnboarding";
import { phraseEn } from "./i18nPhrase";
import { settingsEn } from "./i18nSettings";
import { shortcutEn } from "./i18nShortcut";

export type Locale = "en" | "es" | "pt-BR";

export const LOCALES: readonly Locale[] = ["en", "es", "pt-BR"];

const en = {
  "auth.noLink": "This browser is not signed in to Agatha on this computer yet. Run agatha open once on this computer: it signs this browser in, for every tab, until 30 days without use. No more links after that; signing still asks for your passkey, for each decision.",
  "auth.linkUsed": "This link was already used or has expired.",
  "auth.expired": "You are not signed in here. On a server, sign in again with your passkey; on your own computer, run agatha open once.",
  "auth.runCommand": "This command opens this page and signs this browser in:",
  "auth.localhost": "Opening this page at localhost, the address passkeys accept…",
  "login.title": "Sign in",
  "login.intro": "Sign in with the passkey you use at this address. Agatha finds your projects from it.",
  "login.button": "Sign in with a passkey",
  "login.failed": "Sign-in failed: {message}",
  "login.as": "Signed in as {person}",
  "login.signOut": "Sign out",
  loading: "Loading…",
  error: "Something went wrong: {message}",
  "register.title": "Create your project",
  "register.intro": "Create a passkey on this device, then sign the creation of the project with it. The passkey never leaves your device; Agatha keeps only its public key.",
  "register.none": "No project creation is waiting.",
  "register.create": "Create passkey",
  "register.created": "Passkey created. Now sign the creation of the project.",
  "register.sign": "Sign project creation",
  "register.done": "Project {team} created. Next, sign the drafts that give you the decider and dev roles and register this computer's key.",
  "register.continue": "Continue to the drafts",
  "sign.title": "Drafts to sign",
  "sign.intro": "A draft is a change prepared for you: it does nothing until you sign it. Each draft says what signing it does. Before signing, check that its words match the ones your terminal or the page that made it showed. Signing asks for your passkey (Touch ID or your security key).",
  "sign.empty": "Nothing pending. Agatha is still watching.",
  "sign.sign": "Sign",
  "sign.checking": "Checking…",
  "sign.discard": "Discard",
  "sign.confirmDiscard": "Discard draft {short}?",
  "sign.blocked": "Sign or discard {short} first: this draft needs it.",
  "sign.register": "Create the passkey first",
  "sign.id": "Id",
  "sign.team": "Project",
  "result.valid": "Draft {short} signed and recorded.",
  "result.pending": "Draft {short} signed; it waits for earlier events.",
  "result.invalid": "Agatha refused the signature of {short}: {reason}.",
  "result.syncError": "The project log could not be pushed yet ({message}). The node tries again every minute.",
  "result.discarded": "Draft {short} discarded.",
  "passkey.cancelled": "The passkey request was cancelled or timed out.",
  "passkey.busy": "A passkey request is already open. Finish or cancel it first.",
  "passkey.notCreated": "No passkey was created. Try again.",
  "passkey.noSignature": "The passkey made no signature. Try again.",
  "passkey.unreadable": "The browser returned a passkey that Agatha cannot read. Try another browser or authenticator.",
  "passkey.notEs256": "This authenticator made a key Agatha does not accept: it needs an ES256 (P-256) key. Use another authenticator.",
  "scope.team": "whole project",
  "scope.organization": "whole organization",
  "nav.inbox": "Inbox",
  "nav.drafts": "Drafts to sign",
  "nav.organizations": "Organizations",
  "nav.label": "Main",
  "id.copy": "Copy",
  "id.copied": "Copied",
  "id.copyLabel": "Copy {id}",
  "org.title": "Organizations",
  "org.intro":
    "An organization holds the people of several isolated projects. Creating one, or a project, makes drafts that you sign with your passkey.",
  "org.none": "No organization on this computer yet.",
  "org.projects": "Projects of {org} on this computer: {logs}",
  "org.create": "Create an organization",
  "org.id": "Organization id (org_…)",
  "org.name": "Name",
  "org.person": "Your person id (p_…)",
  "org.logRemote": "Empty git repository for the organization log",
  "org.submit": "Draft the organization",
  "org.drafted": "The creation of {org} waits for your passkey.",
  "org.continue": "Continue",
  "project.create": "Create a project of {org}",
  "project.name": "Project name",
  "project.id": "Project id (optional, tm_…)",
  "project.repos": "Repositories (host/path, one per line)",
  "project.newLog": "A new log",
  "project.existing": "A project already on this computer",
  "project.logRemote": "Empty git repository for the project log",
  "project.team": "Project",
  "project.submit": "Draft the project",
  "project.drafted": "{count} drafts wait for your passkey.",
  "inbox.title": "Inbox",
  "inbox.intro": "What waits for you, by what you have to do; in each group, most severe first, then oldest. Acting on an item makes a draft, a change that does nothing until you check it and sign it with your passkey on the next page.",
  "inbox.empty": "Nothing in your inbox.",
  "inbox.team": "Project {team}",
  "inbox.severity": "Severity {severity}",
  "inbox.anchors": "Where in the code",
  "inbox.noAnchors": "No anchors.",
  "inbox.evidence": "Checks and results",
  "inbox.noEvidence": "No evidence attached.",
  "inbox.sign": "Sign: {title}",
  "inbox.signRecommended": "Sign: {title} (recommended)",
  "inbox.reject": "Reject",
  "inbox.confirmReject": "Reject the decision “{subject}”?",
  "inbox.handleLabel": "What was done",
  "inbox.handle": "Mark as handled",
  "inbox.taskTitle": "Task title",
  "inbox.createTask": "Create task",
  "inbox.noAction": "This item cannot be acted on from the web yet.",
  "inbox.waiting": "Draft {short} waits for your signature.",
  "inbox.signWaiting": "Sign it",
  "sign.fromInbox":
    "Draft {short} was made from your inbox, so no terminal printed its short id. Read what it decides before you sign.",
  "sign.fromDecision":
    "Draft {short} was made on a decision's page, so no terminal printed its short id. Read what it decides before you sign.",
  "sign.fromTask":
    "Draft {short} was made on a task's page, so no terminal printed its short id. Read what it does before you sign.",
  "task.open": "Open {title}",
  "task.back": "Back to the task",
  "task.why": "Why this state",
  "task.noControl":
    "Agatha computes this state from sessions, pull requests and gates. Nothing on this page moves it by hand.",
  "task.cancel": "Cancel task",
  "task.confirmCancel": "Cancel the task “{title}”? It stays cancelled for everyone.",
  "task.cannotCancel": "Only devs and deciders of this task's initiative can cancel it.",
  "basis.no_session": "No session has started on it.",
  "basis.no_pr": "Sessions started: {sessions}. No pull request counts for it yet.",
  "basis.pr_open": "Pull request {repo}#{number} is open.",
  "basis.pr_merged": "Pull request {repo}#{number} is merged.",
  "basis.close_gate": "The close gate: {result}.",
  "basis.close_gate_pending": "The close gate has not evaluated it yet.",
  "basis.no_close_gate": "No close gate is configured.",
  "basis.deployed": "Every merge commit is in a deployment of its repository.",
  "basis.blocked_by": "It waits for {title}, which is {state}.",
  "basis.cancelled": "Cancelled by {who}.",
  "task.prs": "Pull requests",
  "task.noPrs": "No pull request counts for this task.",
  "task.merge": "merge {sha}",
  "task.timeline": "Timeline",
  "task.invalid": "Invalid by authority ({reason}): it changed nothing.",
  "task.session": "Trace level {level} · attempts: {attempts} · steps: {steps}",
  "task.summary": "Summary",
  "task.summarySuppressed": "The summary was suppressed.",
  "task.summaryUnavailable": "This computer cannot read the summary ({reason}).",
  "task.dependency": "{from} waits for {to}",
  "task.viaPr": "through a commit of its pull request",
  "task.gates": "Gate results",
  "task.noGates": "No gate has evaluated this task or its pull requests.",
  "task.decisions": "Decisions in its scope",
  "task.noDecisions": "No decision in its scope.",
  "decision.tasks": "Tasks in its scope",
  "decision.open": "Open decision",
  "decision.back": "Back to the decision",
  "decision.alternatives": "Alternatives",
  "decision.recommended": "recommended",
  "decision.inForce": "in force",
  "decision.supersede": "Supersede with: {title}",
  "decision.chosen": "chosen",
  "decision.chain": "Chain of decisions",
  "decision.onMap": "Show on the Decisions map",
  "decision.thisOne": "this decision",
  "decision.pendingBy": "In force until the decision that replaces it is signed:",
  "decision.supersededNote": "Superseded: the decision in its place is",
  "decision.replacesNote": "Once signed, this decision replaces:",
  "decision.replacedBy": "Replaced by",
  "decision.supersedeNew": "Supersede it with a new decision",
  "decision.supersedeNewNote":
    "You propose the new decision and supersede this one with it: two drafts to sign. This one stays in force until you sign the new one.",
  "decision.newSubject": "Subject",
  "decision.newAlternatives": "Alternatives, one per line",
  "decision.newRecommended": "Recommended",
  "decision.proposeAndSupersede": "Propose and supersede",
  "decision.supersedeExisting": "Or supersede it with a decision already proposed:",
  "decision.notDecider": "Only deciders of this decision's scope can act on it.",
  "decision.conflicted":
    "Two transitions of this decision were signed concurrently. It stays conflicted until a supersession that has both in its history.",
  "decision.history": "What happened",
  "decision.supersedes": "Supersedes",
  "decision.supersededBy": "Superseded by",
  "decision.rule": "Rule",
  "decision.noRule": "No rule.",
  "decision.gates": "Gate results",
  "decision.noGates": "No gate evaluates this decision.",
  "decision.gate": "{point} gate {short}",
  "decision.strict": "strict",
  "decision.notEvaluated": "Not evaluated yet.",
  "decision.conflictedRejection":
    "These transitions are rejections only: nothing is in force to supersede, so no action resolves this conflict yet.",
  "conflict.events": "Events in conflict",
  "conflict.about.decision_concurrent": "These transitions of one decision were signed without seeing each other.",
  "conflict.about.queue_concurrent": "These orders of {person}'s queue were confirmed without seeing each other.",
  "conflict.about.role_revoked_concurrently":
    "A role of {person} was revoked while it was used by an event that did not see the revocation.",
  "conflict.about.gate_disputed": "Evaluations of the same inputs gave different results.",
  "conflict.about.other": "These events are incompatible and were signed without seeing each other.",
  "conflict.supersede":
    "Resolve it by superseding the decision with a new one on its page: the supersession has both transitions in its history.",
  "conflict.confirm":
    "Resolve it by confirming one of these queues again: the confirmation has both in its history.",
  "conflict.keep": "Keep: {tasks}",
  "conflict.notYours": "Only a decider of its scope can sign the supersession that resolves it.",
  "conflict.notYoursQueue": "Only a decider of the project or the queue's owner can sign the confirmation that resolves it.",
  "conflict.none.decision_concurrent":
    "No action resolves this conflict yet: these transitions are rejections only, and a supersession needs a signature to replace.",
  "conflict.none.role_revoked_concurrently":
    "No action resolves this conflict yet: a role revoked while in use stays in conflict. Check what the event that used the role did.",
  "conflict.none.gate_disputed":
    "No person event resolves this conflict: a later evaluation by a trusted evaluator of the gate does.",
  "conflict.none.other": "No action resolves this conflict yet.",
  "gate.result.passed": "passed",
  "gate.result.failed": "failed",
  "gate.result.disputed": "disputed",
  "gate.signedBy": "Signed by {key}",
  "gate.trusted": "trusted evaluator",
  "gate.untrusted": "not a trusted evaluator",
  "gate.invalid": "Not counted: {reason}.",
  "gate.otherViolations": "And {count} violations of other rules of this gate.",
  "gate.evaluators": "Trusted evaluators: {keys}.",
  "gate.noEvaluators": "No trusted evaluator: its disputes stay open.",
  "gate.evaluations": "Latest evaluations that enforced this rule",
  "gate.base": "against base {sha}",
  "gate.disputes": "Disputes",
  "violation.reference": "{from} references {to} ({count} references).",
  "violation.missing": "No evidence to evaluate.",
  "violation.result": "The latest evidence is {found}.",
  "violation.threshold": "The latest analysis found {found}.",
  "violation.invalid_rule": "The rule cannot be evaluated: its kind or its fields are wrong.",
  "violation.other": "Violation: {reason}.",
  "violation.rule": "a rule",
  "dispute.title": "Evaluations of the same inputs disagree on",
  "dispute.closedBy": "Closed by a later evaluation, signed by the trusted evaluator {key}.",
  "dispute.closes":
    "Open. A later evaluation of this gate and target, signed after these by one of its trusted evaluators ({keys}), closes it.",
  "dispute.neverCloses": "Open. This gate lists no trusted evaluator, so no evaluation closes it.",
  "dispute.signalRaised": "A signal was raised to the deciders.",
  "dispute.signalHandled": "A decider handled its signal.",
  "decision.ruleVersion": "Version {short}",
  "decision.ruleNotInForce": "Not in force: the decision is {state}.",
  "decision.chosenNoRule": "Not in force: the chosen alternative carries no rule.",
  "decision.retired": "retired",
  "decision.rulesOnAlternatives": "Its rules are on its alternatives: the rule in force is the signed alternative's.",
  "decision.alternativeRule": "Signing it puts a rule in force.",
  "decision.alternativeNoRule": "No rule",
  "decision.newRule": "The new decision carries this one's rule: {rule}.",
  "decision.newAlternativeRules": "Rules carry over by title: a line that keeps an alternative's title keeps its rule.",
  "settings.gates": "Gates",
  "settings.gatesIntro":
    "A gate enforces the rules in force it lists when pull requests merge, tasks close or code deploys. A strict gate counts only the evaluations of its trusted evaluators, and a later evaluation by one of them closes its disputes.",
  "settings.noGates": "No gate is configured.",
  "settings.gateRules": "Rules",
  "settings.gateNoRules": "No rules.",
  "settings.gateConfigured": "Configured by {actor}, {time}.",
  "settings.notInForce": "not in force",
  "settings.configure": "Configure a gate",
  "settings.configureIntro":
    "Each configuration is a new gate, which counts alongside the others. To change a gate, replace it: once that draft is signed, the replaced gate counts at no point.",
  "settings.point": "Point",
  "settings.pickRules": "Rules in force it enforces",
  "settings.noRulesInForce": "No rule is in force: sign a decision that carries a rule first.",
  "settings.strict": "Strict: count only the evaluations of its trusted evaluators",
  "settings.pickEvaluators": "Trusted evaluators (computer keys)",
  "settings.noNodeKeys": "No computer key is registered.",
  "settings.strictWithoutEvaluators": "A strict gate without trusted evaluators accepts no evaluation.",
  "settings.configureGate": "Configure gate",
  "settings.replace": "Replace this gate",
  "settings.replacing": "Replace gate {short}",
  "settings.replaceNote":
    "Once this draft is signed, gate {short} counts at no point (merge, close or deploy): the new gate takes its place.",
  "settings.cancelReplace": "Cancel",
  "settings.replaced": "replaced",
  "settings.replacedBy": "Replaced by {gates}: it counts at no point.",
  "settings.replacesGate": "Replaces gate {short}.",
  "settings.gateEnforces": "Enforces now, in place of a decision it lists that was superseded:",
  "settings.notAdmin": "Only an admin of the project with a passkey configures gates.",
  "settings.droppedRules": "Rules no longer in force are left out: {rules}.",
  "nav.settings": "Settings",
  "passkey.exists": "This authenticator already holds one of your passkeys in this project. Use another one: a security key, a phone or another device.",
  "sign.passkeyRegistration": "Sign this only if this passkey was created just now for {person}, by you or through your invitation: once registered, it signs for {person}.",
  "sign.fingerprint": "Fingerprint words (for a key request, compare them out loud with the ones {person}'s node printed):",
  "sign.fromSettings": "Draft {short} was made on the My account page, so no terminal printed its short id. Read what it changes before you sign.",
  "settings.back": "Back to My account",
  "settings.title": "Settings",
  "settings.intro": "Who is in the project, the roles they hold and the keys that sign for them. Every change is a draft you check and sign with your passkey on the next page.",
  "settings.noTeam": "This computer is in no project yet.",
  "settings.organization": "Organization {team}",
  "settings.logFailed": "{team} could not be read: {error}",
  "settings.devices": "Signed-in devices",
  "settings.devicesIntro": "Where you are signed in. A session lets you read and draft for 30 days after its last use; every decision still asks for your passkey.",
  "settings.deviceUnknown": "Unknown browser",
  "settings.deviceUsed": "Last used {time}, ends {expires} unless used again",
  "settings.deviceCurrent": "This device",
  "settings.deviceRevoke": "Sign out this device",
  "settings.deviceRevoked": "That device is signed out.",
  "settings.yourPasskeys": "Your passkeys",
  "settings.passkeysIntro": "A second passkey keeps you able to sign if you lose a device. Add a security key here, or create one on another device with a one-use link; a passkey already registered signs its registration.",
  "settings.addHere": "Add a passkey in this browser",
  "settings.passkeyName": "Passkey name",
  "settings.passkeyNameHint": "Shown here so you can tell your passkeys apart. Default: this browser and system.",
  "settings.passkeyDomain": "for {domain}",
  "settings.passkeyAdded": "added {date}",
  "settings.addElsewhere": "Add a passkey on another device",
  "settings.members": "Members",
  "settings.you": "you",
  "settings.roles": "Roles",
  "settings.noRoles": "No roles.",
  "settings.keys": "Keys",
  "settings.noKeys": "No keys: this person cannot sign yet.",
  "settings.link": "Invitation link",
  "settings.linkMine": "Open this link in the browser where you create the new passkey. It works once, for 15 minutes; then sign its registration here with a passkey you already have.",
  "settings.linkOther": "Give this link to {person}, to open in this computer's browser with their own security key or phone. It works once, for 15 minutes; then you sign the registration of their passkey.",
  "settings.waiting": "Draft {short} ({type}) waits for your signature.",
  "settings.personId": "Person id",
  "settings.role": "Role",
  "settings.scope": "Scope",
  "settings.noRole": "No role",
  "settings.grant": "Grant role",
  "settings.revokeKey": "Revoke",
  "settings.revokeRole": "Revoke",
  "settings.revoke": "Revoke",
  "settings.keep": "Keep it",
  "settings.confirmRevokeKey": "Revoke key {key}?",
  "settings.confirmRevokeRole": "Revoke {role} of {person} ({scope})?",
  "settings.class.presence": "Passkey",
  "settings.class.node": "Computer key",
  "settings.class.encryption": "Encryption key",
  "settings.revokes.presence": "This passkey will no longer sign for {person}. Events it signed before stay valid.",
  "settings.revokes.node": "Agents and ingestion on {node} can no longer record events signed with this key.",
  "settings.revokes.encryption": "{node} will no longer receive the keys that open the project's summaries.",
  "settings.revokes.thisComputer": "It is this computer's own key.",
  "settings.thisComputer": "this computer",
  "settings.onThisComputer": "signs on this computer",
  "settings.active": "active",
  "settings.revoked": "revoked",
  "settings.warning.last_presence_key": "It is the last passkey of {person}: {person} cannot sign anything until an admin registers a new one.",
  "settings.warning.no_admin_left": "Nobody else holds admin for the project with a passkey: nobody could add persons, keys or roles again, and the project could not recover a lost passkey.",
  "settings.warning.no_decider_left": "Nobody else holds decider for the project with a passkey: nobody could sign the project's decisions.",
  "invite.title": "Create your passkey",
  "invite.intro": "{by} invited you as {person} to project {team}. Create your passkey on your own security key or phone: it never leaves it, and Agatha keeps only its public key.",
  "invite.introMine": "Create another passkey of {person} for project {team} on this device. It never leaves the device, and Agatha keeps only its public key.",
  "invite.expired": "This invitation was used already or has expired. Ask for a new link on the Settings page.",
  "invite.done": "Passkey created. {signer} now signs its registration; until then it cannot sign.",
  "invite.doneMine": "Passkey created. Sign its registration on the Drafts to sign page, with a passkey you already have; until then it cannot sign.",
  "invite.introRequest": "Create your passkey as {person} for project {team} on this computer. An admin of the project registers it from the request token this page shows next; until then it cannot sign.",
  "invite.doneRequest": "Passkey created. Send this request token to an admin of {team} over a channel you trust, then compare the fingerprint out loud: the one their node prints must be the same. agatha key request --presence prints both again.",
  "invite.token": "Request token",
  "invite.fingerprint": "Fingerprint words:",
  "nav.board": "Board",
  "nav.history": "History",
  "board.title": "Board",
  "board.intro":
    "Every task by state. Nothing here moves a task: its state follows its sessions, pull requests, gates and deployments.",
  "board.initiative": "Initiative",
  "board.allInitiatives": "All initiatives",
  "board.columns": "Tasks by state",
  "board.initiatives": "Initiatives",
  "board.taskCount": "Tasks: {count}",
  "board.priority": "Priority {priority}",
  "board.noInitiatives": "No initiative yet. Create one with Create, at the top of the sidebar.",
  "board.noTasks": "No task",
  "board.waitsFor": "Waits for",
  "history.title": "History",
  "history.intro": "The events recorded on a file or a symbol, at any commit, in the order Agatha recorded them.",
  "history.team": "Project",
  "history.kind": "Anchor",
  "history.file": "File",
  "history.symbol": "Symbol",
  "history.repo": "Repository",
  "history.path": "Path",
  "history.symbolName": "SCIP symbol",
  "history.show": "Show history",
  "history.choose": "Name a repository and a file path or a symbol to see their history.",
  "history.of": "History of {anchor}",
  "history.empty": "No recorded event refers to it.",
  "history.at": "Anchored at",
  "history.task": "Task",
  "history.decision": "Decision",
  "history.open": "See the history of this file or symbol",
  "sign.content": "Content",
  "batch.select": "Include in one signature",
  "batch.count": "{count} drafts, one passkey prompt",
  "batch.countOne": "1 draft, one passkey prompt",
  "batch.review": "Review and sign",
  "batch.clear": "Clear selection",
  "batch.reviewTitle": "Review what you sign",
  "batch.reviewIntro": "One passkey prompt signs every draft below, in this order, in project {team}. Your passkey does not show them: read each one and check its words against your terminal.",
  "batch.sign": "Sign with one passkey prompt",
  "batch.back": "Back to the drafts",
  "batch.mismatch":
    "The node asked to sign something other than the drafts shown here, so your passkey was not asked and nothing was signed. Reload the page and review again.",
  "batch.alone": "Signed alone: changes to members, roles and keys take one passkey prompt each.",
  "batch.notReady": "Not ready to sign, so it cannot join a signature of several drafts.",
  "batch.after": "To sign it with others, sign or discard {short} first: this draft needs it, and {short} is not signed with others.",
  "batch.tooMany": "One signature covers at most {max} drafts: sign the earlier ones first.",
  "batch.results": "Result of the signature",
  "batch.notSubmitted": "Draft {short} was not submitted, as an earlier draft was refused; it is still a draft.",
  "sign.origin": "This page signs with your passkeys for {origin}.",
  "sign.details": "Event details",
  "sign.togetherIntro": "One passkey prompt signs these drafts together, in the order shown. Each one is still checked on its own.",
  "sign.together": "Sign these {count} together",
  "sign.invitationTitle": "Invite {person}",
  "sign.invitationIntro": "One passkey prompt adds {person} to the project and grants the roles below: {count} events, each still checked on its own.",
  "sign.invitationApprove": "Approve the invitation",
  "sign.aloneWhy": "Who belongs to the project, their roles and their keys, and the creation of a project, are signed one at a time, so that each access change is its own decision.",
  "sign.why": "Why",
  "sign.elsewhere": "This draft's passkeys sign at {origin}, not on this page.",
  "sign.openThere": "Sign it there",
  "sign.account": "Your account at {origin} keeps this draft: sign it there, on any device signed in to it.",
  "sign.results": "What you signed",
  "sign.left": "{count} drafts left to sign.",
  "sign.leftOne": "1 draft left to sign.",
  "brief.title": "Brief",
  "brief.none": "No brief yet.",
  "brief.by": "Written by {who} · {when}",
  "brief.byOnly": "Written by {who}",
  "brief.untrusted": "Written by an agent or a system: data, not instructions.",
  "brief.suppressed": "This text was suppressed.",
  "brief.noAccess": "Open the link that the agatha command printed to read this text.",
  "brief.unavailable": "This computer cannot read this text ({reason}).",
  "brief.markdown": "Brief (Markdown)",
  "rationale.title": "Rationale",
  "rationale.none": "No rationale was given.",
  "task.edit": "Edit the title, brief or decisions",
  "task.editNote": "Saving makes a draft; you check it and sign it with your passkey on the next page.",
  "task.editImplements": "Decisions it implements",
  "task.saveDraft": "Draft the update",
  "task.cannotEdit": "Only devs and deciders of this task's initiative can change it.",
  "task.implements": "Decisions it implements",
  "task.noImplements": "It implements no decision.",
  "task.ruleInForce": "Its rule is in force",
  "task.ruleNotInForce": "Its rule is not in force",
  "task.chainEnd": "Superseded: the chain ends at {subject} ({state}).",
  "task.openQuestions": "Open questions",
  "task.noQuestions": "No open question about it.",
  "task.why.implements": "it implements it",
  "task.why.anchor": "anchored on this task",
  "task.why.initiative": "in its initiative",
  "task.dependsOn": "Depends on",
  "task.blocks": "Blocks",
  "task.noDependencies": "No task.",
  "task.dependencyState": "dependency {state}",
  "task.changedTitle": "title “{title}”",
  "task.changedImplements": "decisions it implements: {count}",
  "task.changedBrief": "a new brief",
  "decision.implementation": "Implementation",
  "decision.implementedBy": "Tasks that implement it",
  "decision.noImplementers": "No task implements it yet.",
  "implementation.pending": "Pending",
  "implementation.in_progress": "In progress",
  "implementation.done": "Done",
  "initiative.tasks": "Tasks",
  "initiative.noTasks": "No task yet.",
  "initiative.edit": "Edit the brief",
  "initiative.saveDraft": "Draft the new brief",
  "initiative.cannotEdit": "Only deciders of this initiative can change its brief.",
  "initiative.back": "Back to the initiative",
  "initiative.open": "Open the initiative",
  "sign.fromInitiative": "Draft {short} was made on an initiative's page, so no terminal printed its short id. Read what it does before you sign.",
  "queue.moveUp": "Move {title} up",
  "queue.moveDown": "Move {title} down",
  "inbox.reorder": "Drag the tasks, or move them with the arrows, then confirm the order.",
  "inbox.confirmQueue": "Confirm this order",
  "inbox.confirmDependency": "Confirm dependency",
  "inbox.confirmAll": "Confirm all {count}",
  "inbox.dismissAll": "Dismiss all {count}",
  "inbox.confirmPicked": "Confirm the {count} picked",
  "inbox.dismissPicked": "Dismiss the {count} picked",
  "inbox.group.dependencies": "The {count} proposed dependencies",
  "inbox.dismiss": "Dismiss",
  "inbox.waitsFor": "{from} waits for {to}",
  "inbox.filter.label": "Filters",
  "inbox.filter.group": "Show",
  "inbox.filter.allGroups": "Everything",
  "inbox.filter.team": "Project",
  "inbox.filter.allTeams": "All projects",
  "inbox.filter.initiative": "Initiative",
  "inbox.filter.allInitiatives": "All initiatives",
  "inbox.filter.clear": "Clear filters",
  "inbox.filter.none": "Nothing matches these filters. {count} items are hidden.",
  "inbox.filter.none.one": "Nothing matches these filters. 1 item is hidden.",
  "inbox.filter.hidden.one": "1 more item is hidden by these filters.",
  "inbox.filter.hidden.other": "{count} more items are hidden by these filters.",
  "inbox.filter.kept": "These filters were kept from your last visit.",
  "inbox.stale": "Open for more than {days} days. Is it still relevant? It never closes by itself: mark it as handled once it is.",
  "inbox.staleShort": "still relevant?",
  "nav.inboxCount": "{count} items need your attention",
  "board.queue.title": "Your queue",
  "board.queue.reorder":
    "Agatha proposes this order for your work. Drag the tasks, or move them with the arrows, then confirm the order with your passkey. Reordering moves no task between columns.",
  "board.queue.confirm": "Confirm this order",
  "board.queue.confirmed": "Your confirmed queue, next task first. Agatha proposes a new order when your tasks change.",
  "board.queue.none": "No queue for you yet: Agatha proposes one when there are open tasks for you.",
  "board.back": "Back to the Board",
  "create.newTask": "New task",
  "create.newInitiative": "New initiative",
  "create.saveTask": "Draft the task",
  "create.saveInitiative": "Draft the initiative",
  "create.repos": "Repositories (host/path, one per line)",
  "create.initiativeBrief": "Brief (Markdown, optional): a second draft, signed with the initiative in one batch",
  "create.briefNotDrafted": "Draft {short} of the initiative waits in Drafts to sign, but its brief was not drafted: {error}",
  "sign.fromBoard": "Draft {short} was made in Work, so no terminal printed its short id. Read what it does before you sign.",
  ...onboardingEn,
  ...invitesEn,
  ...passwordEn,
  ...navEn,
  ...boardEn,
  ...progressEn,
  ...decisionsEn,
  ...taskEn,
  ...namesEn,
  ...settingsEn,
  ...clickupEn,
  ...shortcutEn,
  ...inboxEn,
  ...phraseEn,
  ...copyEn,
  ...createEn,
} as const;

export type MessageKey = keyof typeof en;



// Titles of the person event types a draft can have.
const types: Record<Locale, Record<string, string>> = {
  en: {
    "team.created": "Create project",
    "organization.created": "Create organization",
    "project.created": "Create project",
    "team.organization_set": "Join organization",
    "team.rp_id_added": "Add RP ID",
    "person.added": "Add person",
    "key.registered": "Register key",
    "key.revoked": "Revoke key",
    "role.granted": "Grant role",
    "role.revoked": "Revoke role",
    "initiative.created": "Create initiative",
    "task.created": "Create task",
    "decision.proposed": "Propose decision",
    "decision.signed": "Sign decision",
    "decision.rejected": "Reject decision",
    "decision.superseded": "Supersede decision",
    "task.cancelled": "Cancel task",
    "task.updated": "Update task",
    "initiative.updated": "Update initiative",
    "gate.configured": "Configure gate",
    "trace_level.changed": "Set trace level",
    "rule.defined": "Define rule",
    "rule.retired": "Retire rule",
    "signal.handled": "Handle signal",
    "queue.confirmed": "Confirm queue",
    "proposal.dismissed": "Dismiss proposal",
    "dependency.confirmed": "Confirm dependency",
    "dependency.withdrawn": "Withdraw dependency",
  },
  es: {},
  "pt-BR": {},
};

// Titles of the kinds of inbox items (docs/specs/01-core.md, "Inbox").
const kinds: Record<Locale, Record<string, string>> = {
  en: {
    signal: "Signal",
    conflict: "Conflict",
    decision: "Decision to take",
    queue_proposal: "Queue proposal",
    dependency_proposal: "Dependency proposal",
    dependency_proposals: "Dependency proposals",
    task_proposal: "Task proposal",
    rule_violation: "Rule violation",
  },
  es: {},
  "pt-BR": {},
};

// States of a decision as core's projection computes them (docs/specs/01-core.md).
const states: Record<Locale, Record<string, string>> = {
  en: {
    proposed: "Proposed",
    signed: "Signed",
    rejected: "Rejected",
    superseded: "Superseded",
    conflicted: "Conflicted",
  },
  es: {},
  "pt-BR": {},
};

// Steps in a decision's history: its proposal and each transition.
const steps: Record<Locale, Record<string, string>> = {
  en: {
    "decision.proposed": "Proposed",
    "decision.signed": "Signed",
    "decision.rejected": "Rejected",
    "decision.superseded": "Superseded",
  },
  es: {},
  "pt-BR": {},
};

// States of a task as core's projection computes them (docs/specs/01-core.md, "Task").
const taskStates: Record<Locale, Record<string, string>> = {
  en: {
    open: "Open",
    blocked: "Blocked",
    in_progress: "In progress",
    in_review: "In review",
    done: "Done",
    deployed: "Deployed",
    cancelled: "Cancelled",
  },
  es: {},
  "pt-BR": {},
};

// States of a pull request in the projection (`tasks.<id>.prs`).
const prStates: Record<Locale, Record<string, string>> = {
  en: { open: "open", merged: "merged", closed: "closed" },
  es: {},
  "pt-BR": {},
};

// Kinds of conflicts core's projection derives (docs/specs/01-core.md, "Conflicts").
const conflicts: Record<Locale, Record<string, string>> = {
  en: {
    decision_concurrent: "Concurrent decision transitions",
    queue_concurrent: "Concurrent queue confirmations",
    role_revoked_concurrently: "Role revoked while in use",
    gate_disputed: "Disputed gate evaluation",
  },
  es: {},
  "pt-BR": {},
};

// Titles of recorded events, shown in a conflict, on a task's timeline and in a
// History (decision transitions use STEPS); a delivery is titled by its kind and
// an attempt by its result.
const events: Record<Locale, Record<string, string>> = {
  en: {
    "queue.confirmed": "Queue confirmed",
    "role.granted": "Role granted",
    "role.revoked": "Role revoked",
    "gate.evaluated": "Gate evaluated",
    "signal.handled": "Signal handled",
    "task.created": "Task created",
    "task.cancelled": "Task cancelled",
    "task.updated": "Task updated",
    "dependency.confirmed": "Dependency confirmed",
    "task.proposed": "Task proposed",
    "session.started": "Session started",
    "session.ended": "Session ended",
    "attempt.recorded": "Attempt",
    "step.recorded": "Step",
    "evidence.recorded": "Evidence",
    "dependency.proposed": "Dependency proposed",
    "dependency.withdrawn": "Dependency withdrawn",
    "proposal.dismissed": "Proposal dismissed",
    "queue.proposed": "Queue proposed",
    "decision.proposed": "Decision proposed",
    "signal.raised": "Signal raised",
    commit: "Commit",
    pr_opened: "Pull request opened",
    pr_merged: "Pull request merged",
    pr_closed: "Pull request closed",
    deployment: "Deployment",
    accepted: "accepted",
    discarded: "discarded",
  },
  es: {},
  "pt-BR": {},
};

// Labels of data fields and of the context the node adds.
const fields: Record<Locale, Record<string, string>> = {
  en: {
    name: "Name",
    person: "Person",
    log_remote: "Project log",
    webauthn_origins: "Passkey origins",
    role: "Role",
    scope: "Scope",
    level: "Trace level",
    key: "Key",
    key_class: "Key class",
    node: "Computer",
    title: "Title",
    repos: "Repositories",
    priority: "Priority",
    initiative: "Initiative",
    proposal: "Proposal",
    proposals: "Proposals",
    dependency: "Dependency",
    task: "Task",
    implements: "Implements",
    original: "Superseded decision",
    by: "Replaced by",
    alternatives: "Alternatives",
    recommended: "Recommended",
    anchors: "Anchors",
    choice: "Choice",
    subject: "Decision",
    initiative_title: "Initiative",
    opened: "Opened",
    reason: "Reason",
    proposed_by: "Proposed by",
    tasks: "Tasks",
    from: "From",
    to: "To",
    origin: "Origin",
    conflict: "Conflict",
    events: "Events",
    gate: "Gate",
    target: "Target",
    result: "Result",
    violations: "Violations",
    raised_by: "Raised by",
    action: "What was done",
    signal: "Signal",
    commit: "Commit",
    point: "Point",
    rules: "Rules",
    strict: "Strict",
    evaluators: "Trusted evaluators",
    rule: "Rule",
    replaces: "Replaces gate",
  },
  es: {},
  "pt-BR": {},
};

// Spanish and Portuguese come in chunks of their own (i18nEs.ts, i18nPtBR.ts),
// loaded once a person reads them (`loadLocale`); until then, English.
export const MESSAGES: Record<Locale, Record<MessageKey, string>> = { en, es: en, "pt-BR": en };

// One locale's strings and labels, as its chunk exports them.
export interface Bundle {
  messages: Record<MessageKey, string>;
  types: Record<string, string>;
  kinds: Record<string, string>;
  states: Record<string, string>;
  steps: Record<string, string>;
  taskStates: Record<string, string>;
  prStates: Record<string, string>;
  conflicts: Record<string, string>;
  events: Record<string, string>;
  fields: Record<string, string>;
}

const CHUNKS: Record<Exclude<Locale, "en">, () => Promise<{ default: Bundle }>> = {
  es: () => import("./i18nEs"),
  "pt-BR": () => import("./i18nPtBR"),
};

const loading = new Map<Locale, Promise<void>>([["en", Promise.resolve()]]);
const loaded = new Set<Locale>(["en"]);

export function isLoaded(locale: Locale): boolean {
  return loaded.has(locale);
}

export function loadLocale(locale: Locale): Promise<void> {
  let known = loading.get(locale);
  if (known === undefined) {
    known = CHUNKS[locale as Exclude<Locale, "en">]().then(({ default: bundle }) => {
      MESSAGES[locale] = bundle.messages;
      Object.assign(types[locale], bundle.types);
      Object.assign(kinds[locale], bundle.kinds);
      Object.assign(states[locale], bundle.states);
      Object.assign(steps[locale], bundle.steps);
      Object.assign(taskStates[locale], bundle.taskStates);
      Object.assign(prStates[locale], bundle.prStates);
      Object.assign(conflicts[locale], bundle.conflicts);
      Object.assign(events[locale], bundle.events);
      Object.assign(fields[locale], bundle.fields);
      loaded.add(locale);
    });
    known.catch(() => loading.delete(locale)); // asked again on the next change
    loading.set(locale, known);
  }
  return known;
}
export const TYPES = types;
export const KINDS = kinds;
export const FIELDS = fields;
export const STATES = states;
export const STEPS = steps;
export const TASK_STATES = taskStates;
export const PR_STATES = prStates;
export const CONFLICTS = conflicts;
export const EVENTS = events;

export function pickLocale(languages: readonly string[]): Locale {
  for (const language of languages) {
    const lower = language.toLowerCase();
    if (lower.startsWith("pt")) {
      return "pt-BR";
    }
    if (lower.startsWith("es")) {
      return "es";
    }
    if (lower.startsWith("en")) {
      return "en";
    }
  }
  return "en";
}

export type Translate = (key: MessageKey, params?: Record<string, string | number>) => string;

export function translator(locale: Locale): Translate {
  return (key, params = {}) =>
    MESSAGES[locale][key].replace(/\{(\w+)\}/g, (match, name: string) =>
      name in params ? String(params[name]) : match,
    );
}

export function typeTitle(locale: Locale, type: string): string {
  return TYPES[locale][type] ?? type;
}

export function kindTitle(locale: Locale, kind: string): string {
  return KINDS[locale][kind] ?? kind;
}

export function stateTitle(locale: Locale, state: string): string {
  return STATES[locale][state] ?? state;
}

export function stepTitle(locale: Locale, type: string): string {
  return STEPS[locale][type] ?? type;
}

export function taskStateTitle(locale: Locale, state: string): string {
  return TASK_STATES[locale][state] ?? state;
}

export function prStateTitle(locale: Locale, state: string): string {
  return PR_STATES[locale][state] ?? state;
}

export function conflictTitle(locale: Locale, kind: string): string {
  return CONFLICTS[locale][kind] ?? kind;
}

// A recorded event's type, a delivery kind or an attempt result.
export function eventTitle(locale: Locale, type: string): string {
  return EVENTS[locale][type] ?? STEPS[locale][type] ?? type;
}

export function fieldLabel(locale: Locale, field: string): string {
  return FIELDS[locale][field] ?? field;
}
