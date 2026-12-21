// The strings of the guided flows (P15.5): Get started, invitations sent again
// and Add a server. In English; es and pt-BR in i18nEs.ts and i18nPtBR.ts. Kept
// apart from i18n.ts, which spreads them into each locale, so every locale
// holds every key (MessageKey).

export const onboardingEn = {
  "nav.start": "Get started",
  "start.title": "Get started",
  "start.intro":
    "Six steps take you from an empty node to a first signed decision. Agatha reads where you are from the log, so you can leave and come back: you continue at the step you were on.",
  "start.progress": "Step {n} of {total}",
  "start.state.done": "Done",
  "start.state.waiting": "Waiting for your signature",
  "start.state.todo": "To do",
  "start.here": "You are here",
  "start.organization.title": "Create your organization",
  "start.organization.intro": "An organization holds your projects and the people who work on them. Its log, the signed record of everything decided, lives in an empty git repository you own, such as git@github.com:acme/acme-log.git.",
  "start.organization.waiting": "The creation of {org} waits for your passkey.",
  "start.organization.register": "Create your passkey and sign",
  "start.organization.sign": "Sign the creation",
  "start.organization.done": "Organization {org} is in its log.",
  "start.project.title": "Create your first project",
  "start.project.intro":
    "A project is one log of decisions and tasks for one or more code repositories. Its log is another empty git repository.",
  "start.project.waiting": "The drafts of the project wait for your passkey.",
  "start.project.continue": "Sign the drafts",
  "start.project.done": "Project {project} is in its log.",
  "start.repository.title": "Link your repository",
  "start.repository.intro":
    "Run this command in a terminal, inside your checkout of {repos}. Agents and git hooks then know which project the repository belongs to.",
  "start.repository.done": "Linked: {linked}.",
  "start.passkey.title": "Your passkey",
  "start.passkey.intro":
    "Your passkey signs everything you decide. It never leaves your device, and nobody can sign for you without it.",
  "start.passkey.done": "{person} signs with a passkey in {project}. You created it with the organization.",
  "start.passkey.todo": "{person} has no passkey in {project} yet. Add one in Settings.",
  "start.passkey.settings": "Open Settings",
  "start.session.title": "Your first agent session",
  "start.session.intro":
    "Agents work on tasks. Run this command in your checkout, or let your agent call agatha_start_session. This page sees the session as soon as it is in the log.",
  "start.session.noTask": "First create a task for the agent to work on. It is a draft you sign, like the others.",
  "start.session.waiting": "Waiting for the session to appear in the log…",
  "start.session.done": "The agent session is in the log.",
  "start.decision.title": "Sign your first decision",
  "start.decision.intro":
    "Agents propose; people decide. When an agent proposes a decision, it waits in your inbox: open it, choose an alternative and sign it with your passkey.",
  "start.decision.waiting": "{count} proposals wait in your inbox.",
  "start.decision.open": "Open the inbox",
  "start.decision.done": "Your first decision is signed.",
  "start.finished":
    "All set: your organization, project, repository, passkey, agent session and first decision are in the log.",
  "start.hosted":
    "This is a hosted server. An organization is founded on its founder's own computer; from there, add this server in Settings, Add a server.",
  "start.command": "Command to run",
  "start.copy": "Copy",
  "start.copied": "Copied",
  "start.back": "Back to Get started",
  "sign.fromStart":
    "Draft {short} was made on Get started, so no terminal printed its short id. Read what it does before you sign.",
  "invite.domain": "This passkey works at {origin} only (domain {rp_id}).",
  "server.title": "Add a server",
  "server.intro": "A hosted server is one more node of this project: it reads the log as an observer and never decides. Follow the steps in order. Each change is signed with your passkey; people, roles and keys are signed one at a time.",
  "server.step": "Step {n} of {total}",
  "server.origin.title": "The server's address",
  "server.origin.label": "Address (origin)",
  "server.origin.hint": "For example https://app.example.com. People sign in with passkeys at this address.",
  "server.origin.add": "Add the address",
  "server.origin.done": "{origin} is an address of this project.",
  "server.person.title": "The server's person",
  "server.person.id": "Person id",
  "server.person.name": "Name",
  "server.person.add": "Add it as an observer",
  "server.person.done": "{person} is a member with the observer role.",
  "server.passkey.title": "A temporary passkey",
  "server.passkey.command":
    "On the server, run this command. It prints a link: open it and create a passkey named “{name}”. The page then shows a request token and a fingerprint.",
  "server.passkey.token": "Request token from the server",
  "server.passkey.check": "Show the fingerprint",
  "server.passkey.compare": "Read these words one by one and compare them with the ones the server's page shows.",
  "server.passkey.matches": "It matches",
  "server.passkey.mismatch": "It does not match",
  "server.passkey.refused":
    "Nothing was registered. A different fingerprint means a different key: another person's token, or a copy error. Run the command on the server again and paste the new token.",
  "server.passkey.done": "The temporary passkey {key} is registered.",
  "server.keys.title": "The server's keys",
  "server.keys.command":
    "On the server, run these commands. At the server's address, sign in with the temporary passkey, sign both drafts one by one and sign out.",
  "server.keys.waiting":
    "Waiting for the server's computer key and encryption key in the log. Run agatha sync here once the server has signed them.",
  "server.keys.done": "The server's computer key and encryption key are registered.",
  "server.revoke.title": "Revoke the temporary passkey",
  "server.revoke.intro": "The server no longer needs it. Revoke it here, then delete it from your authenticator.",
  "server.revoke.button": "Revoke {key}",
  "server.done": "The server is added. Run agatha sync: this computer shares the project's content keys with it.",
} as const;

export type OnboardingKey = keyof typeof onboardingEn;
