import { screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const room = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));

vi.mock("../../lib/useLobbyRoom", () => ({
  useLobbyRoom: () => room.current,
}));

vi.mock("../../state/Session", () => ({
  useSession: () => ({ status: "guest", person: { name: "Riley" } }),
}));

import { lobbyToView } from "../../lib/adapters";
import { lobbyState } from "../../test/fixtures";
import { renderWithProviders } from "../../test/render";
import { LobbyPage } from "./LobbyPage";

function roomState(overrides: Record<string, unknown> = {}) {
  room.current = {
    lobby: null,
    error: null,
    closed: null,
    restartedTo: null,
    actionMessage: null,
    connection: "connecting",
    pendingAction: null,
    send: vi.fn(),
    refetch: vi.fn(),
    leave: vi.fn(),
    end: vi.fn(),
    ...overrides,
  };
}

function renderLobby() {
  return renderWithProviders(<LobbyPage />, { route: "/lobby/room-1" });
}

describe("LobbyPage frames", () => {
  beforeEach(() => {
    roomState();
  });

  it("shows the loading shell without the public footer", () => {
    renderLobby();

    expect(screen.getByRole("status")).toHaveTextContent("Opening the room…");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  });

  it.each([
    ["random", "Random"],
    ["taste", "Group taste"],
    ["popular", "Popular picks"],
  ] as const)("labels a %s room", (poolStrategy, label) => {
    roomState({ lobby: lobbyToView(lobbyState({ pool_strategy: poolStrategy })) });

    renderLobby();

    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it("shows the closed copy without the public footer", () => {
    roomState({ closed: "not_found" });

    renderLobby();

    expect(screen.getByRole("heading", { name: "This room has closed." })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back home" })).toBeInTheDocument();
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  });
});
