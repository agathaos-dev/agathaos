// The strings of invitations, a first passkey at the first signature, sign-in
// links for a new device and the pages before signing in (P15.13, decision
// a1be013a). In English; es and pt-BR in i18nEs.ts and i18nPtBR.ts. Kept apart
// from i18n.ts, which spreads them into each locale, so every locale holds
// every key (MessageKey).

export const invitesEn = {
  "join.title": "Join Agatha",
  "join.opening": "Opening your link…",
  "join.waiting": "Your invitation is not signed yet: {message}",
  "join.retry": "Try again",
  "join.expired": "This link was used already or has expired: {message}",
  "join.signIn": "Go to sign-in",
  "invite.emailTitle": "Invite a person",
  "invite.emailIntro":
    "Agatha drafts the person and the role, and gives you a one-use link to send them by any channel. You approve both next, with one passkey prompt. They can read their inbox as soon as both are signed, and create their passkey when they first sign.",
  "invite.emailPerson": "Person id",
  "invite.emailName": "Name",
  "invite.emailAddress": "Email address (optional: Agatha also emails the link)",
  "invite.emailRole": "Role",
  "invite.emailSend": "Invite",
  "invite.emailSignDrafts": "Sign the drafts",
  "invite.emailListTitle": "Invitations",
  "invite.emailState.sent": "Sent to {email}, open until {until}",
  "invite.emailState.used": "Joined from {email}",
  "invite.emailState.expired": "Expired: {email}",
  "passkey.firstTitle": "Create your passkey",
  "passkey.firstIntro":
    "You signed in without a passkey. Signing needs one: create it now, on this device. {approver} approves it once, then you sign.",
  "passkey.firstButton": "Create your passkey",
  "passkey.firstNoApprover": "No admin of {team} can approve a passkey yet.",
  "passkey.waiting": "Your passkey waits for {approver} to approve it (draft {short}). You can sign once they have; this page checks every few seconds.",
  "passkey.created": "Passkey created. {approver} approves it next.",
  "passkey.active": "Your passkey is approved. You can sign now.",
  "inbox.registrationsTitle": "Passkeys to approve",
  "inbox.registration": "{person} registered a passkey on {device}",
  "inbox.registrationNoDevice": "{person} registered a passkey",
  "inbox.registrationFingerprint": "Fingerprint words",
  "inbox.registrationWhy":
    "The invitation went to their address, so there is nothing to read aloud. Approve it only if {person} expects it.",
  "inbox.registrationApprove": "Approve with your passkey",
  "inbox.registrationApproved": "{person}'s passkey is approved.",
  "login.help": "No passkey on this device? Ask an admin of your project for a sign-in link.",
  "join.help": "A link works once. If it has expired, ask the admin who sent it for a new one.",
  "copyLink.copy": "Copy link",
  "copyLink.copied": "Copied",
  "invite.ready": "The invitation for {person} is ready. Copy the link and send it to them: it opens once you sign the drafts, once, for 7 days.",
  "invite.readyMailed": "The invitation for {person} is ready, and on its way to {email}. You can also copy the link: it opens once you sign the drafts, once, for 7 days.",
  "invite.linkLabel": "Invitation link for {person}",
  "invite.state.sent": "Open until {until}",
  "invite.state.used": "Joined",
  "invite.state.expired": "Expired",
  "invite.newLink": "New link",
  "invite.newLinkNote": "A link is shown once. New link issues another and the old one stops working.",
  "device.title": "Sign-in link for a new device",
  "device.intro": "For a member with no passkey on the device in front of them, or none yet: they create it the first time they sign. The link opens a session once, for 15 minutes; signing still takes their passkey.",
  "device.member": "Member",
  "device.button": "Create sign-in link",
  "device.linkLabel": "Sign-in link for {person}",
  "device.ready": "Send this link to {person}. It works once, until {until}.",
  "invitations.terminal": "Add a person from the terminal",
  "invitations.terminalBody": "Links to copy are for a project on a server. Here, an admin adds a person and grants their role from the terminal, then registers the passkey they request from their own node (the guide to add a developer).",
};

export type InvitesKey = keyof typeof invitesEn;
