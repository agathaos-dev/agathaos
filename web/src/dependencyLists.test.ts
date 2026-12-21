import { describe, expect, it } from "vitest";

import type { InboxItem } from "./api";
import { LIST_MAX, listData, listedCount, listedText } from "./dependencyLists";

const id = (n: number) => `sha256:${n.toString(16).padStart(64, "0")}`;

describe("lists of dependency proposals", () => {
  it("chunks sorted ids into lists of at most LIST_MAX, one id alone in `proposal`", () => {
    const ids = Array.from({ length: 2 * LIST_MAX + 1 }, (_, n) => id(n)).reverse();
    const data = listData(ids);
    expect(data.map((d) => (Array.isArray(d.proposals) ? d.proposals.length : d.proposal))).toEqual([
      LIST_MAX,
      LIST_MAX,
      id(2 * LIST_MAX),
    ]);
    expect(data[0]!.proposals).toEqual([...ids].sort().slice(0, LIST_MAX));
    expect(listData([id(3), id(1)])).toEqual([{ proposals: [id(1), id(3)] }]);
    expect(listData([])).toEqual([]);
  });

  it("counts what a planned list names and says each dependency by its tasks", () => {
    expect(listedCount({ proposals: [id(1), id(2)] })).toBe(2);
    expect(listedCount({ proposal: id(1) })).toBe(1);
    const item = {
      task_titles: { [id(5)]: "Schema" },
    } as unknown as InboxItem;
    expect(listedText(item, { from: id(6), to: id(5) })).toBe("00000000 → Schema");
  });
});
