import { describe, expect, it } from "vitest";

import { readNext } from "./redirect";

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
