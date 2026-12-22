import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { StrictMode } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const room = vi.hoisted(() => ({ current: {} as Record<string, unknown> }));

vi.mock("../../lib/useLobbyRoom", () => ({
  useLobbyRoom: () => room.current,
}));

vi.mock("../../state/Session", () => ({
  useSession: () => ({ status: "guest", person: { name: "Riley" } }),
}));

vi.mock("./WaitingRoom", () => ({ WaitingRoom: () => null }));
vi.mock("./PlayingRoom", () => ({ PlayingRoom: () => null }));
vi.mock("./FinalRoom", () => ({ FinalRoom: () => null }));
vi.mock("./WinnerRoom", () => ({ WinnerRoom: () => null }));
vi.mock("../../lib/movie-detail-loader", () => ({
  loadMovieDetailSheet: () => new Promise(() => {}),
}));

import { lobbyToView } from "../../lib/adapters";
import { OverlayProvider } from "../../state/Overlay";
import { finalistRef, lobbyState, movieSummary, winnerRef } from "../../test/fixtures";
import {
  canonicalHref,
  metaContent,
  OLD_DEFAULT_DESCRIPTION,
  resetPageMetadata,
} from "../../test/metadata";
import { createTestQueryClient, renderWithProviders } from "../../test/render";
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
    updateIdeas: vi.fn(),
    refetch: vi.fn(),
    leave: vi.fn(),
    end: vi.fn(),
    ...overrides,
  };
}

function renderLobby(route = "/lobby/room-1") {
  return renderWithProviders(<LobbyPage />, { route });
}

function renderStrictLobby() {
  return render(
    <StrictMode>
      <QueryClientProvider client={createTestQueryClient()}>
        <OverlayProvider>
          <MemoryRouter initialEntries={["/lobby/room-1"]}>
            <LobbyPage />
          </MemoryRouter>
        </OverlayProvider>
      </QueryClientProvider>
    </StrictMode>,
  );
}

const backdropPath = (name: string) => `https://image.tmdb.org/t/p/original/${name}.jpg`;
const backdropHref = (name: string) => `https://image.tmdb.org/t/p/w1280/${name}.jpg`;

function preloadLink(href: string, owner = "lobby") {
  const link = document.createElement("link");
  link.setAttribute("rel", "preload");
  link.setAttribute("as", "image");
  link.setAttribute("href", href);
  link.setAttribute("data-preload-owner", owner);
  return link;
}

function imagePreloads() {
  return [...document.head.querySelectorAll<HTMLLinkElement>('link[rel="preload"][as="image"]')];
}

function finalLobby(backdrop = "final-backdrop", version = 1) {
  return lobbyToView(
    lobbyState({
      version,
      status: "final_round",
      current_movie: null,
      finalists: [
        finalistRef({
          movie: movieSummary({ backdrop_path: backdropPath(backdrop) }),
        }),
      ],
    }),
  );
}

function winnerLobby(backdrop = "winner-backdrop") {
  return lobbyToView(
    lobbyState({
      status: "finished",
      current_movie: null,
      finalists: [],
      winners: [winnerRef({ movie: movieSummary({ backdrop_path: backdropPath(backdrop) }) })],
    }),
  );
}

describe("LobbyPage frames", () => {
  beforeEach(() => {
    resetPageMetadata("/lobby/room-1");
    for (const node of imagePreloads()) node.remove();
    roomState();
  });

  it("shows the loading shell without the public footer", () => {
    renderLobby();

    expect(screen.getByRole("status")).toHaveTextContent("Opening the room…");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main-content");
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  });

  it("shows the closed copy without the public footer", () => {
    roomState({ closed: "not_found" });

    renderLobby();

    expect(screen.getByRole("heading", { name: "This room has closed." })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back home" })).toBeInTheDocument();
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  });

  it("resets the shell scroll when the round advances", () => {
    roomState({ lobby: lobbyToView(lobbyState()) });
    const { rerender } = renderLobby();
    const shell = document.querySelector(".lobby-shell");
    if (!(shell instanceof HTMLElement)) throw new Error("Lobby shell not found");
    shell.scrollTop = 120;

    roomState({ lobby: lobbyToView(lobbyState({ round_number: 3 })) });
    rerender(<LobbyPage />);

    expect(shell.scrollTop).toBe(0);
  });

  it("marks the lobby noindex and drops canonical tags while waiting for the room", () => {
    renderLobby();

    expect(document.title).toBe("Movie night · watchlog");
    expect(metaContent("name", "description")).not.toBe(OLD_DEFAULT_DESCRIPTION);
    expect(metaContent("name", "description")).toMatch(/movie-night room/i);
    expect(metaContent("name", "robots")).toBe("noindex");
    expect(canonicalHref()).toBeNull();
    expect(metaContent("property", "og:url")).toBeNull();
  });

  it("updates the lobby title and stage description as the room loads and advances", () => {
    roomState({ lobby: lobbyToView(lobbyState({ status: "ready" })) });
    const { rerender } = renderLobby();

    expect(document.title).toBe("Waiting room · Friday Film Club · watchlog");
    expect(metaContent("name", "description")).toContain("Friday Film Club");
    expect(metaContent("name", "description")).toMatch(/waiting room/i);
    expect(metaContent("name", "robots")).toBe("noindex");
    expect(canonicalHref()).toBeNull();

    roomState({ lobby: lobbyToView(lobbyState({ status: "playing" })) });
    rerender(<LobbyPage />);
    expect(document.title).toBe("Voting · Friday Film Club · watchlog");
    expect(metaContent("name", "description")).toMatch(/voting/i);
    expect(metaContent("name", "description")).toContain("Friday Film Club");

    roomState({ lobby: lobbyToView(lobbyState({ status: "final_round" })) });
    rerender(<LobbyPage />);
    expect(document.title).toBe("Final round · Friday Film Club · watchlog");
    expect(metaContent("name", "description")).toMatch(/final round/i);

    roomState({
      lobby: lobbyToView(
        lobbyState({
          status: "finished",
          winners: [winnerRef({ movie: movieSummary() })],
        }),
      ),
    });
    rerender(<LobbyPage />);
    expect(document.title).toBe("Tonight's pick · Friday Film Club · watchlog");
    expect(metaContent("name", "description")).toMatch(/tonight's pick/i);
    expect(canonicalHref()).toBeNull();
  });

  it("falls back to the open-room name in the title without a group", () => {
    roomState({
      lobby: lobbyToView(lobbyState({ status: "ready", group_uuid: null, group_name: null })),
    });

    renderLobby();

    expect(document.title).toBe("Waiting room · Open room · watchlog");
  });

  it("shows an overlay fallback while the film query detail sheet loads", () => {
    roomState({ lobby: finalLobby("final-backdrop") });

    const { container } = renderLobby("/lobby/room-1?film=1");

    expect(container.querySelector(".detail-overlay")).not.toBeNull();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("ignores a blank film query for stage metadata and the detail sheet", () => {
    roomState({ lobby: lobbyToView(lobbyState({ status: "ready" })) });

    renderLobby("/lobby/room-1?film=");

    expect(document.title).toBe("Waiting room · Friday Film Club · watchlog");
    expect(metaContent("name", "description")).toMatch(/waiting room/i);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each([
    ["not_found", { closed: "not_found" }],
    ["forbidden", { closed: "forbidden" }],
    ["unauthorized", { closed: "unauthorized" }],
    ["error", { error: new Error("network down") }],
  ])("clears a boot preload when the initial gate settles %s without a lobby", (_label, state) => {
    document.head.appendChild(preloadLink(backdropHref("boot-backdrop")));
    roomState(state);

    renderLobby();

    expect(imagePreloads()).toHaveLength(0);
  });

  it("preserves unrelated preloads when clearing a boot preload on a closed gate", () => {
    const otherLink = preloadLink("https://example.com/other-hero.jpg", "page");
    const bootLink = preloadLink(backdropHref("boot-backdrop"));
    document.head.append(otherLink, bootLink);
    roomState({ closed: "not_found" });

    renderLobby();

    expect(imagePreloads()).toEqual([otherLink]);
  });

  it("clears a boot preload when the pending lobby unmounts before loading", async () => {
    const otherLink = preloadLink("https://example.com/other-hero.jpg", "page");
    const bootLink = preloadLink(backdropHref("boot-backdrop"));
    document.head.append(otherLink, bootLink);
    const { unmount } = renderLobby();

    expect(imagePreloads()).toEqual([otherLink, bootLink]);

    unmount();
    await Promise.resolve();

    expect(imagePreloads()).toEqual([otherLink]);
  });

  it("keeps the boot preload through StrictMode's effect replay while loading", async () => {
    const bootLink = preloadLink(backdropHref("boot-backdrop"));
    document.head.appendChild(bootLink);

    renderStrictLobby();
    await Promise.resolve();

    expect(imagePreloads()).toEqual([bootLink]);
  });

  it("does not clear or re-add a matching preload when the lobby refreshes with the same backdrop", () => {
    roomState({ lobby: finalLobby("final-backdrop", 3) });
    const { rerender } = renderLobby();
    const originalLink = imagePreloads()[0];

    roomState({ lobby: finalLobby("final-backdrop", 4) });
    rerender(<LobbyPage />);

    expect(imagePreloads()).toHaveLength(1);
    expect(originalLink).toBeDefined();
    expect(imagePreloads()[0]).toBe(originalLink);
    expect(imagePreloads()[0]).toHaveAttribute("href", backdropHref("final-backdrop"));
  });

  it("syncs a boot preload to the loaded final-room backdrop once data arrives", () => {
    document.head.appendChild(preloadLink(backdropHref("boot-backdrop")));
    const { rerender } = renderLobby();

    expect(imagePreloads()).toHaveLength(1);

    roomState({ lobby: finalLobby("final-backdrop") });
    rerender(<LobbyPage />);

    expect(imagePreloads()).toHaveLength(1);
    expect(imagePreloads()[0]).toHaveAttribute("href", backdropHref("final-backdrop"));
  });

  it("syncs the room backdrop preload when the lobby stage changes", () => {
    roomState({ lobby: finalLobby("final-backdrop") });
    const { rerender } = renderLobby();

    expect(imagePreloads()).toHaveLength(1);
    expect(imagePreloads()[0]).toHaveAttribute("href", backdropHref("final-backdrop"));

    roomState({ lobby: winnerLobby("winner-backdrop") });
    rerender(<LobbyPage />);
    expect(imagePreloads()).toHaveLength(1);
    expect(imagePreloads()[0]).toHaveAttribute("href", backdropHref("winner-backdrop"));

    roomState({
      lobby: lobbyToView(lobbyState({ status: "playing", finalists: [] })),
    });
    rerender(<LobbyPage />);
    expect(imagePreloads()).toHaveLength(0);
  });

  it("clears the room backdrop preload on unmount", async () => {
    roomState({ lobby: finalLobby("final-backdrop") });
    const { unmount } = renderLobby();
    expect(imagePreloads()).toHaveLength(1);

    unmount();
    await Promise.resolve();

    expect(imagePreloads()).toHaveLength(0);
  });

  it("preserves unrelated image preloads when the lobby unmounts", async () => {
    const otherLink = preloadLink("https://example.com/other-hero.jpg", "page");
    document.head.appendChild(otherLink);
    roomState({ lobby: finalLobby("final-backdrop") });
    const { unmount } = renderLobby();
    expect(imagePreloads()).toHaveLength(2);

    unmount();
    await Promise.resolve();

    expect(imagePreloads()).toEqual([otherLink]);
  });
});
