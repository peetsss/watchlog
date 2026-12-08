import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { addFilmMock } = vi.hoisted(() => ({ addFilmMock: vi.fn() }));

vi.mock("../lib/api-groups", () => ({
  useGroupList: () => ({
    data: [
      {
        id: "group-1",
        name: "Friday Film Club",
        description: "",
        members: [],
        memberCount: 1,
        filmCount: 2,
        activeLobby: null,
      },
    ],
    isPending: false,
  }),
  useGroupWatchlist: () => ({
    data: [
      {
        id: 10,
        movie: {
          id: 1,
          tmdbId: 27205,
          title: "Inception",
          mediaType: "movie",
          year: 2010,
          releaseDate: "2010-07-15",
          runtime: 148,
          genres: ["Action"],
          director: "Christopher Nolan",
          description: "",
          poster: null,
          backdrop: null,
        },
        status: "up_next",
        addedAt: "2024-01-01T00:00:00Z",
        addedBy: { id: "1", name: "alice", short: "AL", color: "#123456" },
        clubScore: null,
        scoreCount: 0,
        yourScore: null,
        alsoInGroups: [],
      },
    ],
  }),
  useAddFilm: () => ({ mutateAsync: addFilmMock }),
}));

vi.mock("../lib/api-movies", () => ({
  useMovieSearch: () => ({
    data: [
      {
        key: "movie:27205",
        tmdbId: 27205,
        movieId: 1,
        title: "Inception",
        year: "2010",
        poster: null,
        mediaType: "movie",
        overview: "",
        tmdbScore: 8.4,
      },
      {
        key: "series:27205",
        tmdbId: 27205,
        movieId: 2,
        title: "Inception Series",
        year: "2024",
        poster: null,
        mediaType: "series",
        overview: "",
        tmdbScore: null,
      },
      {
        key: "movie:99999",
        tmdbId: 99999,
        movieId: 3,
        title: "Other Movie",
        year: "2022",
        poster: null,
        mediaType: "movie",
        overview: "",
        tmdbScore: null,
      },
    ],
    isPending: false,
    isError: false,
    error: null,
    refetch: vi.fn(),
  }),
}));

vi.mock("../lib/useDebouncedValue", () => ({
  useDebouncedValue: (value: string) => value,
}));

vi.mock("../state/Toast", () => ({
  useToast: () => ({ showToast: vi.fn() }),
}));

import { ApiError } from "../lib/api";
import { renderWithProviders } from "../test/render";
import { SearchPage } from "./SearchPage";

async function search() {
  await userEvent.type(screen.getByLabelText("Search movies and series by title"), "inception");
}

describe("SearchPage", () => {
  beforeEach(() => {
    addFilmMock.mockReset();
  });

  it("distinguishes a movie and a series with the same TMDB id", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    expect(
      screen.getByRole("button", { name: "Inception added to Friday Film Club" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Add Inception Series to Friday Film Club" }),
    ).toBeEnabled();
    expect(
      screen.getByRole("button", { name: "Add Other Movie to Friday Film Club" }),
    ).toBeEnabled();
  });

  it("filters results by media type", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(screen.getByRole("button", { name: /^Series\s*1$/ }));

    expect(screen.getByRole("heading", { name: "Inception Series" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Inception" })).not.toBeInTheDocument();
    expect(screen.getByText("1 result")).toBeInTheDocument();
  });

  it("adds a series and marks only that result as added", async () => {
    addFilmMock.mockResolvedValue({});
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(
      screen.getByRole("button", { name: "Add Inception Series to Friday Film Club" }),
    );

    expect(
      await screen.findByRole("button", {
        name: "Inception Series added to Friday Film Club",
      }),
    ).toBeDisabled();
    expect(addFilmMock).toHaveBeenCalledWith({
      groupId: "group-1",
      tmdbId: 27205,
      mediaType: "series",
    });
  });

  it("shows the API error when adding fails", async () => {
    addFilmMock.mockRejectedValue(new ApiError("Already in this group.", "already_added", 409));
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await search();

    await userEvent.click(
      screen.getByRole("button", { name: "Add Inception Series to Friday Film Club" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent("Already in this group.");
  });
});
