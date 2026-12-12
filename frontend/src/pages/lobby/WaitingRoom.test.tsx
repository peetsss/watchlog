import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const vocabulary = vi.hoisted(() => ({
  current: {
    data: { genres: ["Comedy", "Horror", "Science Fiction"], decades: ["1990s", "2000s"] },
  } as {
    data?: { genres: string[]; decades: string[] };
    isPending?: boolean;
    isError?: boolean;
  },
}));

vi.mock("../../lib/api-lobby", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api-lobby")>();
  return {
    ...actual,
    useIdeaVocabulary: () => vocabulary.current,
  };
});

import { type LobbyView, lobbyToView } from "../../lib/adapters";
import type { LobbyIdeaInput } from "../../lib/api-lobby";
import { lobbyState, playerRef } from "../../test/fixtures";
import { renderWithProviders } from "../../test/render";
import { WaitingRoom } from "./WaitingRoom";

function readyLobby(overrides: Parameters<typeof lobbyState>[0] = {}) {
  return lobbyToView(
    lobbyState({
      status: "ready",
      started_at: null,
      current_movie: null,
      revealed: false,
      ballot: [],
      finalists: [],
      viewer_vote: null,
      submitted_count: 0,
      players: [playerRef({ is_ready: false })],
      ready_count: 0,
      viewer_ready: false,
      capabilities: {
        can_start: true,
        can_unready: false,
        can_advance: false,
        can_next_round: false,
        can_finalize: false,
        can_end: true,
        can_leave: false,
        can_restart: false,
      },
      ...overrides,
    }),
  );
}

function roomElement(
  lobby: LobbyView,
  onUpdateIdeas: (ideas: LobbyIdeaInput[]) => Promise<string | null>,
) {
  return (
    <WaitingRoom
      lobby={lobby}
      onReady={vi.fn()}
      onUnready={vi.fn()}
      onStart={vi.fn()}
      onUpdateIdeas={onUpdateIdeas}
      pendingAction={null}
    />
  );
}

function renderRoom(lobby = readyLobby(), onUpdateIdeas = vi.fn().mockResolvedValue(null)) {
  renderWithProviders(roomElement(lobby, onUpdateIdeas));
  return onUpdateIdeas;
}

function StatefulRoom({
  initial,
  onUpdate,
}: {
  initial: LobbyView;
  onUpdate: (ideas: LobbyIdeaInput[]) => Promise<string | null>;
}) {
  const [lobby, setLobby] = useState(initial);
  const update = async (ideas: LobbyIdeaInput[]) => {
    const message = await onUpdate(ideas);
    if (message === null) {
      setLobby({
        ...lobby,
        viewerIdeas: ideas.map((idea) => ({
          ...idea,
          normalized: `${idea.kind}:${idea.value.toLocaleLowerCase()}`,
        })),
        ideaCount: ideas.length,
      });
    }
    return message;
  };
  return roomElement(lobby, update);
}

describe("WaitingRoom ideas", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vocabulary.current = {
      data: { genres: ["Comedy", "Horror", "Science Fiction"], decades: ["1990s", "2000s"] },
    };
  });

  it("shows the room cloud, own ideas and the host hint", () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 3 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });

    renderRoom(lobby);

    expect(screen.getByText("2 ideas are in the cloud.")).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Your ideas" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Ideas from the room" })).toBeInTheDocument();
    expect(screen.getByText(/The room has 2 ideas/)).toBeInTheDocument();
  });

  it("adds a genre from autocomplete", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(screen.getByLabelText("Add a genre, decade or movie title"), "Com");
    await userEvent.click(screen.getByRole("button", { name: "Comedy" }));

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "genre", value: "Comedy" }]),
    );
  });

  it("submits the full updated set after a rerender", async () => {
    const onUpdateIdeas = vi.fn().mockResolvedValue(null);
    renderWithProviders(<StatefulRoom initial={readyLobby()} onUpdate={onUpdateIdeas} />);

    await userEvent.type(screen.getByLabelText("Add a genre, decade or movie title"), "Com");
    await userEvent.click(screen.getByRole("button", { name: "Comedy" }));
    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenLastCalledWith([{ kind: "genre", value: "Comedy" }]),
    );
    await screen.findByText("1 of 3 yours");

    await userEvent.type(
      screen.getByLabelText("Add a genre, decade or movie title"),
      "1990s{Enter}",
    );
    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenLastCalledWith([
        { kind: "genre", value: "Comedy" },
        { kind: "decade", value: "1990s" },
      ]),
    );
  });

  it("waits for the vocabulary before accepting ideas", () => {
    vocabulary.current = { isPending: true };

    renderRoom();

    expect(screen.getByLabelText("Add a genre, decade or movie title")).toBeDisabled();
    expect(screen.getByPlaceholderText("Loading suggestions…")).toBeInTheDocument();
  });

  it("shows a vocabulary error but still allows a title", () => {
    vocabulary.current = { isError: true };

    renderRoom();

    expect(screen.getByText(/Suggestions are unavailable/)).toBeInTheDocument();
    expect(screen.getByLabelText("Add a genre, decade or movie title")).toBeEnabled();
  });

  it("rejects invalid decade-like text instead of sending a title", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(
      screen.getByLabelText("Add a genre, decade or movie title"),
      "2100s{Enter}",
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Use a decade like 1990s or an exact year like 1999.",
    );
    expect(onUpdateIdeas).not.toHaveBeenCalled();
  });

  it("rejects an uppercase decade suffix", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(
      screen.getByLabelText("Add a genre, decade or movie title"),
      "1990S{Enter}",
    );

    expect(await screen.findByRole("alert")).toHaveTextContent("Use a decade like 1990s");
    expect(onUpdateIdeas).not.toHaveBeenCalled();
  });

  it("adds an exact year from the keyboard", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(
      screen.getByLabelText("Add a genre, decade or movie title"),
      "1999{Enter}",
    );

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "decade", value: "1999" }]),
    );
  });

  it("removes one idea and keeps the rest", async () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.click(screen.getByRole("button", { name: "Remove Comedy" }));

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Heat" }]),
    );
  });

  it("sizes cloud words by distinct people", () => {
    const lobby = readyLobby({
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 3 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });
    const { container } = renderWithProviders(roomElement(lobby, vi.fn().mockResolvedValue(null)));

    const words = Array.from(container.querySelectorAll<HTMLElement>(".idea-word"));
    const comedy = words.find((word) => word.textContent?.startsWith("Comedy"));
    const heat = words.find((word) => word.textContent?.startsWith("Heat"));
    if (!comedy || !heat) throw new Error("Cloud words not found");

    expect(Number.parseFloat(comedy.style.fontSize)).toBeGreaterThan(
      Number.parseFloat(heat.style.fontSize),
    );
  });

  it("removes an idea with the keyboard", async () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [],
      idea_count: 0,
    });
    const onUpdateIdeas = renderRoom(lobby);

    const remove = screen.getByRole("button", { name: "Remove Comedy" });
    remove.focus();
    await userEvent.keyboard("{Enter}");

    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "title", value: "Heat" }]),
    );
  });

  it("announces cloud changes politely", () => {
    const first = readyLobby({
      word_cloud: [{ kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 }],
      idea_count: 1,
    });
    const { rerender } = renderWithProviders(roomElement(first, vi.fn().mockResolvedValue(null)));
    expect(screen.getByText(/The room has 1 idea/)).toBeInTheDocument();

    const second = readyLobby({
      word_cloud: [
        { kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 2 },
        { kind: "title", label: "Heat", normalized: "title:heat", count: 1 },
      ],
      idea_count: 2,
    });
    rerender(roomElement(second, vi.fn().mockResolvedValue(null)));

    const announcement = screen.getByText(/The room has 2 ideas/);
    expect(announcement).toBeInTheDocument();
    expect(announcement.closest('[role="status"]')).toHaveAttribute("aria-live", "polite");
  });

  it("stops at three ideas", () => {
    const lobby = readyLobby({
      viewer_ideas: [
        { kind: "genre", value: "Comedy", normalized: "genre:comedy" },
        { kind: "decade", value: "1990s", normalized: "decade:1990" },
        { kind: "title", value: "Heat", normalized: "title:heat" },
      ],
      word_cloud: [],
      idea_count: 0,
    });

    renderRoom(lobby);

    expect(screen.getByLabelText("Add a genre, decade or movie title")).toBeDisabled();
    expect(screen.getByPlaceholderText("Three ideas is the limit")).toBeInTheDocument();
  });

  it("shows the server error beside the input", async () => {
    const onUpdateIdeas = vi.fn().mockResolvedValue("That genre is not in the list.");
    renderRoom(readyLobby(), onUpdateIdeas);

    await userEvent.type(
      screen.getByLabelText("Add a genre, decade or movie title"),
      "Heat{Enter}",
    );

    expect(await screen.findByRole("alert")).toHaveTextContent("That genre is not in the list.");
  });
});
