import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { Link, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useSession } from "../state/Session";
import { renderWithProviders } from "../test/render";
import { AppEntry } from "./AppEntry";

vi.mock("../state/Session", () => ({
  useSession: vi.fn(),
}));

const shellState = vi.hoisted(() => ({ mounts: 0 }));

vi.mock("../components/AppShell", async () => {
  const { useEffect } = await import("react");
  return {
    AppShell: ({ children }: { children: ReactNode }) => {
      useEffect(() => {
        shellState.mounts += 1;
      }, []);
      return <div data-testid="app-shell">{children}</div>;
    },
  };
});

const useSessionMock = vi.mocked(useSession);

beforeEach(() => {
  shellState.mounts = 0;
});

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

function LocationProbe() {
  const location = useLocation();
  return <div>{`${location.pathname}${location.search}`}</div>;
}

function renderEntry(route = "/") {
  return renderWithProviders(
    <Routes>
      <Route element={<AppEntry />}>
        <Route
          path="/"
          element={
            <>
              <div>home page</div>
              <Link to="/groups">Go to groups</Link>
            </>
          }
        />
        <Route
          path="/groups"
          element={
            <>
              <div>groups page</div>
              <Link to="/">Go home</Link>
            </>
          }
        />
      </Route>
      <Route path="/start" element={<div>guest start</div>} />
      <Route path="/auth" element={<LocationProbe />} />
    </Routes>,
    { route },
  );
}

function expectLanding() {
  expect(screen.getByRole("heading", { level: 1, name: "The lobby is open." })).toBeInTheDocument();
}

describe("AppEntry", () => {
  it("shows the landing page to visitors at the root", () => {
    useSessionMock.mockReturnValue(session());

    renderEntry();

    expectLanding();
    expect(screen.queryByTestId("app-shell")).not.toBeInTheDocument();
  });

  it("shows the landing page to guests at the root", () => {
    useSessionMock.mockReturnValue(session({ status: "guest" }));

    renderEntry();

    expectLanding();
    expect(screen.queryByTestId("app-shell")).not.toBeInTheDocument();
  });

  it("shows the home page inside the app shell to members", async () => {
    useSessionMock.mockReturnValue(session({ status: "member" }));

    renderEntry();

    expect(
      within(await screen.findByTestId("app-shell")).getByText("home page"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "The lobby is open." })).not.toBeInTheDocument();
  });

  it("keeps the shell mounted across member routes", async () => {
    useSessionMock.mockReturnValue(session({ status: "member" }));
    const user = userEvent.setup();

    renderEntry();

    expect(await screen.findByText("home page")).toBeInTheDocument();
    expect(shellState.mounts).toBe(1);

    await user.click(screen.getByRole("link", { name: "Go to groups" }));
    expect(screen.getByText("groups page")).toBeInTheDocument();
    expect(shellState.mounts).toBe(1);

    await user.click(screen.getByRole("link", { name: "Go home" }));
    expect(screen.getByText("home page")).toBeInTheDocument();
    expect(shellState.mounts).toBe(1);
  });

  it("gates the root while sign-out is in flight", () => {
    useSessionMock.mockReturnValue(session({ status: "anonymous", signingOut: true }));

    renderEntry();

    expect(screen.getByRole("status")).toHaveTextContent("Signing out");
    expect(screen.queryByRole("heading", { name: "The lobby is open." })).not.toBeInTheDocument();
  });

  it("keeps the session loading state at the root", () => {
    useSessionMock.mockReturnValue(session({ status: "loading" }));

    renderEntry();

    expect(screen.getByRole("status")).toHaveTextContent("Finding your seat");
  });

  it("shows the session error at the root", () => {
    useSessionMock.mockReturnValue(session({ status: "error", error: new Error("API is down") }));

    renderEntry();

    expect(screen.getByText("watchlog is out of reach.")).toBeInTheDocument();
  });

  it("preserves the query string in the return path", () => {
    useSessionMock.mockReturnValue(session());

    renderEntry("/groups?tab=watched");

    expect(screen.getByText("/auth?next=%2Fgroups%3Ftab%3Dwatched")).toBeInTheDocument();
  });

  it("drops the return path for a sign-out on a protected page", () => {
    useSessionMock.mockReturnValue(session({ signingOut: true }));

    renderEntry("/groups?tab=watched");

    expect(screen.getByText("/auth")).toBeInTheDocument();
  });

  it("sends guests from member pages to the guest start page", () => {
    useSessionMock.mockReturnValue(session({ status: "guest" }));

    renderEntry("/groups");

    expect(screen.getByText("guest start")).toBeInTheDocument();
  });
});
