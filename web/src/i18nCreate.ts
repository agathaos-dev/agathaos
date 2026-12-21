// The strings of the project selector and the Create page (P15.25): Create at
// the top of the sidebar, one line on what each kind is. In English; es and
// pt-BR in i18nEs.ts and i18nPtBR.ts. Kept apart from i18n.ts, which spreads
// them into each locale, so every locale holds every key (MessageKey).

export const createEn = {
  "side.create": "Create",
  "project.pick": "Project",
  "technical.project": "Project id",
  "create.title": "Create",
  "create.intro": "A task or an initiative in one project. You sign it with your passkey on the next page.",
  "create.kind": "What to create",
  "create.kindTask": "Task",
  "create.kindTaskHint": "The what: the unit a person or an agent takes, with its sessions, pull requests, evidence and a place in a queue.",
  "create.kindInitiative": "Initiative",
  "create.kindInitiativeHint": "The why: a goal with a brief that groups tasks and scopes roles and decisions.",
  "create.taskNeedsInitiative": "A task goes into an initiative where you may create tasks. Create the initiative first.",
  "create.none": "You cannot create in this project. Its devs and deciders create its tasks and initiatives.",
};

export type CreateKey = keyof typeof createEn;
