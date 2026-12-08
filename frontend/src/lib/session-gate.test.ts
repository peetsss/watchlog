import { describe, expect, it } from "vitest";

import { sessionGate } from "./session-gate";

const room = { pathname: "/groups/1", search: "?tab=films" };

describe("sessionGate", () => {
  it("shows loading and error for every variant", () => {
    expect(sessionGate("loading", false, room, "entry")).toEqual({ kind: "loading" });
    expect(sessionGate("error", false, room, "member")).toEqual({ kind: "error" });
  });

  it("gives a member the app shell on the entry path", () => {
    expect(sessionGate("member", false, { pathname: "/", search: "" }, "entry")).toEqual({
      kind: "content",
    });
  });

  it("keeps the landing page for an anonymous visitor on root", () => {
    expect(sessionGate("anonymous", false, { pathname: "/", search: "" }, "entry")).toEqual({
      kind: "landing",
    });
  });

  it("shows signing out on root instead of the landing page", () => {
    expect(sessionGate("anonymous", true, { pathname: "/", search: "" }, "entry")).toEqual({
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

  it("sends an anonymous visitor to auth with the next path", () => {
    expect(sessionGate("anonymous", false, room, "member")).toEqual({
      kind: "redirect",
      to: "/auth?next=%2Fgroups%2F1%3Ftab%3Dfilms",
    });
  });

  it("drops the next path while signing out", () => {
    expect(sessionGate("anonymous", true, room, "member")).toEqual({
      kind: "redirect",
      to: "/auth",
    });
  });
});
