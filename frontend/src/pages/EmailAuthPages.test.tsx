import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-auth", () => ({
  forgotPassword: vi.fn(),
  resetPassword: vi.fn(),
  verifyEmail: vi.fn(),
}));

vi.mock("../state/Session", () => ({
  clearSessionCache: vi.fn(),
}));

import { resetPassword } from "../lib/api-auth";
import { ApiError } from "../lib/api";
import { clearSessionCache } from "../state/Session";
import { renderWithProviders } from "../test/render";
import { ResetPasswordPage } from "./EmailAuthPages";

const resetPasswordMock = vi.mocked(resetPassword);
const clearSessionCacheMock = vi.mocked(clearSessionCache);

describe("ResetPasswordPage", () => {
  it("clears the session cache and shows a warning when revocation fails", async () => {
    resetPasswordMock.mockRejectedValue(
      new ApiError(
        "The password changed, but other sessions could not be signed out.",
        "session_revocation_failed",
        500,
      ),
    );

    renderWithProviders(<ResetPasswordPage />, {
      route: "/reset-password?token=reset-token",
    });

    await userEvent.type(screen.getByLabelText("New password"), "correct horse");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));

    expect(
      await screen.findByText("Password changed, with a warning"),
    ).toBeInTheDocument();
    expect(clearSessionCacheMock).toHaveBeenCalledOnce();
  });
});
