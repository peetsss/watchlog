import { describe, expect, it } from "vitest";

import { resolveTargetGroupId } from "./group-selection";

const groupIds = ["first", "second"];

describe("resolveTargetGroupId", () => {
  it("prefers a valid manual selection", () => {
    expect(
      resolveTargetGroupId({
        manualGroupId: "second",
        requestedGroupId: "first",
        groupIds,
      }),
    ).toBe("second");
  });

  it("uses the requested group when the manual selection is empty or invalid", () => {
    expect(
      resolveTargetGroupId({
        manualGroupId: "missing",
        requestedGroupId: "second",
        groupIds,
      }),
    ).toBe("second");
  });

  it("falls back to the first group", () => {
    expect(
      resolveTargetGroupId({
        manualGroupId: "",
        requestedGroupId: "missing",
        groupIds,
      }),
    ).toBe("first");
  });

  it("returns an empty string without groups", () => {
    expect(
      resolveTargetGroupId({
        manualGroupId: "second",
        requestedGroupId: "first",
        groupIds: [],
      }),
    ).toBe("");
  });
});
