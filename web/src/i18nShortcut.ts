// The strings of the Shortcut picker in Settings > Integrations (docs/decisions/0192).
// In English; es and pt-BR in i18nEs.ts and i18nPtBR.ts. The strings it shares with
// the ClickUp picker (filters, selection, pages) are i18nClickUp.ts's. Commands and
// Shortcut's own names (states, labels, epics) are not translated.

export const shortcutEn = {
  "shortcut.title": "Shortcut",
  "shortcut.about": "Pick Shortcut stories and import them once. After that, a changed title or description in Shortcut updates the task here until the task is worked in Agatha, and the story gets an agatha: label with the task's state. New stories never come in from here on their own.",
  "shortcut.notConfigured": "This node has no Shortcut token. The person who runs it stores one with the command below; on a server, the deployment sets AGATHA_SHORTCUT_TOKEN_FILE.",
  "shortcut.configured": "A Shortcut token is configured on this node. It never reaches this page.",
  "shortcut.configuredIn": "A Shortcut token for the workspace {workspace} is configured on this node. It never reaches this page.",
  "shortcut.cannotImport": "Only a person with the dev role in an initiative can import Shortcut stories into it.",
  "shortcut.error": "Shortcut answered with an error: {message}",
  "shortcut.from": "Stories from",
  "shortcut.from.group": "Team",
  "shortcut.from.epic": "Epic",
  "shortcut.from.iteration": "Iteration",
  "shortcut.from.query": "Search",
  "shortcut.doneName": "{name} (done)",
  "shortcut.search": "Words to search for",
  "shortcut.searchButton": "Search",
  "shortcut.state": "State",
  "shortcut.label": "Label",
  "shortcut.owner": "Owner",
  "shortcut.includeDone": "Include done stories",
  "shortcut.stories": "Stories",
  "shortcut.story": "Story",
  "shortcut.none": "No story matches these filters.",
  "shortcut.tooMany": "One import holds at most {max} stories, which one passkey prompt signs. Import the rest next.",
  "shortcut.importNote": "Each story becomes a proposal and a draft that accepts it. You sign them all at once with your passkey on the next page: your choice here is the confirmation.",
};

export type ShortcutKey = keyof typeof shortcutEn;
