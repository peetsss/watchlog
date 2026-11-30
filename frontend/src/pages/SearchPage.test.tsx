import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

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
        addedBy: "alice",
        clubScore: null,
        scoreCount: 0,
        yourScore: null,
        alsoInGroups: [],
      },
    ],
  }),
  useAddFilm: () => ({ mutateAsync: vi.fn() }),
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

import { SearchPage } from "./SearchPage";
import { renderWithProviders } from "../test/render";

describe("SearchPage", () => {
  it("distinguishes a movie and a series with the same TMDB id", async () => {
    renderWithProviders(<SearchPage />, { route: "/search?group=group-1" });
    await userEvent.type(
      screen.getByLabelText("Search movies and series by title"),
      "inception",
    );

    expect(
      screen.getByRole("button", { name: "Inception added to Friday Film Club" }),
    ).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Add Inception Series to Friday Film Club" }),
    ).toBeEnabled();
  });
});
