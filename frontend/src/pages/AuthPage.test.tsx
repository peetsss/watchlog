import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

vi.mock("../state/Session", () => ({
  useSession: vi.fn(),
}));

vi.mock("../state/Toast", () => ({
  useToast: () => ({ showToast: vi.fn() }),
}));

vi.mock("../lib/stills", () => ({
  stills: {
    pastLives: {
      id: "past-lives",
      title: "Past Lives",
      poster: "https://image.tmdb.org/t/p/original/past-lives-poster.jpg",
      backdrop: "https://image.tmdb.org/t/p/original/past-lives-backdrop.jpg",
    },
  },
}));

import { ApiError } from "../lib/api";
import { useSession } from "../state/Session";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { AuthPage } from "./AuthPage";

const useSessionMock = vi.mocked(useSession);

function session(overrides: Partial<ReturnType<typeof useSession>> = {}) {
  return {
    status: "anonymous" as const,
    viewer: null,
    stats: null,
    email: null,
    emailVerified: false,
    person: null,
    error: null,
    signingOut: false,
    signIn: vi.fn(),
    register: vi.fn(),
    signInAsGuest: vi.fn(),
    signOut: vi.fn(),
    retry: vi.fn(),
    ...overrides,
  };
}

function renderAuth(route = "/auth") {
  return renderWithProviders(
    <Routes>
      <Route path="/auth" element={<AuthPage />} />
      <Route path="/groups" element={<div>groups page</div>} />
    </Routes>,
    { route },
  );
}

describe("AuthPage", () => {
  it("sets indexable sign-in metadata", () => {
    resetPageMetadata("/auth");
    useSessionMock.mockReturnValue(session());

    renderAuth();

    expect(document.title).toBe("Sign in · watchlog");
    expect(metaContent("name", "description")).toBeTruthy();
    expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(metaContent("name", "robots")).toBeNull();
    expect(canonicalHref()).toBe("https://watchlog.org/auth");
    resetPageMetadata();
  });

  it("bounds the auth still images to responsive TMDB sizes", () => {
    useSessionMock.mockReturnValue(session());

    const { container } = renderAuth();

    const backdrop = container.querySelector(".auth-visual-image");
    const poster = container.querySelector(".auth-visual-poster img");
    expect(backdrop).toHaveAttribute(
      "src",
      "https://image.tmdb.org/t/p/w1280/past-lives-backdrop.jpg",
    );
    expect(poster).toHaveAttribute("src", "https://image.tmdb.org/t/p/w342/past-lives-poster.jpg");
    expect(backdrop?.getAttribute("src")).not.toContain("/original/");
    expect(poster?.getAttribute("src")).not.toContain("/original/");
    const stills = container.querySelectorAll(".auth-visual img");
    expect(stills).toHaveLength(2);
    for (const still of stills) {
      expect(still).toHaveAttribute("loading", "lazy");
      expect(still).toHaveAttribute("fetchpriority", "low");
    }
  });

  it("shows the signing-out state while logout is pending", () => {
    useSessionMock.mockReturnValue(session({ signingOut: true }));

    renderAuth();

    expect(screen.getByRole("status")).toHaveTextContent("Signing out");
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("renders the public shell with a skip link, main target and footer", async () => {
    useSessionMock.mockReturnValue(session());
    const user = userEvent.setup();

    renderAuth();

    await user.tab();
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveFocus();
    expect(document.querySelector("main#main-content")).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveAttribute("tabindex", "-1");
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
    expect(screen.getByLabelText("Username or email")).toHaveAttribute("autocomplete", "username");
  });

  it("moves the identifier between username and email when switching modes", async () => {
    useSessionMock.mockReturnValue(session());
    renderAuth();

    await userEvent.type(screen.getByLabelText("Username or email"), "alice@example.com");
    await userEvent.click(screen.getByRole("tab", { name: "Create account" }));

    expect(screen.getByLabelText("Email")).toHaveValue("alice@example.com");
    expect(screen.getByLabelText("Username")).toHaveValue("");

    await userEvent.click(screen.getByRole("tab", { name: "Sign in" }));

    expect(screen.getByLabelText("Username or email")).toHaveValue("alice@example.com");
  });

  it("navigates to the requested page after signing in", async () => {
    const signIn = vi.fn().mockResolvedValue(undefined);
    useSessionMock.mockReturnValue(session({ signIn }));
    renderAuth("/auth?next=/groups");

    await userEvent.type(screen.getByLabelText("Username or email"), "alice");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse");
    await userEvent.click(screen.getByRole("button", { name: /^Sign in/ }));

    expect(await screen.findByText("groups page")).toBeInTheDocument();
    expect(signIn).toHaveBeenCalledWith("alice", "correct horse");
  });

  it("sends a member away from the auth page", async () => {
    useSessionMock.mockReturnValue(session({ status: "member" }));
    renderAuth("/auth?next=/groups");

    expect(await screen.findByText("groups page")).toBeInTheDocument();
  });

  it("guards against a double submit while signing in", async () => {
    let resolveSignIn: () => void = () => {};
    const signIn = vi.fn(
      () =>
        new Promise<void>((resolve) => {
          resolveSignIn = resolve;
        }),
    );
    useSessionMock.mockReturnValue(session({ signIn }));
    renderAuth();

    await userEvent.type(screen.getByLabelText("Username or email"), "alice");
    await userEvent.type(screen.getByLabelText("Password"), "correct horse");
    await userEvent.click(screen.getByRole("button", { name: /^Sign in/ }));

    expect(screen.getByRole("button", { name: /Signing in/ })).toBeDisabled();
    expect(signIn).toHaveBeenCalledOnce();

    resolveSignIn();
  });

  it("maps an invalid credentials error", async () => {
    const signIn = vi.fn().mockRejectedValue(new ApiError("nope", "invalid_credentials", 401));
    useSessionMock.mockReturnValue(session({ signIn }));
    renderAuth();

    await userEvent.type(screen.getByLabelText("Username or email"), "alice");
    await userEvent.type(screen.getByLabelText("Password"), "wrong password");
    await userEvent.click(screen.getByRole("button", { name: /^Sign in/ }));

    expect(await screen.findByText("That login and password don't match.")).toBeInTheDocument();
  });
});
