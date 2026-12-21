// The strings of the Board laid out like Shortcut's (P15.18): the toolbar's
// filters and grouping, the state tabs of a phone, and the markers of a compact
// card. In English; es and pt-BR in i18nEs.ts and i18nPtBR.ts. Kept apart from
// i18n.ts, which spreads them into each locale, so every locale holds every key
// (MessageKey).

export const boardEn = {
  "board.toolbar": "Filter the board",
  "board.owner": "Owner",
  "board.allOwners": "Everyone",
  "board.noOwner": "Nobody yet",
  "board.search": "Search",
  "board.searchHint": "Title or initiative",
  "board.group": "Group by",
  "board.groupNone": "No grouping",
  "board.groupInitiative": "Initiative",
  "board.laneDone": "all done",
  "board.clear": "Clear filters",
  "board.noMatch": "No task matches these filters.",
  "board.states": "States",
  "board.ownerOf": "With {name}",
  "board.blockedBy": "Blocked by {count}",
  "board.openDecisions": "Open decisions: {count}",
  "board.evidenceCount": "Evidence: {count}",
};

export type BoardKey = keyof typeof boardEn;
