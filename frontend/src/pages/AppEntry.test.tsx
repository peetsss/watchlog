import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactElement, ReactNode } from "react";
import { Link, Route, Routes, useLocation } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { usePageMetadata } from "../lib/usePageMetadata";
import { useSession } from "../state/Session";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { AppEntry } from "./AppEntry";

vi.mock("../state/Session", () => ({
  useSession: vi.fn(),
}));

const shellState = vi.hoisted(() => ({ mounts: 0 }));

vi.mock("../components/AppShell", async () => {
  const { useEffect } = await import("react");
  const { Link } = await import("react-router-dom");
  return {
    AppShell: ({ children }: { children: ReactNode }) => {
      useEffect(() => {
        shellState.mounts += 1;
      }, []);
      return (
        <div data-testid="app-shell">
          <nav>
            <Link to="/groups">Groups nav</Link>
          </nav>
          {children}
        </div>
      );
    },
  };
});

const useSessionMock = vi.mocked(useSession);

beforeEach(() => {
  shellState.mounts = 0;
});

afterEach(() => {
  vi.restoreAllMocks();
  resetPageMetadata();
});

function session(overrides: Partial<ReturnType<typeof useSession>> = {}) {
  return {
    status: "anonymous" as const,
    viewer: null,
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

function AccountMetadataPage() {
  usePageMetadata({
    title: "Account",
    description: "Loaded account page metadata.",
    noindex: true,
  });
  return <div>account page</div>;
}

function ListMetadataPage() {
  usePageMetadata({
    title: "My list",
    description: "Your private watchlog list of movies to watch, seen and scored.",
    noindex: true,
  });
  return <div>list page</div>;
}

function entryRoutes() {
  return (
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
        <Route path="/groups/:id" element={<div>group page</div>} />
        <Route path="/search" element={<div>search page</div>} />
        <Route path="/list" element={<ListMetadataPage />} />
        <Route path="/account" element={<AccountMetadataPage />} />
        <Route path="/broken" element={<BrokenRoute />} />
      </Route>
      <Route path="/auth" element={<LocationProbe />} />
    </Routes>
  );
}

function renderEntry(route = "/") {
  return renderWithProviders(entryRoutes(), { route });
}

function BrokenRoute(): ReactElement {
  throw new Error("Route exploded");
}

async function expectLanding() {
  expect(
    await screen.findByRole("heading", { level: 1, name: "The lobby is open." }),
  ).toBeInTheDocument();
}

describe("AppEntry", () => {
  it("shows the landing page to visitors at the root", async () => {
    useSessionMock.mockReturnValue(session());

    renderEntry();

    await expectLanding();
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

  it("keeps the app shell and its navigation usable when a route fails", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    useSessionMock.mockReturnValue(session({ status: "member" }));

    renderEntry("/broken");

    expect(
      within(await screen.findByTestId("app-shell")).getByText("This page didn't load."),
    ).toBeInTheDocument();

    await userEvent.click(screen.getByRole("link", { name: "Groups nav" }));

    expect(await screen.findByText("groups page")).toBeInTheDocument();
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

  it("sends anonymous visitors from My list to auth with the return path", async () => {
    useSessionMock.mockReturnValue(session());

    renderEntry("/list");

    expect(await screen.findByText("/auth?next=%2Flist")).toBeInTheDocument();
  });

  it.each([
    {
      path: "/account",
      title: "Account · watchlog",
      indexable: false,
    },
    {
      path: "/list",
      title: "My list · watchlog",
      indexable: false,
    },
    {
      path: "/groups",
      title: "Groups · watchlog",
      indexable: true,
    },
    {
      path: "/groups/friday-film-club",
      title: "Group · watchlog",
      indexable: true,
    },
    {
      path: "/search",
      title: "Search · watchlog",
      indexable: true,
    },
  ])("sets route fallback metadata for the %s gate in pending and error states", (route) => {
    for (const status of ["loading", "error"] as const) {
      resetPageMetadata(route.path);
      useSessionMock.mockReturnValue(
        session({
          status,
          error: status === "error" ? new Error("API is down") : null,
        }),
      );

      const view = renderEntry(route.path);

      expect(document.title).toBe(route.title);
      expect(metaContent("name", "description")).toBeTruthy();
      expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
      if (route.indexable) {
        expect(metaContent("name", "robots")).toBeNull();
        expect(canonicalHref()).toBe(`https://watchlog.org${route.path}`);
      } else {
        expect(metaContent("name", "robots")).toBe("noindex");
        expect(canonicalHref()).toBeNull();
        expect(metaContent("property", "og:url")).toBeNull();
      }
      view.unmount();
    }
  });

  it("replaces the loading fallback metadata after the member page loads", () => {
    resetPageMetadata("/account");
    useSessionMock.mockReturnValue(session({ status: "loading" }));
    const view = renderEntry("/account");

    expect(document.title).toBe("Account · watchlog");
    expect(metaContent("name", "description")).not.toBe("Loaded account page metadata.");

    useSessionMock.mockReturnValue(session({ status: "member" }));
    view.rerender(entryRoutes());

    expect(screen.getByText("account page")).toBeInTheDocument();
    expect(document.title).toBe("Account · watchlog");
    expect(metaContent("name", "description")).toBe("Loaded account page metadata.");
    expect(metaContent("name", "robots")).toBe("noindex");
    expect(canonicalHref()).toBeNull();
  });
});
