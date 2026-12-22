import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-auth", () => ({
  forgotPassword: vi.fn(),
  resetPassword: vi.fn(),
  verifyEmail: vi.fn(),
}));

vi.mock("../state/Session", () => ({
  clearSessionCache: vi.fn(),
}));

import { ApiError } from "../lib/api";
import { forgotPassword, resetPassword, verifyEmail } from "../lib/api-auth";
import { clearSessionCache } from "../state/Session";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { ForgotPasswordPage, ResetPasswordPage, VerifyEmailPage } from "./EmailAuthPages";

const resetPasswordMock = vi.mocked(resetPassword);
const forgotPasswordMock = vi.mocked(forgotPassword);
const verifyEmailMock = vi.mocked(verifyEmail);
const clearSessionCacheMock = vi.mocked(clearSessionCache);

describe("email auth pages", () => {
  beforeEach(() => {
    resetPageMetadata();
    resetPasswordMock.mockReset();
    forgotPasswordMock.mockReset();
    verifyEmailMock.mockReset();
    clearSessionCacheMock.mockReset();
  });

  afterEach(() => {
    resetPageMetadata();
  });

  it("marks each email utility page noindex with its own description", () => {
    const pages = [
      { route: "/verify-email", Component: VerifyEmailPage },
      { route: "/forgot-password", Component: ForgotPasswordPage },
      { route: "/reset-password", Component: ResetPasswordPage },
    ];
    const titles = new Set<string>();
    const descriptions = new Set<string>();

    for (const { route, Component } of pages) {
      resetPageMetadata(route);
      const view = renderWithProviders(<Component />, { route });

      expect(document.title).toContain("watchlog");
      expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
      expect(metaContent("name", "description")).toBeTruthy();
      expect(metaContent("name", "robots")).toBe("noindex");
      expect(canonicalHref()).toBeNull();
      expect(metaContent("property", "og:url")).toBeNull();
      titles.add(document.title);
      descriptions.add(metaContent("name", "description") ?? "");
      view.unmount();
    }

    expect(titles.size).toBe(pages.length);
    expect(descriptions.size).toBe(pages.length);
  });

  it("confirms a valid email token", async () => {
    verifyEmailMock.mockResolvedValue();

    renderWithProviders(<VerifyEmailPage />, {
      route: "/verify-email?token=valid-token",
    });

    expect(await screen.findByText("Email confirmed")).toBeInTheDocument();
    expect(verifyEmailMock).toHaveBeenCalledWith("valid-token");
  });

  it("verifies a token only once under StrictMode", async () => {
    verifyEmailMock.mockResolvedValue();

    renderWithProviders(
      <StrictMode>
        <VerifyEmailPage />
      </StrictMode>,
      { route: "/verify-email?token=valid-token" },
    );

    expect(await screen.findByText("Email confirmed")).toBeInTheDocument();
    expect(verifyEmailMock).toHaveBeenCalledOnce();
  });

  it("reports a missing or failed email token", async () => {
    const missing = renderWithProviders(<VerifyEmailPage />, { route: "/verify-email" });
    expect(await screen.findByText("This link didn't work")).toBeInTheDocument();
    missing.unmount();

    verifyEmailMock.mockRejectedValue(new ApiError("expired", "invalid_token", 400));
    renderWithProviders(<VerifyEmailPage />, {
      route: "/verify-email?token=expired-token",
    });
    expect(await screen.findByText("This link didn't work")).toBeInTheDocument();
  });

  it("sends a reset email", async () => {
    forgotPasswordMock.mockResolvedValue();

    renderWithProviders(<ForgotPasswordPage />, { route: "/forgot-password" });
    await userEvent.type(screen.getByLabelText("Email"), "alice@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Send reset link" }));

    expect(await screen.findByText("Check your inbox")).toBeInTheDocument();
    expect(forgotPasswordMock).toHaveBeenCalledWith("alice@example.com");
  });

  it("shows the reset-email API error", async () => {
    forgotPasswordMock.mockRejectedValue(new ApiError("Mail is down.", "mail_failed", 500));

    renderWithProviders(<ForgotPasswordPage />, { route: "/forgot-password" });
    await userEvent.type(screen.getByLabelText("Email"), "alice@example.com");
    await userEvent.click(screen.getByRole("button", { name: "Send reset link" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Mail is down.");
  });

  it("rejects a short or mismatched new password", async () => {
    renderWithProviders(<ResetPasswordPage />, {
      route: "/reset-password?token=reset-token",
    });

    await userEvent.type(screen.getByLabelText("New password"), "short");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "short");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Use at least 8 characters for your password.",
    );

    await userEvent.clear(screen.getByLabelText("New password"));
    await userEvent.type(screen.getByLabelText("New password"), "correct horse");
    await userEvent.clear(screen.getByLabelText("Confirm new password"));
    await userEvent.type(screen.getByLabelText("Confirm new password"), "different");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(screen.getByRole("alert")).toHaveTextContent("The passwords don't match yet.");
  });

  it("clears the session cache after a successful reset", async () => {
    resetPasswordMock.mockResolvedValue();

    renderWithProviders(<ResetPasswordPage />, {
      route: "/reset-password?token=reset-token",
    });
    await userEvent.type(screen.getByLabelText("New password"), "correct horse");
    await userEvent.type(screen.getByLabelText("Confirm new password"), "correct horse");
    await userEvent.click(screen.getByRole("button", { name: "Change password" }));

    expect(await screen.findByText("Password changed")).toBeInTheDocument();
    expect(clearSessionCacheMock).toHaveBeenCalledOnce();
  });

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

    expect(await screen.findByText("Password changed, with a warning")).toBeInTheDocument();
    expect(clearSessionCacheMock).toHaveBeenCalledOnce();
  });
});
