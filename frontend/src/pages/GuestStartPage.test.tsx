import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-lobby", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/api-lobby")>();
  return {
    ...actual,
    useActiveLobby: vi.fn(),
    createLobby: vi.fn(),
  };
});

vi.mock("../state/Session", () => ({
  useSession: vi.fn(),
}));

import { ApiError } from "../lib/api";
import { createLobby, useActiveLobby } from "../lib/api-lobby";
import { useSession } from "../state/Session";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../test/metadata";
import { renderWithProviders } from "../test/render";
import { GuestStartPage } from "./GuestStartPage";

const useActiveLobbyMock = vi.mocked(useActiveLobby);
const createLobbyMock = vi.mocked(createLobby);
const signInAsGuestMock = vi.fn();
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
    signInAsGuest: signInAsGuestMock,
    signOut: vi.fn(),
    retry: vi.fn(),
    ...overrides,
  };
}

function renderStart() {
  return renderWithProviders(
    <Routes>
      <Route path="/start" element={<GuestStartPage />} />
      <Route path="/lobby/:id" element={<div>lobby room</div>} />
    </Routes>,
    { route: "/start" },
  );
}

describe("GuestStartPage", () => {
  beforeEach(() => {
    useActiveLobbyMock.mockReset();
    createLobbyMock.mockReset();
    signInAsGuestMock.mockReset();
    useActiveLobbyMock.mockReturnValue({ data: null } as never);
    useSessionMock.mockReturnValue(session());
  });

  it("sets indexable metadata for starting a night", () => {
    resetPageMetadata("/start");
    renderStart();

    expect(document.title).toBe("Start a movie night · watchlog");
    expect(metaContent("name", "description")).toBeTruthy();
    expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(metaContent("name", "robots")).toBeNull();
    expect(canonicalHref()).toBe("https://watchlog.org/start");
    resetPageMetadata();
  });

  it("creates the guest session before opening the room", async () => {
    signInAsGuestMock.mockResolvedValue({ id: "guest-1", name: "Riley" });
    createLobbyMock.mockResolvedValue({ uuid: "lobby-1" } as never);

    renderStart();
    await userEvent.type(screen.getByLabelText("Display name"), "  Riley  ");
    await userEvent.click(screen.getByRole("button", { name: /Open a room/ }));

    expect(await screen.findByText("lobby room")).toBeInTheDocument();
    expect(signInAsGuestMock).toHaveBeenCalledWith("Riley");
    expect(signInAsGuestMock.mock.invocationCallOrder[0]).toBeLessThan(
      createLobbyMock.mock.invocationCallOrder[0] ?? Number.POSITIVE_INFINITY,
    );
    expect(createLobbyMock).toHaveBeenCalledOnce();
  });

  it("skips guest creation when a guest session already exists", async () => {
    useSessionMock.mockReturnValue(
      session({
        status: "guest",
        person: { id: "guest-1", name: "Riley", short: "RI", color: "#654321" },
      }),
    );
    createLobbyMock.mockResolvedValue({ uuid: "lobby-1" } as never);

    renderStart();
    await userEvent.click(screen.getByRole("button", { name: /Open a room/ }));

    expect(await screen.findByText("lobby room")).toBeInTheDocument();
    expect(signInAsGuestMock).not.toHaveBeenCalled();
    expect(createLobbyMock).toHaveBeenCalledOnce();
  });

  it("surfaces a room failure without navigating", async () => {
    signInAsGuestMock.mockResolvedValue({ id: "guest-1", name: "Riley" });
    createLobbyMock.mockRejectedValue(new ApiError("Room unavailable.", "room_unavailable", 503));

    renderStart();
    await userEvent.type(screen.getByLabelText("Display name"), "Riley");
    await userEvent.click(screen.getByRole("button", { name: /Open a room/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Room unavailable.");
    expect(screen.queryByText("lobby room")).not.toBeInTheDocument();
  });
});
