import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-movies", () => ({
  useMovieDetail: vi.fn(),
}));
const sessionState = vi.hoisted(() => ({ status: "member" }));
vi.mock("../state/Session", () => ({
  useSession: () => ({ status: sessionState.status }),
}));
vi.mock("../lib/api-personal", () => ({
  usePersonalList: () => ({
    data: [],
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
  useSetPersonalEntry: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useDeletePersonalEntry: () => ({ mutateAsync: vi.fn(), isPending: false }),
}));

import { lobbyToView } from "../lib/adapters";
import { useMovieDetail } from "../lib/api-movies";
import { finalistRef, lobbyState, movieSummary, winnerRef } from "../test/fixtures";
import { MovieDetailSheet } from "./MovieDetailSheet";

const useMovieDetailMock = vi.mocked(useMovieDetail);

function lobby(overrides: Parameters<typeof lobbyState>[0] = {}) {
  return lobbyToView(
    lobbyState({
      current_movie: movieSummary({ id: 7, title: "Dune" }),
      finalists: [],
      ...overrides,
    }),
  );
}

function renderSheet(targetLobby = lobby()) {
  return render(<MovieDetailSheet movieId={7} lobby={targetLobby} open onOpenChange={vi.fn()} />);
}

describe("MovieDetailSheet", () => {
  beforeEach(() => {
    useMovieDetailMock.mockReset();
    sessionState.status = "member";
  });

  it("shows the lobby summary and credits loader while detail is pending", () => {
    useMovieDetailMock.mockReturnValue({ data: undefined, isPending: true } as never);

    renderSheet();

    expect(screen.getByText("Dune")).toBeInTheDocument();
    expect(screen.getByText("Loading credits…")).toBeInTheDocument();
    expect(screen.queryByText("In the room")).not.toBeInTheDocument();
  });

  it("renders the winner context without a group footer label", () => {
    useMovieDetailMock.mockReturnValue({
      data: undefined,
      isPending: false,
    } as never);
    const winnerLobby = lobby({
      winners: [winnerRef({ movie: movieSummary({ id: 7, title: "Dune" }) })],
      group_name: "Friday Film Club",
      group_uuid: "00000000-0000-4000-8000-000000000002",
    });

    renderSheet(winnerLobby);

    expect(screen.getByText("Tonight's pick")).toBeInTheDocument();
    expect(screen.getByText("The room has spoken")).toBeInTheDocument();
    expect(screen.queryByText("In the room")).not.toBeInTheDocument();
    expect(document.querySelector(".detail-footer")?.textContent).not.toContain("Friday Film Club");
  });

  it("marks the second winner of several and resolves its summary from the winners list", () => {
    useMovieDetailMock.mockReturnValue({
      data: undefined,
      isPending: false,
    } as never);
    const winnerLobby = lobby({
      current_movie: null,
      winners: [
        winnerRef({ movie: movieSummary({ id: 8, title: "Arrival" }) }),
        winnerRef({ movie: movieSummary({ id: 7, title: "Dune" }) }),
      ],
    });

    renderSheet(winnerLobby);

    expect(screen.getByText("Dune")).toBeInTheDocument();
    expect(screen.getByText("Tonight's pick")).toBeInTheDocument();
    expect(screen.getByText("The room has spoken")).toBeInTheDocument();
  });

  it("does not mark a non-winning finalist as a winner and keeps its picked count", () => {
    useMovieDetailMock.mockReturnValue({
      data: undefined,
      isPending: false,
    } as never);
    const finalistLobby = lobby({
      finalists: [
        finalistRef({
          movie: movieSummary({ id: 7, title: "Dune" }),
          pick_count: 2,
        }),
      ],
      winners: [winnerRef({ movie: movieSummary({ id: 8, title: "Arrival" }) })],
      picks_revealed: true,
    });

    renderSheet(finalistLobby);

    expect(screen.getByText("Finalist")).toBeInTheDocument();
    expect(screen.getByText("2 picks")).toBeInTheDocument();
    expect(screen.queryByText("Tonight's pick")).not.toBeInTheDocument();
    expect(screen.queryByText("The room has spoken")).not.toBeInTheDocument();
  });

  it("shows personal actions to signed-in members", () => {
    useMovieDetailMock.mockReturnValue({ data: undefined, isPending: false } as never);

    renderSheet();

    expect(screen.getByRole("heading", { name: "My list" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add Dune to Want to watch" })).toBeVisible();
  });

  it("hides personal actions from guests", () => {
    useMovieDetailMock.mockReturnValue({ data: undefined, isPending: false } as never);
    sessionState.status = "guest";

    renderSheet();

    expect(screen.queryByRole("heading", { name: "My list" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Add Dune to Want to watch" }),
    ).not.toBeInTheDocument();
  });
});
