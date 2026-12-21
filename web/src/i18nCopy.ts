// The strings of the UX v1 copy pass (P15.24, docs/decisions/0172): the next
// step every empty state names (a link only where the sidebar has none), and
// the Inbox's link to Next and queue, where a queue is confirmed. In English;
// es and pt-BR in i18nEs.ts and i18nPtBR.ts. Kept apart from i18n.ts, which
// spreads them into each locale, so every locale holds every key (MessageKey).

export const copyEn = {
  "empty.inboxNext": "Decisions, questions and proposals for you show up here. Until then, your work is in",
  "empty.draftsNext": "A draft shows up here when you act on a task, a decision or Settings, or on an item of your Inbox.",
  "empty.start": "Create your organization and its first project in Get started.",
  "empty.registerCli": "In a terminal, agatha team create makes a project on its own.",
  "empty.historyNext":
    "Check the repository and the path, or look up a symbol instead. Only files and symbols that decisions, tasks or rules point to have a history.",
  "empty.orgNext": "Create one with the form below; you sign it with your passkey.",
  "empty.board": "No task yet.",
  "empty.boardNext": "Create the first one with Create, at the top of the sidebar.",
  "empty.boardWait": "Tasks show up here once a dev or decider of the project creates one.",
  "empty.initiativesWait": "No initiative yet. They show up here once a decider of the project creates one.",
  "inbox.queueThere": "Reorder and confirm in Next and queue",
  "work.backQueue": "Back to Next and queue",
  "work.backInitiatives": "Back to Initiatives",
};

export type CopyKey = keyof typeof copyEn;
