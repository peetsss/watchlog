import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../lib/api-lobby", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../lib/api-lobby")>();
  return {
    ...actual,
    useIdeaVocabulary: () => ({
      data: { genres: ["Comedy", "Horror", "Science Fiction"], decades: ["1990s", "2000s"] },
    }),
  };
});

import { lobbyToView } from "../../lib/adapters";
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

function renderRoom(lobby = readyLobby(), onUpdateIdeas = vi.fn().mockResolvedValue(null)) {
  renderWithProviders(
    <WaitingRoom
      lobby={lobby}
      onReady={vi.fn()}
      onUnready={vi.fn()}
      onStart={vi.fn()}
      onUpdateIdeas={onUpdateIdeas}
      pendingAction={null}
    />,
  );
  return onUpdateIdeas;
}

describe("WaitingRoom ideas", () => {
  beforeEach(() => {
    vi.clearAllMocks();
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

  it("adds a decade and a title from the keyboard", async () => {
    const onUpdateIdeas = renderRoom();

    await userEvent.type(
      screen.getByLabelText("Add a genre, decade or movie title"),
      "1990s{Enter}",
    );
    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenCalledWith([{ kind: "decade", value: "1990s" }]),
    );

    await userEvent.type(
      screen.getByLabelText("Add a genre, decade or movie title"),
      "Heat{Enter}",
    );
    await waitFor(() =>
      expect(onUpdateIdeas).toHaveBeenLastCalledWith([{ kind: "title", value: "Heat" }]),
    );
  });

  it("removes an idea", async () => {
    const lobby = readyLobby({
      viewer_ideas: [{ kind: "genre", value: "Comedy", normalized: "genre:comedy" }],
      word_cloud: [{ kind: "genre", label: "Comedy", normalized: "genre:comedy", count: 1 }],
      idea_count: 1,
    });
    const onUpdateIdeas = renderRoom(lobby);

    await userEvent.click(screen.getByRole("button", { name: "Remove Comedy" }));

    await waitFor(() => expect(onUpdateIdeas).toHaveBeenCalledWith([]));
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
