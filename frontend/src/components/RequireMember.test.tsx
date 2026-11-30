import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { useSession } from "../state/Session";
import { RequireMember, RequirePlayer } from "./RequireMember";

vi.mock("../state/Session", () => ({
  useSession: vi.fn(),
}));

const useSessionMock = vi.mocked(useSession);

function session(overrides: Partial<ReturnType<typeof useSession>> = {}) {
  return {
    status: "member" as const,
    viewer: null,
    stats: null,
    email: null,
    emailVerified: false,
    person: null,
    error: null,
    signingOut: false,
    signIn: vi.fn(),
    register: vi.fn(),
    signOut: vi.fn(),
    retry: vi.fn(),
    ...overrides,
  };
}

function LocationProbe() {
  const location = useLocation();
  return <div>{`${location.pathname}${location.search}`}</div>;
}

function renderGuard(guard: "member" | "player", initialPath: string) {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route path="/auth" element={<LocationProbe />} />
        <Route path="/start" element={<div>guest start</div>} />
        <Route
          path="/"
          element={
            guard === "member" ? (
              <RequireMember>
                <div>member content</div>
              </RequireMember>
            ) : (
              <RequirePlayer>
                <div>player content</div>
              </RequirePlayer>
            )
          }
        />
        <Route
          path="/groups"
          element={
            guard === "member" ? (
              <RequireMember>
                <div>member content</div>
              </RequireMember>
            ) : (
              <RequirePlayer>
                <div>player content</div>
              </RequirePlayer>
            )
          }
        />
        <Route
          path="/lobby"
          element={
            <RequirePlayer>
              <div>player content</div>
            </RequirePlayer>
          }
        />
      </Routes>
    </MemoryRouter>,
  );
}

describe("route guards", () => {
  it("renders member content for a member", () => {
    useSessionMock.mockReturnValue(session());

    renderGuard("member", "/groups");

    expect(screen.getByText("member content")).toBeInTheDocument();
  });

  it("shows the loading screen while the session is pending", () => {
    useSessionMock.mockReturnValue(session({ status: "loading" }));

    renderGuard("member", "/groups");

    expect(screen.getByRole("status")).toHaveTextContent("Finding your seat");
  });

  it("shows the session error with a retry action", async () => {
    const retry = vi.fn();
    useSessionMock.mockReturnValue(
      session({ status: "error", error: new Error("API is down"), retry }),
    );

    renderGuard("member", "/groups");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(screen.getByText("watchlog is out of reach.")).toBeInTheDocument();
    expect(retry).toHaveBeenCalledOnce();
  });

  it("sends a guest to the guest start page", () => {
    useSessionMock.mockReturnValue(session({ status: "guest" }));

    renderGuard("member", "/groups");

    expect(screen.getByText("guest start")).toBeInTheDocument();
  });

  it("sends an anonymous visitor to auth with the return path", () => {
    useSessionMock.mockReturnValue(session({ status: "anonymous" }));

    renderGuard("member", "/groups?tab=watched");

    expect(screen.getByText("/auth?next=%2Fgroups%3Ftab%3Dwatched")).toBeInTheDocument();
  });

  it("does not add a return path for the home page", () => {
    useSessionMock.mockReturnValue(session({ status: "anonymous" }));

    renderGuard("member", "/");

    expect(screen.getByText("/auth")).toBeInTheDocument();
  });

  it("drops the return path during an explicit sign-out", () => {
    useSessionMock.mockReturnValue(session({ status: "anonymous", signingOut: true }));

    renderGuard("member", "/groups?tab=watched");

    expect(screen.getByText("/auth")).toBeInTheDocument();
  });

  it("allows a guest into a lobby", () => {
    useSessionMock.mockReturnValue(session({ status: "guest" }));

    renderGuard("player", "/lobby");

    expect(screen.getByText("player content")).toBeInTheDocument();
  });

  it("sends an anonymous player to auth with the lobby path", () => {
    useSessionMock.mockReturnValue(session({ status: "anonymous" }));

    renderGuard("player", "/lobby?film=7");

    expect(screen.getByText("/auth?next=%2Flobby%3Ffilm%3D7")).toBeInTheDocument();
  });

  it("drops the return path for a player during an explicit sign-out", () => {
    useSessionMock.mockReturnValue(session({ status: "anonymous", signingOut: true }));

    renderGuard("player", "/lobby?film=7");

    expect(screen.getByText("/auth")).toBeInTheDocument();
  });
});
