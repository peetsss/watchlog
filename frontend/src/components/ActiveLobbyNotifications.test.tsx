import { beforeEach, describe, expect, it, vi } from "vitest";

const { toastMock } = vi.hoisted(() => ({ toastMock: vi.fn() }));

vi.mock("../lib/api-lobby", () => ({
  useActiveLobby: vi.fn(),
}));

vi.mock("../state/Toast", () => ({
  useToast: () => ({ showToast: toastMock }),
}));

vi.mock("../state/Overlay", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../state/Overlay")>();
  return {
    ...actual,
    useOverlayOpen: vi.fn(),
  };
});

vi.mock("../state/Session", () => ({
  useSession: () => ({ person: { name: "bob" } }),
}));

import { useActiveLobby } from "../lib/api-lobby";
import { useOverlayOpen } from "../state/Overlay";
import { renderWithProviders } from "../test/render";
import { ActiveLobbyNotifications } from "./ActiveLobbyNotifications";

const useActiveLobbyMock = vi.mocked(useActiveLobby);
const useOverlayOpenMock = vi.mocked(useOverlayOpen);

function lobby(overrides: Record<string, unknown> = {}) {
  return {
    uuid: "lobby-1",
    type: "group",
    status: "ready",
    groupName: "Friday Film Club",
    hostUsername: "alice",
    playerCount: 2,
    currentMovieTitle: null,
    ...overrides,
  };
}

function respondWith(value: ReturnType<typeof lobby> | null) {
  useActiveLobbyMock.mockReturnValue({ data: value } as never);
}

describe("ActiveLobbyNotifications", () => {
  beforeEach(() => {
    useOverlayOpenMock.mockReturnValue(false);
  });

  it("stays quiet without an active lobby", () => {
    respondWith(null);
    renderWithProviders(<ActiveLobbyNotifications />);

    expect(toastMock).not.toHaveBeenCalled();
  });

  it("announces a live room from another page", () => {
    respondWith(lobby());
    renderWithProviders(<ActiveLobbyNotifications />, { route: "/" });

    expect(toastMock).toHaveBeenCalledWith("Friday Film Club is live.", {
      label: "Join the room",
      href: "/lobby/lobby-1",
      kicker: "Movie night",
    });
  });

  it("stays quiet while a modal is open", () => {
    respondWith(lobby());
    useOverlayOpenMock.mockReturnValue(true);

    renderWithProviders(<ActiveLobbyNotifications />, { route: "/" });

    expect(toastMock).not.toHaveBeenCalled();
  });

  it("does not announce the host's own room", () => {
    respondWith(lobby({ hostUsername: "bob" }));
    renderWithProviders(<ActiveLobbyNotifications />, { route: "/" });

    expect(toastMock).not.toHaveBeenCalled();
  });

  it("does not announce the room the viewer is already in", () => {
    respondWith(lobby());
    renderWithProviders(<ActiveLobbyNotifications />, { route: "/lobby/lobby-1" });

    expect(toastMock).not.toHaveBeenCalled();
  });

  it("only announces a room once and respects session dedupe", () => {
    respondWith(lobby());
    const first = renderWithProviders(<ActiveLobbyNotifications />, { route: "/" });
    first.rerender(<ActiveLobbyNotifications />);
    expect(toastMock).toHaveBeenCalledOnce();
    first.unmount();

    sessionStorage.setItem("watchlog:lobby-toast:lobby-1", "1");
    renderWithProviders(<ActiveLobbyNotifications />, { route: "/" });
    expect(toastMock).toHaveBeenCalledOnce();
  });
});
