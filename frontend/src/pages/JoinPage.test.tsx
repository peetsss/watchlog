import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-lobby", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api-lobby")>();
  return {
    ...actual,
    useLobbyPreview: vi.fn(),
    joinLobby: vi.fn(),
  };
});

vi.mock("../state/Session", () => ({
  SESSION_QUERY_KEY: ["session", "me"],
  useSession: vi.fn(),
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
import { joinLobby, useLobbyPreview } from "../lib/api-lobby";
import { useSession } from "../state/Session";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { JoinPage } from "./JoinPage";

const useLobbyPreviewMock = vi.mocked(useLobbyPreview);
const joinLobbyMock = vi.mocked(joinLobby);
const signInAsGuestMock = vi.fn();
const useSessionMock = vi.mocked(useSession);

function preview(overrides: Record<string, unknown> = {}) {
  return {
    uuid: "lobby-1",
    type: "open",
    status: "ready",
    groupId: null,
    groupName: null,
    hostUsername: "alice",
    playerCount: 2,
    canJoin: true,
    isParticipant: false,
    isGroupMember: false,
    ...overrides,
  };
}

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
    signInAsGuest: signInAsGuestMock,
    signOut: vi.fn(),
    retry: vi.fn(),
    ...overrides,
  };
}

function renderJoin() {
  return renderWithProviders(
    <Routes>
      <Route path="/join/:lobbyId" element={<JoinPage />} />
      <Route path="/lobby/:id" element={<div>lobby room</div>} />
      <Route path="/" element={<div>home page</div>} />
    </Routes>,
    { route: "/join/lobby-1" },
  );
}

function respondWithPreview(value: ReturnType<typeof preview>) {
  useLobbyPreviewMock.mockReturnValue({
    data: value,
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  } as never);
}

function respondWithError(error: ApiError) {
  useLobbyPreviewMock.mockReturnValue({
    data: null,
    isPending: false,
    isError: true,
    error,
    refetch: vi.fn(),
  } as never);
}

describe("JoinPage", () => {
  beforeEach(() => {
    resetPageMetadata("/join/lobby-1");
    useLobbyPreviewMock.mockReset();
    joinLobbyMock.mockReset();
    signInAsGuestMock.mockReset();
    useSessionMock.mockReturnValue(session());
  });

  it("shows the private-room message for a 403", async () => {
    respondWithError(new ApiError("private", "forbidden", 403));

    renderJoin();

    expect(await screen.findByText("This room is private.")).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
  });

  it("shows the expired message for a 404", async () => {
    respondWithError(new ApiError("missing", "not_found", 404));

    renderJoin();

    expect(await screen.findByText("This invite has expired.")).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
  });

  it("shows the expired message for a 422", async () => {
    respondWithError(new ApiError("invalid", "unprocessable", 422));

    renderJoin();

    expect(await screen.findByText("This invite has expired.")).toBeInTheDocument();
  });

  it("bounds the invite still images to responsive TMDB sizes", () => {
    respondWithPreview(preview());

    const { container } = renderJoin();

    const backdrop = container.querySelector(".join-visual-image");
    const poster = container.querySelector(".join-visual-poster img");
    expect(backdrop).toHaveAttribute(
      "src",
      "https://image.tmdb.org/t/p/w1280/past-lives-backdrop.jpg",
    );
    expect(poster).toHaveAttribute("src", "https://image.tmdb.org/t/p/w342/past-lives-poster.jpg");
    expect(backdrop?.getAttribute("src")).not.toContain("/original/");
    expect(poster?.getAttribute("src")).not.toContain("/original/");
    expect(backdrop).toHaveAttribute("loading", "lazy");
    expect(backdrop).toHaveAttribute("fetchpriority", "low");
    expect(poster).toHaveAttribute("loading", "lazy");
    expect(poster).toHaveAttribute("fetchpriority", "low");
  });

  it("gives the pending invite the public shell", () => {
    useLobbyPreviewMock.mockReturnValue({
      data: null,
      isPending: true,
      isError: false,
      error: null,
      refetch: vi.fn(),
    } as never);

    renderJoin();

    expect(screen.getByText("Opening the invite…")).toBeInTheDocument();
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.getByRole("contentinfo")).toHaveTextContent("watchlog");
  });

  it("titles the invite from the host and keeps the skip link outside main", () => {
    respondWithPreview(preview());

    renderJoin();

    expect(document.title).toBe("Join Alice's movie night · watchlog");
    expect(metaContent("name", "description")).toBeTruthy();
    expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(metaContent("name", "robots")).toBe("noindex");
    expect(metaContent("property", "og:url")).toBeNull();
    expect(canonicalHref()).toBeNull();
    expect(document.body).not.toHaveTextContent("watchlog.app");
    const main = screen.getByRole("main");
    expect(main).toHaveAttribute("id", "main-content");
    expect(main).not.toContainElement(screen.getByRole("link", { name: "Skip to content" }));
  });

  it("requires a display name for anonymous guests", async () => {
    respondWithPreview(preview());

    renderJoin();
    await userEvent.click(screen.getByRole("button", { name: /Join as guest/ }));

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Add a display name of at least 2 characters.",
    );
    expect(signInAsGuestMock).not.toHaveBeenCalled();
  });

  it("creates a guest, joins and opens the room", async () => {
    signInAsGuestMock.mockResolvedValue({ id: "guest-1", name: "Riley" });
    joinLobbyMock.mockResolvedValue({} as never);
    respondWithPreview(preview());

    renderJoin();
    await userEvent.type(screen.getByLabelText("Your display name"), "Riley");
    await userEvent.click(screen.getByRole("button", { name: /Join as guest/ }));

    expect(await screen.findByText("lobby room")).toBeInTheDocument();
    expect(signInAsGuestMock).toHaveBeenCalledWith("Riley");
    expect(joinLobbyMock).toHaveBeenCalledWith("lobby-1");
  });

  it("surfaces a guest-creation failure without joining", async () => {
    signInAsGuestMock.mockRejectedValue(
      new ApiError("Guest unavailable.", "guest_unavailable", 503),
    );
    respondWithPreview(preview());

    renderJoin();
    await userEvent.type(screen.getByLabelText("Your display name"), "Riley");
    await userEvent.click(screen.getByRole("button", { name: /Join as guest/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Guest unavailable.");
    expect(joinLobbyMock).not.toHaveBeenCalled();
    expect(screen.queryByText("lobby room")).not.toBeInTheDocument();
  });

  it("rejoins without calling join again when already a participant", async () => {
    useSessionMock.mockReturnValue(session({ status: "member" }));
    respondWithPreview(preview({ isParticipant: true, canJoin: false }));

    renderJoin();
    await userEvent.click(screen.getByRole("button", { name: /Rejoin the room/ }));

    expect(await screen.findByText("lobby room")).toBeInTheDocument();
    expect(joinLobbyMock).not.toHaveBeenCalled();
  });
});
