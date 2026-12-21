import { describe, expect, it } from "vitest";

import pkg from "../package.json";
import { version } from "./version";

describe("version", () => {
  it("is the package version", () => {
    expect(version).toBe(pkg.version);
  });

  it("is a semantic version", () => {
    expect(version).toMatch(/^\d+\.\d+\.\d+$/);
  });
});
