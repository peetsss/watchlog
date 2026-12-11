import { describe, expect, it } from "vitest";

import { parseInvite } from "./invites";

describe("parseInvite", () => {
  it("accepts a bare lobby UUID", () => {
    expect(parseInvite("00000000-0000-4000-8000-000000000001")).toEqual({
      kind: "lobby",
      id: "00000000-0000-4000-8000-000000000001",
    });
  });

  it("accepts a bare uppercase lobby UUID with whitespace", () => {
    expect(parseInvite("  00000000-0000-4000-8000-00000000000A  ")).toEqual({
      kind: "lobby",
      id: "00000000-0000-4000-8000-00000000000A",
    });
  });

  it.each([
    "/join/00000000-0000-4000-8000-000000000001",
    "/lobby/00000000-0000-4000-8000-000000000001",
    "https://watchlog.example/join/00000000-0000-4000-8000-000000000001",
    "/join/00000000-0000-4000-8000-000000000001?from=email#top",
  ])("accepts a lobby path: %s", (value) => {
    expect(parseInvite(value)).toEqual({
      kind: "lobby",
      id: "00000000-0000-4000-8000-000000000001",
    });
  });

  it.each([
    "/join/group/opaque-token",
    "/join/group/opaque-token?from=email",
    "https://watchlog.example/join/group/opaque-token#top",
  ])("accepts a group token path: %s", (value) => {
    expect(parseInvite(value)).toEqual({ kind: "group", token: "opaque-token" });
  });

  it("keeps a UUID-shaped group token as a group invite", () => {
    expect(parseInvite("/join/group/00000000-0000-4000-8000-000000000001")).toEqual({
      kind: "group",
      token: "00000000-0000-4000-8000-000000000001",
    });
  });

  it.each([
    "",
    "   ",
    "not an invite",
    "/groups",
    "/join/",
    "/join/group/",
    "/join/not-a-uuid",
    "[",
  ])("rejects invalid input: %s", (value) => {
    expect(parseInvite(value)).toBeNull();
  });

  it("extracts only the local path from a cross-host http link", () => {
    expect(parseInvite("https://evil.example/join/00000000-0000-4000-8000-000000000001")).toEqual({
      kind: "lobby",
      id: "00000000-0000-4000-8000-000000000001",
    });
  });

  it("extracts only the local path from a protocol-relative link", () => {
    expect(parseInvite("//evil.example/join/00000000-0000-4000-8000-000000000001")).toEqual({
      kind: "lobby",
      id: "00000000-0000-4000-8000-000000000001",
    });
  });
});
