import { describe, expect, it } from "vitest";

import { batchExcluded } from "./batch";

describe("batchExcluded", () => {
  it("keeps genesis and origin events one prompt each", () => {
    for (const type of ["team.created", "organization.created", "team.origin_added", "team.organization_set"]) {
      expect(batchExcluded(type, { replicates: {} })).toBe(true);
    }
  });

  it("batches access events only as replicas (SPEC section 3)", () => {
    for (const type of ["person.added", "key.registered", "key.revoked", "role.granted", "role.revoked"]) {
      expect(batchExcluded(type, {})).toBe(true);
      expect(batchExcluded(type, { replicates: { organization: "org_acme", event: "sha256:00" } })).toBe(false);
    }
    expect(batchExcluded("decision.signed")).toBe(false);
  });
});
