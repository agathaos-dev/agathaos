// The strings of the areas of the app (P15.16, decision ad58d7a6; the sidebar
// of P15.17 is in i18nSettings.ts): My account, Team, and the compact defaults
// of Work (the Board) and Organizations. In English; es and pt-BR in i18nEs.ts
// and i18nPtBR.ts. Kept apart from i18n.ts, which spreads them into each
// locale, so every locale holds every key (MessageKey).

export const navEn = {
  "nav.work": "Work",
  "account.title": "My account",
  "account.intro": "Your passkeys and the devices signed in as you. A device reads and drafts; only a passkey signs.",
  "account.addPasskey": "Add a passkey",
  "team.notAdmin": "Only an admin changes the project. Ask one to add people, roles or gates.",
  "team.signs": "Signs with a passkey",
  "team.cannotSign": "No passkey yet: cannot sign",
  "team.more": "Id, roles to grant and keys of {name}",
  "team.id": "Person id",
  "board.next": "Next for you:",
  "board.queue.all": "Your whole queue ({count})",
  "org.back": "Back to Settings",
  "sign.fromTeam": "Draft {short} was made in Settings, so no terminal printed its short id. Read what it changes before you sign.",
};

export type NavKey = keyof typeof navEn;
