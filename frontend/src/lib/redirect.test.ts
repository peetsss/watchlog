import { describe, expect, it } from "vitest";

import { authPath, readNext } from "./redirect";

describe("readNext", () => {
  it.each([
    "/",
    "/groups",
    "/search?q=inception",
    "/groups/abc?tab=watched",
  ])("keeps a local path: %s", (value) => {
    expect(readNext(value)).toBe(value);
  });

  it.each([
    null,
    "",
    "https://evil.example/groups",
    "//evil.example/groups",
    "/\\evil.example/groups",
    "/auth",
    "/auth?next=/groups",
    "/auth/",
    "/login",
    "/login?next=/groups",
  ])("falls back to home for unsafe or auth paths: %s", (value) => {
    expect(readNext(value)).toBe("/");
  });
});

describe("authPath", () => {
  it("preserves the pathname and search as the return path", () => {
    expect(authPath("/groups", "?tab=watched")).toBe(
      "/auth?next=%2Fgroups%3Ftab%3Dwatched",
    );
  });

  it("drops the return path during an explicit sign-out", () => {
    expect(authPath("/groups", "?tab=watched", true)).toBe("/auth");
  });
});
