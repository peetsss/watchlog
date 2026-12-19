import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useSession } from "../state/Session";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { RequireMember, RequirePlayer, RouteLoading, SessionLoading } from "./RequireMember";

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
    signInAsGuest: vi.fn(),
    signOut: vi.fn(),
    retry: vi.fn(),
    ...overrides,
  };
}

function LocationProbe() {
  const location = useLocation();
  return <div>{`${location.pathname}${location.search}`}</div>;
}

function renderGuard(initialPath: string) {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route path="/auth" element={<LocationProbe />} />
        <Route
          path="/groups"
          element={
            <RequireMember>
              <div>member content</div>
            </RequireMember>
          }
        />
        <Route
          path="/join/group/:token"
          element={
            <RequireMember>
              <div>group join content</div>
            </RequireMember>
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
        <Route
          path="/lobby/:id"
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

afterEach(() => {
  resetPageMetadata();
});

describe("route guards", () => {
  it("renders member content for a member", () => {
    useSessionMock.mockReturnValue(session());

    renderGuard("/groups");

    expect(screen.getByText("member content")).toBeInTheDocument();
  });

  it("shows the loading screen while the session is pending", () => {
    useSessionMock.mockReturnValue(session({ status: "loading" }));

    renderGuard("/groups");

    expect(screen.getByRole("status")).toHaveTextContent("Finding your seat");
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  });

  it("shows the session error with a retry action", async () => {
    const retry = vi.fn();
    useSessionMock.mockReturnValue(
      session({ status: "error", error: new Error("API is down"), retry }),
    );

    renderGuard("/groups");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(screen.getByText("watchlog is out of reach.")).toBeInTheDocument();
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
    expect(retry).toHaveBeenCalledOnce();
  });

  it("sends an anonymous visitor to auth with the return path", () => {
    useSessionMock.mockReturnValue(session({ status: "anonymous" }));

    renderGuard("/groups?tab=watched");

    expect(screen.getByText("/auth?next=%2Fgroups%3Ftab%3Dwatched")).toBeInTheDocument();
  });

  it("allows a guest into a lobby", () => {
    useSessionMock.mockReturnValue(session({ status: "guest" }));

    renderGuard("/lobby");

    expect(screen.getByText("player content")).toBeInTheDocument();
  });

  it("sends an anonymous player to auth with the lobby path", () => {
    useSessionMock.mockReturnValue(session({ status: "anonymous" }));

    renderGuard("/lobby?film=7");

    expect(screen.getByText("/auth?next=%2Flobby%3Ffilm%3D7")).toBeInTheDocument();
  });

  it.each([
    {
      path: "/lobby/room-1",
      title: "Room closed · watchlog",
      description: /movie-night room/i,
    },
    {
      path: "/join/group/opaque-token",
      title: "Join a group · watchlog",
      description: /watchlog group/i,
    },
  ])("sets noindex fallback metadata for the $path gate in pending and error states", (route) => {
    for (const status of ["loading", "error"] as const) {
      resetPageMetadata(route.path);
      useSessionMock.mockReturnValue(
        session({
          status,
          error: status === "error" ? new Error("API is down") : null,
        }),
      );

      const view = renderGuard(route.path);

      expect(document.title).toBe(route.title);
      expect(metaContent("name", "description")).toMatch(route.description);
      expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
      expect(metaContent("name", "robots")).toBe("noindex");
      expect(canonicalHref()).toBeNull();
      expect(metaContent("property", "og:url")).toBeNull();
      view.unmount();
    }
  });

  it.each([
    {
      path: "/account",
      title: "Account · watchlog",
      description: /manage your watchlog account/i,
    },
    {
      path: "/lobby/room-1",
      title: "Room closed · watchlog",
      description: /movie-night room/i,
    },
    {
      path: "/join/group/token",
      title: "Join a group · watchlog",
      description: /watchlog group/i,
    },
  ])("sets noindex route metadata for the $path route-loading fallback", (route) => {
    resetPageMetadata(route.path);

    render(
      <MemoryRouter initialEntries={[route.path]}>
        <RouteLoading label="Loading…" />
      </MemoryRouter>,
    );

    expect(screen.getByRole("status")).toHaveTextContent("Loading…");
    expect(document.title).toBe(route.title);
    expect(metaContent("name", "description")).toMatch(route.description);
    expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(metaContent("name", "robots")).toBe("noindex");
    expect(canonicalHref()).toBeNull();
    expect(metaContent("property", "og:url")).toBeNull();
  });

  it("sets static route metadata for the Suspense loading fallback", () => {
    resetPageMetadata("/about");

    render(
      <MemoryRouter initialEntries={["/about"]}>
        <SessionLoading label="Loading…" />
      </MemoryRouter>,
    );

    expect(screen.getByRole("status")).toHaveTextContent("Loading…");
    expect(document.title).toBe("About & credits · watchlog");
    expect(metaContent("name", "description")).toBeTruthy();
    expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(metaContent("name", "robots")).toBeNull();
    expect(canonicalHref()).toBe("https://watchlog.org/about");
  });
});
