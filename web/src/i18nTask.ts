// The strings of the Task view laid out for reading (P15.19): the summary strip
// under the title, the Plan and References headings, and what an empty group
// says once instead of one empty heading per list. In English; es and pt-BR in
// i18nEs.ts and i18nPtBR.ts. Kept apart from i18n.ts, which spreads them into
// each locale, so every locale holds every key (MessageKey).

export const taskEn = {
  "task.summaryStrip": "Summary",
  "task.state": "State",
  "task.latestPr": "Latest pull request",
  "task.blockedBy": "Blocked by",
  "task.lastSession": "Last session by",
  "task.none": "None",
  "task.plan": "Plan",
  "task.planEmpty": "Nothing planned yet: no decision, open question or dependency.",
  "task.otherDecisions": "Other decisions in its scope",
  "task.refs": "References",
  "task.refsEmpty": "No evidence, gate result or anchor yet.",
};

export type TaskKey = keyof typeof taskEn;
