import { describe, expect, it } from "vitest";

import { type SessionGateVariant, type SessionStatus, sessionGate } from "./session-gate";

const root = { pathname: "/", search: "" };
const room = { pathname: "/groups/1", search: "?tab=films" };

describe("sessionGate", () => {
  it.each<[SessionStatus, SessionGateVariant]>([
    ["loading", "entry"],
    ["loading", "member"],
    ["loading", "player"],
    ["error", "entry"],
    ["error", "member"],
    ["error", "player"],
  ])("shows %s for the %s gate", (status, variant) => {
    const expected = status === "loading" ? { kind: "loading" } : { kind: "error" };

    expect(sessionGate(status, false, room, variant)).toEqual(expected);
  });

  it("gives a member the app shell on any entry path", () => {
    expect(sessionGate("member", false, root, "entry")).toEqual({ kind: "content" });
    expect(sessionGate("member", false, room, "entry")).toEqual({ kind: "content" });
  });

  it("keeps the landing page for anonymous visitors and guests on root", () => {
    expect(sessionGate("anonymous", false, root, "entry")).toEqual({ kind: "landing" });
    expect(sessionGate("guest", false, root, "entry")).toEqual({ kind: "landing" });
  });

  it("shows signing out on root instead of the landing page", () => {
    expect(sessionGate("anonymous", true, root, "entry")).toEqual({
      kind: "loading",
      label: "Signing out…",
    });
  });

  it("sends a guest to the guest start path from the entry and member gates", () => {
    expect(sessionGate("guest", false, room, "entry")).toEqual({
      kind: "redirect",
      to: "/start",
    });
    expect(sessionGate("guest", false, room, "member")).toEqual({
      kind: "redirect",
      to: "/start",
    });
  });

  it("admits a guest through the player gate", () => {
    expect(sessionGate("guest", false, room, "player")).toEqual({ kind: "content" });
  });

  it("sends an anonymous visitor to auth with the next path from any gate", () => {
    const expected = {
      kind: "redirect",
      to: "/auth?next=%2Fgroups%2F1%3Ftab%3Dfilms",
    };

    expect(sessionGate("anonymous", false, room, "entry")).toEqual(expected);
    expect(sessionGate("anonymous", false, room, "member")).toEqual(expected);
    expect(sessionGate("anonymous", false, room, "player")).toEqual(expected);
  });

  it("drops the next path while signing out", () => {
    expect(sessionGate("anonymous", true, room, "member")).toEqual({
      kind: "redirect",
      to: "/auth",
    });
    expect(sessionGate("anonymous", true, room, "player")).toEqual({
      kind: "redirect",
      to: "/auth",
    });
  });
});
