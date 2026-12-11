import { describe, expect, it } from "vitest";

import { ApiError } from "./api";
import { authMessage } from "./auth-messages";

describe("authMessage", () => {
  it.each([
    ["invalid_credentials", "That login and password don't match."],
    ["username_taken", "That username is taken. Try another."],
    ["username_not_allowed", "That username isn't allowed. Pick another one."],
    ["email_taken", "That email is already in use."],
    ["email_unverified", "Verify your email before creating a group."],
    ["invalid_request", "Check the details and try again."],
    ["csrf_failed", "Your session expired. Try again."],
    ["rate_limited", "Slow down."],
  ])("maps %s", (code, expected) => {
    const message = code === "rate_limited" ? "Slow down." : "Server message";
    expect(authMessage(new ApiError(message, code, 400))).toBe(expected);
  });

  it("falls back for a non-API error", () => {
    expect(authMessage(new Error("boom"))).toBe("Something went wrong. Try again.");
  });
});
