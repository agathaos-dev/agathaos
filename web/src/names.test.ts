import { describe, expect, it } from "vitest";

import { translator } from "./i18n";
import { actorCode, actorName, invalidText, keyName, namesOf, personName } from "./names";
import { membersView } from "./testing/technical";

const t = translator("en");
const names = namesOf(membersView("tm_acme", { p_luis: "Luis", p_ana: "Ana", p_founder: "p_founder" }));

describe("people by name (P15.22)", () => {
  it("names a person by the name the log gave them, and never by their id", () => {
    expect(personName("p_luis", names, t)).toBe("Luis");
    expect(personName("p_nobody", names, t)).toBe("someone");
    // A team's founder: core names them by their id, which is no name.
    expect(personName("p_founder", names, t)).toBe("someone");
  });

  it("names agents, systems and persons", () => {
    expect(actorName({ kind: "person", person: "p_ana" }, names, t)).toBe("Ana");
    expect(actorName({ kind: "agent", person: "p_luis", tool: "claude-code" }, names, t)).toBe("claude-code for Luis");
    expect(actorName({ kind: "system", person: "p_luis", source: "git" }, names, t)).toBe("git for Luis");
    expect(actorName({ kind: "system", node: "n_ci", source: "agatha-scan" }, names, t)).toBe("agatha-scan on n_ci");
    expect(actorName({ kind: "system" }, names, t)).toBe("a system");
    expect(actorName(null, names, t)).toBe("someone");
    expect(actorCode({ kind: "agent", person: "p_luis", tool: "claude-code" })).toBe("p_luis · claude-code");
  });

  it("names a key by its computer and person, or says it has no name", () => {
    const keys = {
      k_ci: { person: "p_luis", node: "n_ci", active: true, this_node: false },
      k_old: { person: "p_ana", node: null, active: false, this_node: false },
      k_lost: null,
    };
    expect(keyName("k_ci", keys, names, t)).toBe("the key of n_ci (Luis)");
    expect(keyName("k_old", keys, names, t)).toBe("a key of Ana · revoked");
    expect(keyName("k_lost", keys, names, t)).toBe("an unnamed key");
    expect(keyName("k_unknown", keys, names, t)).toBe("an unnamed key");
  });

  it("says why an event is not valid in a plain sentence", () => {
    expect(invalidText("role_missing", t)).toBe("Not valid: signed by someone without that role. It changed nothing.");
    expect(invalidText("something_new", translator("es"))).toBe("No es válido: Agatha no aceptó a quien lo firmó. No cambió nada.");
  });
});
