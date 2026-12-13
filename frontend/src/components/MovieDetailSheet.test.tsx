import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../lib/api-movies", () => ({
  useMovieDetail: vi.fn(),
}));

import { lobbyToView } from "../lib/adapters";
import { useMovieDetail } from "../lib/api-movies";
import { lobbyState, movieSummary } from "../test/fixtures";
import { MovieDetailSheet } from "./MovieDetailSheet";

const useMovieDetailMock = vi.mocked(useMovieDetail);

function lobby() {
  return lobbyToView(
    lobbyState({
      current_movie: movieSummary({ id: 7, title: "Dune" }),
      finalists: [],
    }),
  );
}

function renderSheet() {
  return render(<MovieDetailSheet movieId={7} lobby={lobby()} open onOpenChange={vi.fn()} />);
}

describe("MovieDetailSheet", () => {
  beforeEach(() => {
    useMovieDetailMock.mockReset();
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
    const winnerLobby = lobbyToView(
      lobbyState({
        winner: movieSummary({ id: 7, title: "Dune" }),
        group_name: "Friday Film Club",
        group_uuid: "00000000-0000-4000-8000-000000000002",
      }),
    );

    render(<MovieDetailSheet movieId={7} lobby={winnerLobby} open onOpenChange={vi.fn()} />);

    expect(screen.getByText("Tonight's pick")).toBeInTheDocument();
    expect(screen.getByText("The room has spoken")).toBeInTheDocument();
    expect(screen.queryByText("In the room")).not.toBeInTheDocument();
    expect(document.querySelector(".detail-footer")?.textContent).not.toContain("Friday Film Club");
  });
});
