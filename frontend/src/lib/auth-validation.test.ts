import { describe, expect, it } from "vitest";

import { type AuthFormValues, validateAuth } from "./auth-validation";

const base: AuthFormValues = {
  mode: "register",
  username: "alice",
  email: "alice@example.com",
  password: "correct horse",
  confirm: "correct horse",
};

describe("validateAuth", () => {
  it.each([
    [
      { ...base, mode: "signin" as const, username: "", password: "secret" },
      "Add your username or email.",
    ],
    [{ ...base, mode: "signin" as const, password: "" }, "Add your password."],
    [{ ...base, username: "" }, "Add your username."],
    [{ ...base, username: "al" }, "Use at least 3 characters for your username."],
    [
      { ...base, username: "alice smith" },
      "Usernames can use letters, numbers, dots, dashes and underscores.",
    ],
    [{ ...base, email: "" }, "Add a valid email address."],
    [{ ...base, email: "alice@example" }, "Add a valid email address."],
    [
      { ...base, password: "short", confirm: "short" },
      "Use at least 8 characters for your password.",
    ],
    [
      { ...base, username: "alice123", password: "ALICE123", confirm: "ALICE123" },
      "Your password can't match your username.",
    ],
    [
      { ...base, password: "12345678", confirm: "12345678" },
      "Your password can't be only numbers.",
    ],
    [{ ...base, confirm: "different" }, "The passwords don't match yet."],
  ] as const)("rejects invalid values", (values, message) => {
    expect(validateAuth(values)).toBe(message);
  });

  it("accepts a valid sign-in", () => {
    expect(
      validateAuth({
        mode: "signin",
        username: "alice@example.com",
        email: "",
        password: "secret",
        confirm: "",
      }),
    ).toBeNull();
  });

  it("accepts a valid registration", () => {
    expect(validateAuth(base)).toBeNull();
  });
});
