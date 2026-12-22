import { fireEvent, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

const prefetchDetail = vi.hoisted(() => vi.fn());

vi.mock("../../lib/movie-detail-loader", () => ({
  prefetchMovieDetailSheet: prefetchDetail,
}));

import { lobbyToView } from "../../lib/adapters";
import {
  finalistRef,
  lobbyState,
  movieSummary,
  watchAvailability,
  winnerRef,
} from "../../test/fixtures";
import { renderWithProviders } from "../../test/render";
import { WinnerRoom } from "./WinnerRoom";

type LobbyOverrides = Parameters<typeof lobbyState>[0];

function finishedLobby(overrides: LobbyOverrides = {}) {
  return lobbyToView(
    lobbyState({
      status: "finished",
      winners: [],
      finalists: [],
      ...overrides,
    }),
  );
}

function renderWinner(overrides: LobbyOverrides = {}, pendingAction: string | null = null) {
  const props = {
    onOpenFilm: vi.fn(),
    onLeave: vi.fn(),
    onRestart: vi.fn(),
    pendingAction,
  };
  renderWithProviders(<WinnerRoom lobby={finishedLobby(overrides)} {...props} />);
  return props;
}

const canRestartCapabilities = {
  ...lobbyState().capabilities,
  can_restart: true,
};

describe("WinnerRoom", () => {
  it("shows the group no-unanimous-pick copy with restart and home actions", async () => {
    const user = userEvent.setup();
    const props = renderWinner({
      type: "group",
      capabilities: canRestartCapabilities,
    });

    expect(screen.getByRole("heading", { name: "No unanimous pick." })).toBeInTheDocument();
    expect(
      screen.getByText(
        "No movie got everyone's pick tonight, so nothing was added to the watchlist.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /On the watchlist/ })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Start over" }));
    expect(props.onRestart).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Back home" }));
    expect(props.onLeave).toHaveBeenCalledTimes(1);
  });

  it("drops the watchlist clause for an open room with no winners", () => {
    renderWinner({
      type: "open",
      group_uuid: null,
      group_name: null,
      winners: [],
    });

    expect(screen.getByRole("heading", { name: "No unanimous pick." })).toBeInTheDocument();
    expect(screen.getByText("No movie got everyone's pick tonight.")).toBeInTheDocument();
    expect(screen.queryByText(/watchlist/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start over" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back home" })).toBeInTheDocument();
  });

  it("renders one winner with poster, meta, synopsis, watch availability, About and group link", async () => {
    const user = userEvent.setup();
    const movie = movieSummary({
      id: 7,
      title: "Dune",
      release_date: "2021-09-15",
      runtime: 155,
      genres: "Science Fiction, Adventure",
      director: "Denis Villeneuve",
      description: "A desert planet decides the future.",
    });
    const props = renderWinner({
      player_count: 3,
      winners: [
        winnerRef({
          movie,
          pick_count: 3,
          watch: watchAvailability(),
        }),
      ],
      finalists: [finalistRef({ movie, pick_count: 3 })],
      group_uuid: "00000000-0000-4000-8000-000000000002",
      group_name: "Friday Film Club",
      capabilities: canRestartCapabilities,
    });

    expect(screen.getByRole("heading", { name: "Dune" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "Dune poster" })).toHaveAttribute(
      "src",
      movie.poster_path,
    );
    expect(
      screen.getByText("2021 · 155 min · Science Fiction, Adventure · Dir. Denis Villeneuve"),
    ).toBeInTheDocument();
    expect(screen.queryByText("A desert planet decides the future.")).not.toBeInTheDocument();
    expect(screen.getByText("Where to watch")).toBeInTheDocument();
    expect(screen.getByText("Netflix")).toBeInTheDocument();
    expect(screen.getByText("3 of 3 picked it")).toBeInTheDocument();
    const winningChips = document.querySelectorAll(".premiere-chip.is-winner");
    expect(winningChips).toHaveLength(1);
    expect(winningChips[0]?.textContent).toContain("Dune");

    const about = screen.getByRole("button", { name: "About the movie" });
    await user.click(about);
    expect(props.onOpenFilm).toHaveBeenCalledWith(7, about);

    expect(screen.getByRole("link", { name: /On the watchlist/ })).toHaveAttribute(
      "href",
      "/groups/00000000-0000-4000-8000-000000000002",
    );
    expect(screen.getAllByRole("button", { name: "Back home" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Start another night" })).toHaveLength(1);
  });

  it("renders every winner equally with one watchlist link and no tie banner", async () => {
    const user = userEvent.setup();
    const dune = movieSummary({
      id: 7,
      title: "Dune",
      release_date: "2021-09-15",
      genres: "Science Fiction",
      description: "A desert planet decides the future.",
    });
    const arrival = movieSummary({
      id: 8,
      title: "Arrival",
      release_date: "2016-11-11",
      genres: "Drama",
      description: "A linguist meets visitors.",
    });
    const props = renderWinner({
      player_count: 4,
      winners: [
        winnerRef({ movie: dune, pick_count: 4, watch: watchAvailability() }),
        winnerRef({ movie: arrival, pick_count: 4, watch: watchAvailability() }),
      ],
      finalists: [
        finalistRef({ movie: dune, pick_count: 4 }),
        finalistRef({ movie: arrival, pick_count: 4 }),
      ],
    });

    const articles = screen.getAllByRole("article");
    expect(articles).toHaveLength(2);
    const duneArticle = articles[0];
    const arrivalArticle = articles[1];
    if (!duneArticle || !arrivalArticle) throw new Error("winner articles not found");

    expect(within(duneArticle).getByRole("heading", { name: "Dune" })).toBeInTheDocument();
    expect(within(arrivalArticle).getByRole("heading", { name: "Arrival" })).toBeInTheDocument();
    expect(within(duneArticle).getByRole("img", { name: "Dune poster" })).toBeInTheDocument();
    expect(within(arrivalArticle).getByRole("img", { name: "Arrival poster" })).toBeInTheDocument();
    expect(screen.queryByText("A desert planet decides the future.")).not.toBeInTheDocument();
    expect(screen.queryByText("A linguist meets visitors.")).not.toBeInTheDocument();
    expect(within(duneArticle).getByText("Where to watch")).toBeInTheDocument();
    expect(within(arrivalArticle).getByText("Where to watch")).toBeInTheDocument();
    expect(within(duneArticle).getByText("Netflix")).toBeInTheDocument();
    expect(within(arrivalArticle).getByText("Netflix")).toBeInTheDocument();
    expect(within(duneArticle).getByText("4 of 4 picked it")).toBeInTheDocument();
    expect(within(arrivalArticle).getByText("4 of 4 picked it")).toBeInTheDocument();

    const aboutButtons = screen.getAllByRole("button", { name: "About the movie" });
    expect(aboutButtons).toHaveLength(2);
    const arrivalAbout = aboutButtons[1];
    if (!arrivalAbout) throw new Error("About button not found");
    await user.click(arrivalAbout);
    expect(props.onOpenFilm).toHaveBeenCalledWith(8, arrivalAbout);

    expect(document.querySelector(".premiere-winner-tally")).toBeNull();
    expect(screen.getAllByRole("link", { name: /On the watchlist/ })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Back home" })).toHaveLength(1);
    expect(screen.queryByText(/tie/i)).not.toBeInTheDocument();
  });

  it("shows no watchlist link for an open room with a winner", () => {
    renderWinner({
      type: "open",
      group_uuid: null,
      group_name: null,
      winners: [winnerRef({ movie: movieSummary({ id: 7, title: "Dune" }) })],
    });

    expect(screen.getByRole("heading", { name: "Dune" })).toBeInTheDocument();
    expect(screen.getByText(/Open room/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /On the watchlist/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Back home" })).toBeInTheDocument();
  });

  it("loads the single winner backdrop and poster eagerly at high priority without /original/", () => {
    renderWinner({
      winners: [winnerRef({ movie: movieSummary(), pick_count: 2, watch: watchAvailability() })],
    });

    const backdrop = document.querySelector(".room-backdrop-image");
    expect(backdrop).toHaveAttribute("loading", "eager");
    expect(backdrop).toHaveAttribute("fetchpriority", "high");
    expect(backdrop?.getAttribute("src")).not.toContain("/original/");
    const poster = screen.getByAltText("Inception poster");
    expect(poster).toHaveAttribute("loading", "eager");
    expect(poster).toHaveAttribute("fetchpriority", "high");
    expect(poster).toHaveAttribute("src", "https://image.tmdb.org/t/p/w500/inception.jpg");
    expect(poster.getAttribute("srcset")).toContain(
      "https://image.tmdb.org/t/p/w342/inception.jpg 342w",
    );
  });

  it("keeps later winner posters lazy/low when a room has multiple winners", () => {
    renderWinner({
      winners: [
        winnerRef({ movie: movieSummary(), pick_count: 2, watch: watchAvailability() }),
        winnerRef({
          movie: movieSummary({
            id: 8,
            title: "Arrival",
            poster_path: "https://image.tmdb.org/t/p/w500/arrival.jpg",
          }),
          pick_count: 2,
          watch: watchAvailability(),
        }),
      ],
    });

    expect(document.querySelector(".room-backdrop-image")).toBeNull();
    const posters = screen.getAllByRole("img", { name: /poster$/ });
    expect(posters).toHaveLength(2);
    expect(posters[0]).toHaveAttribute("loading", "eager");
    expect(posters[0]).toHaveAttribute("fetchpriority", "high");
    expect(posters[1]).toHaveAttribute("loading", "lazy");
    expect(posters[1]).toHaveAttribute("fetchpriority", "low");
    expect(posters[1]?.getAttribute("src")).not.toContain("/original/");
  });

  it("prefetches the detail sheet from the About button", () => {
    prefetchDetail.mockClear();
    renderWinner({
      winners: [winnerRef({ movie: movieSummary(), pick_count: 2, watch: watchAvailability() })],
    });

    const about = screen.getByRole("button", { name: /About the movie/ });
    fireEvent.pointerEnter(about);
    fireEvent.focus(about);

    expect(prefetchDetail).toHaveBeenCalledTimes(2);
  });

  it("shows the fallback when the winner has no poster", () => {
    renderWinner({
      winners: [
        winnerRef({
          movie: movieSummary({ poster_path: null }),
          pick_count: 1,
          watch: watchAvailability(),
        }),
      ],
    });

    const posterSlot = document.querySelector(".premiere-winner-poster");
    expect(posterSlot?.querySelector("img")).toBeNull();
    expect(posterSlot?.querySelector(".movie-poster-fallback")).toBeInTheDocument();
    const backdrop = document.querySelector(".room-backdrop-image");
    expect(backdrop).toHaveAttribute("loading", "eager");
    expect(backdrop).toHaveAttribute("fetchpriority", "high");
  });
});
